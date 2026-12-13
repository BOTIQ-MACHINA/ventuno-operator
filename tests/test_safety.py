"""Unit tests for read-only-first safety gate and approval callback."""

from __future__ import annotations

import unittest

from ventuno_op.safety import assess_command, request_approval


class TestSafety(unittest.TestCase):
    def test_safe_readonly_commands_allowed(self) -> None:
        safe_cmds = [
            "uname -a && free -h && df -h",
            "arduino-app-cli app ps",
            "ros2 topic info /camera/image_raw/compressed --verbose",
            "vq-docs search 'Hexagon NPU'",
            "grep reboot /var/log/syslog",
            "ls -la /dev/video*",
        ]
        for cmd in safe_cmds:
            decision = assess_command(cmd)
            self.assertFalse(decision.requires_approval, f"Unexpectedly flagged: {cmd}")
            _, approved = request_approval(cmd, approval_cb=None)
            self.assertTrue(approved)

    def test_destructive_commands_flagged(self) -> None:
        risky_cmds = [
            "edl flash boot.img",
            "sudo arduino-flasher-cli flash image.tar.zst",
            "dd if=ubuntu.img of=/dev/mmcblk0 bs=4M",
            "rm -rf /tmp/scratch_dir",
            "sudo apt purge python3-rclpy",
            "sudo reboot",
            "systemctl poweroff",
            "mkfs.ext4 /dev/nvme0n1p1",
            "echo test > /dev/mmcblk0",
            "arduino-app-cli model delete my-model",
        ]
        for cmd in risky_cmds:
            decision = assess_command(cmd)
            self.assertTrue(decision.requires_approval, f"Failed to flag: {cmd}")
            self.assertTrue(decision.reason)
            self.assertTrue(decision.matched_rules)

    def test_approval_callback_allow_deny_and_default_fail_safe(self) -> None:
        cmd = "sudo rm -rf /opt/old-cache"
        seen: list[tuple[str, str]] = []

        # Default None callback -> deny
        decision, approved_none = request_approval(cmd, approval_cb=None)
        self.assertTrue(decision.requires_approval)
        self.assertFalse(approved_none)

        # Explicit deny callback
        _, approved_false = request_approval(
            cmd,
            approval_cb=lambda c, r: (seen.append((c, r)), False)[1],
        )
        self.assertFalse(approved_false)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][0], cmd)

        # Explicit allow callback
        _, approved_true = request_approval(cmd, approval_cb=lambda _c, _r: True)
        self.assertTrue(approved_true)


if __name__ == "__main__":
    unittest.main()
