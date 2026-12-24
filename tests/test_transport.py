"""Unit tests for local bash execution and SSH command construction."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from ventuno_op.transport import TargetRunner, parse_target


class TestTransport(unittest.TestCase):
    def test_local_execution_captures_stdout_stderr_and_exit_code(self) -> None:
        runner = TargetRunner("local", default_timeout_s=10)
        self.assertFalse(runner.is_remote)
        self.assertEqual(runner.build_command("echo hi"), ["bash", "-c", "echo hi"])

        res = runner.run("echo hello_out; echo hello_err >&2; exit 3")
        self.assertEqual(res.exit_code, 3)
        self.assertIn("hello_out", res.stdout)
        self.assertIn("hello_err", res.stderr)
        self.assertIn("hello_out", res.combined_output)
        self.assertIn("hello_err", res.combined_output)
        self.assertFalse(res.timed_out)

    def test_local_timeout_returns_124(self) -> None:
        runner = TargetRunner("local", default_timeout_s=1)
        res = runner.run("sleep 3", timeout_s=1)
        self.assertTrue(res.timed_out)
        self.assertEqual(res.exit_code, 124)
        self.assertIn("timed out", res.stderr.lower())

    def test_ssh_target_parsing_and_command_construction(self) -> None:
        spec = parse_target("ssh://ubuntu@ventuno-q.local:2222")
        assert spec is not None
        self.assertEqual(spec.destination, "ubuntu@ventuno-q.local")
        self.assertEqual(spec.port, 2222)

        runner = TargetRunner("ssh://ubuntu@ventuno-q.local:2222")
        self.assertTrue(runner.is_remote)
        argv = runner.build_command("uname -a && echo 'ok'")
        self.assertEqual(
            argv[:11],
            [
                "ssh",
                "-o",
                "BatchMode=yes",
                "-o",
                "ConnectTimeout=10",
                "-o",
                "ControlMaster=auto",
                "-o",
                f"ControlPath={runner.ssh_control_path}",
                "-o",
                "ControlPersist=600",
            ],
        )
        self.assertEqual(argv[11], "-p")
        self.assertEqual(argv[12], "2222")
        self.assertEqual(argv[13], "ubuntu@ventuno-q.local")
        self.assertIn("bash -c", argv[14])
        self.assertIn("uname -a", argv[14])

        with patch("ventuno_op.transport.subprocess.run") as mock_run:
            mock_run.return_value = subprocess.CompletedProcess(
                args=argv, returncode=0, stdout="Linux ventuno\n", stderr=""
            )
            res = runner.run("uname -a")
        self.assertEqual(res.exit_code, 0)
        self.assertEqual(res.stdout, "Linux ventuno\n")
        mock_run.assert_called_once()

    def test_ssh_multiplex_off_keeps_bare_handshake_argv(self) -> None:
        runner = TargetRunner("ssh://ubuntu@ventuno-q.local:2222", ssh_multiplex=False)
        argv = runner.build_command("uname -a")
        self.assertEqual(
            argv[:6],
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-p"],
        )
        self.assertTrue(all("Control" not in part for part in argv))

    def test_run_creates_the_control_directory_and_passes_it_to_ssh(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            control_path = os.path.join(tmp, "cm", "%C")
            runner = TargetRunner("ssh://ubuntu@ventuno-q.local", ssh_control_path=control_path)
            with patch("ventuno_op.transport.subprocess.run") as mock_run:
                mock_run.return_value = subprocess.CompletedProcess(
                    args=[], returncode=0, stdout="", stderr=""
                )
                runner.run("true")
            self.assertTrue(os.path.isdir(os.path.dirname(control_path)))
            argv = mock_run.call_args.args[0]
            self.assertIn(f"ControlPath={control_path}", argv)
            self.assertIn("ControlPersist=600", argv)

    def test_control_path_tilde_is_expanded(self) -> None:
        runner = TargetRunner("ssh://ubuntu@ventuno-q.local")
        self.assertFalse(runner.ssh_control_path.startswith("~"))
        self.assertTrue(runner.ssh_control_path.endswith("/.ssh/cm/%C"))

    def test_invalid_target_raises(self) -> None:
        with self.assertRaises(ValueError):
            parse_target("http://bad-host")
        with self.assertRaises(ValueError):
            parse_target("ssh://")


if __name__ == "__main__":
    unittest.main()
