"""Unit tests for local bash execution and SSH command construction."""

from __future__ import annotations

import subprocess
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
            argv[:6],
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-p"],
        )
        self.assertEqual(argv[6], "2222")
        self.assertEqual(argv[7], "ubuntu@ventuno-q.local")
        self.assertIn("bash -c", argv[8])
        self.assertIn("uname -a", argv[8])

        with patch("ventuno_op.transport.subprocess.run") as mock_run:
            mock_run.return_value = subprocess.CompletedProcess(
                args=argv, returncode=0, stdout="Linux ventuno\n", stderr=""
            )
            res = runner.run("uname -a")
        self.assertEqual(res.exit_code, 0)
        self.assertEqual(res.stdout, "Linux ventuno\n")
        mock_run.assert_called_once()

    def test_invalid_target_raises(self) -> None:
        with self.assertRaises(ValueError):
            parse_target("http://bad-host")
        with self.assertRaises(ValueError):
            parse_target("ssh://")


if __name__ == "__main__":
    unittest.main()
