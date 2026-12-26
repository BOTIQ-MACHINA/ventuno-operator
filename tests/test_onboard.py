"""Unit tests for the on-board LiteRT-LM runner, guards, and docs tool."""

from __future__ import annotations

import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from ventuno_op import onboard
from ventuno_op.config import default_docs_dir
from ventuno_op.docs import DocsIndex
from ventuno_op.onboard import (
    SYSTEM,
    bash,
    build_parser,
    check_command,
    default_model_path,
    main,
    scripts_dir,
    vq_docs_search,
)

_REPO_ROOT = Path(__file__).resolve().parent.parent

_DEVICE_MSG = (
    "Refused: reading a device node blocks/hangs. Use `ls -la /dev/input/` or "
    "`/proc/bus/input/devices` instead."
)
_FOLLOW_MSG = "Refused: follow flags hang. Use `-n 15 --no-pager` instead."
_MUTATE_MSG = "Refused: read-only operator — mutating/privileged commands are disabled."
_SYSTEMCTL_MSG = (
    "Refused: read-only operator — use `systemctl status` or `systemctl is-active`."
)
_BLUETOOTH_MSG = (
    "Refused: read-only operator — use `bluetoothctl devices`, `devices Connected`, "
    "or `info <MAC>`."
)
_REDIRECT_MSG = "Refused: read-only operator — shell output redirection is disabled."


class TestOnboardImport(unittest.TestCase):
    def test_import_does_not_load_npu_runtime(self) -> None:
        script = (
            "import sys\n"
            "import ventuno_op.onboard\n"
            "assert 'litert_lm' not in sys.modules\n"
            "assert 'npu_runtime' not in sys.modules\n"
        )
        env = os.environ.copy()
        env.pop("PYTHONPATH", None)
        proc = subprocess.run(
            [sys.executable, "-c", script],
            cwd=_REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        from ventuno_op import onboard

        self.assertTrue(hasattr(onboard, "main"))
        self.assertNotIn("litert_lm", sys.modules)
        self.assertNotIn("npu_runtime", sys.modules)


class TestOnboardGuards(unittest.TestCase):
    def test_device_node_reads_are_refused(self) -> None:
        self.assertEqual(check_command("cat /dev/input/event0"), _DEVICE_MSG)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(bash("cat /dev/input/event0"), _DEVICE_MSG)

    def test_follow_flags_are_refused(self) -> None:
        self.assertEqual(check_command("tail -f /var/log/syslog"), _FOLLOW_MSG)
        self.assertEqual(check_command("journalctl -u bluetooth -f"), _FOLLOW_MSG)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(bash("tail -f /var/log/syslog"), _FOLLOW_MSG)
            self.assertEqual(bash("journalctl -u bluetooth -f"), _FOLLOW_MSG)

    def test_mutating_commands_are_refused_without_running(self) -> None:
        self.assertEqual(check_command("sudo reboot"), _MUTATE_MSG)
        self.assertEqual(check_command("rm -rf /tmp/x"), _MUTATE_MSG)
        with tempfile.TemporaryDirectory() as tmp:
            victim = Path(tmp) / "keep.txt"
            victim.write_text("keep\n", encoding="utf-8")
            command = f"rm -rf {victim}"
            self.assertEqual(check_command(command), _MUTATE_MSG)
            with redirect_stdout(io.StringIO()):
                self.assertEqual(bash(command), _MUTATE_MSG)
                self.assertEqual(bash("sudo reboot"), _MUTATE_MSG)
            self.assertTrue(victim.is_file())

    def test_systemctl_mutations_are_refused(self) -> None:
        self.assertEqual(check_command("systemctl restart bluetooth"), _SYSTEMCTL_MSG)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(bash("systemctl restart bluetooth"), _SYSTEMCTL_MSG)

    def test_bluetoothctl_mutations_are_refused(self) -> None:
        command = "bluetoothctl connect AA:BB:CC:DD:EE:FF"
        self.assertEqual(check_command(command), _BLUETOOTH_MSG)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(bash(command), _BLUETOOTH_MSG)

    def test_output_redirection_is_refused_without_creating_a_file(self) -> None:
        self.assertEqual(check_command("echo hi > /tmp/x"), _REDIRECT_MSG)
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "redirected.txt"
            command = f"echo hi > {target}"
            self.assertEqual(check_command(command), _REDIRECT_MSG)
            with redirect_stdout(io.StringIO()):
                self.assertEqual(bash(command), _REDIRECT_MSG)
            self.assertFalse(target.exists())

    def test_uptime_is_allowed_and_runs(self) -> None:
        self.assertIsNone(check_command("uptime"))
        with redirect_stdout(io.StringIO()):
            result = bash("uptime")
        self.assertTrue(result.startswith("exit=0"), result)


class TestOnboardCli(unittest.TestCase):
    def test_parse_prompt(self) -> None:
        args = build_parser().parse_args(["hello"])
        self.assertEqual(args.prompt, "hello")
        self.assertFalse(args.smoke)
        self.assertIsNone(args.model)
        self.assertEqual(args.timeout, 10)

    def test_parse_smoke(self) -> None:
        args = build_parser().parse_args(["--smoke"])
        self.assertTrue(args.smoke)
        self.assertIsNone(args.prompt)

    def test_parse_model_and_timeout(self) -> None:
        args = build_parser().parse_args(
            ["--model", "/tmp/m.litertlm", "--timeout", "12", "q"]
        )
        self.assertEqual(args.model, "/tmp/m.litertlm")
        self.assertEqual(args.timeout, 12)
        self.assertEqual(args.prompt, "q")

    def test_missing_model_returns_one_and_points_at_docs(self) -> None:
        err = io.StringIO()
        with redirect_stderr(err):
            rc = main(["--model", "/nonexistent/x.litertlm", "q"])
        self.assertEqual(rc, 1)
        message = err.getvalue()
        self.assertIn("/nonexistent/x.litertlm", message)
        self.assertIn("gemma-4-e2b-on-board.md", message)
        self.assertEqual(len(message.strip().splitlines()), 1)

    def test_cli_timeout_sets_bash_timeout(self) -> None:
        saved = onboard._BASH_TIMEOUT_S
        captured: dict[str, int] = {}

        def fake_run_checks(model: Path, checks: object) -> int:
            captured["timeout"] = onboard._BASH_TIMEOUT_S
            return 0

        try:
            with (
                tempfile.NamedTemporaryFile(suffix=".litertlm") as model,
                mock.patch.object(onboard, "_run_checks", fake_run_checks),
            ):
                rc = main(["--timeout", "5", "--model", model.name, "q"])
                self.assertEqual(rc, 0)
                self.assertEqual(captured["timeout"], 5)
                rc = main(["--model", model.name, "q"])
                self.assertEqual(rc, 0)
                self.assertEqual(captured["timeout"], 10)
        finally:
            onboard._BASH_TIMEOUT_S = saved

    def test_help_exits_zero(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-m", "ventuno_op.onboard", "--help"],
            cwd=_REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("12 s hard cap", " ".join(proc.stdout.split()))


class TestOnboardPaths(unittest.TestCase):
    def test_default_model_path_honours_env_and_fallback(self) -> None:
        custom = "/custom/models/board.litertlm"
        with mock.patch.dict(os.environ, {"VENTUNO_ONBOARD_MODEL": custom}):
            self.assertEqual(default_model_path(), Path(custom))
        with mock.patch.dict(os.environ, {"VENTUNO_ONBOARD_MODEL": ""}):
            expected = Path(
                "~/litert-hackathon/models/gemma-4-E2B-it_Qualcomm_QCS8275.litertlm"
            ).expanduser()
            self.assertEqual(default_model_path(), expected)
        with mock.patch.dict(os.environ):
            os.environ.pop("VENTUNO_ONBOARD_MODEL", None)
            expected = Path(
                "~/litert-hackathon/models/gemma-4-E2B-it_Qualcomm_QCS8275.litertlm"
            ).expanduser()
            self.assertEqual(default_model_path(), expected)

    def test_scripts_dir_honours_env_and_fallback(self) -> None:
        custom = "/custom/litert-scripts"
        with mock.patch.dict(os.environ, {"VENTUNO_ONBOARD_SCRIPTS": custom}):
            self.assertEqual(scripts_dir(), Path(custom))
        with mock.patch.dict(os.environ):
            os.environ.pop("VENTUNO_ONBOARD_SCRIPTS", None)
            self.assertEqual(
                scripts_dir(),
                Path("~/litert-hackathon/scripts").expanduser(),
            )


class TestOnboardDocsTool(unittest.TestCase):
    def test_docs_search_hits_npu_doc_and_reports_misses(self) -> None:
        index = DocsIndex.from_dirs([default_docs_dir()])
        with redirect_stdout(io.StringIO()):
            hits = vq_docs_search("Hexagon NPU Q4_0", index=index)
            misses = vq_docs_search("zzzznonexistentterm", index=index)
        self.assertIn("npu-and-local-ai.md", hits)
        self.assertEqual(misses, "No matching documentation found.")


class TestOnboardSystemPrompt(unittest.TestCase):
    def test_system_prompt_has_no_private_strings(self) -> None:
        lowered = SYSTEM.lower()
        needles = (
            "bo" + "tiq",
            "object" + "zero",
            "10." + "42.",
            "lion" + "labs",
        )
        for needle in needles:
            self.assertNotIn(needle, lowered)


if __name__ == "__main__":
    unittest.main()
