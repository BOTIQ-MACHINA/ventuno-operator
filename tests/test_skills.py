"""Unit tests for micro-skill discovery, task routing, and extra_skills_dirs."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from ventuno_op.config import default_skills_dir
from ventuno_op.skills import discover_skills, load_skill, route_skills


class TestSkills(unittest.TestCase):
    def test_discover_all_builtin_skills(self) -> None:
        skills = discover_skills([default_skills_dir()])
        names = {s.name for s in skills}
        expected = {
            "ventuno-bringup",
            "app-lab-deploy",
            "npu-qnn",
            "gpio-peripherals",
            "edl-recovery",
            "ros2-camera-and-images",
            "ros2-edge-node-ops",
            "ros2-graph-triage",
        }
        self.assertEqual(names, expected)
        for skill in skills:
            self.assertTrue(skill.description)

    def test_task_routing_selects_expected_skills(self) -> None:
        skills = discover_skills([default_skills_dir()])

        edl_hits = route_skills("Board failed to boot, need JCTL EDL recovery and flash", skills)
        self.assertTrue(edl_hits)
        self.assertEqual(edl_hits[0].name, "edl-recovery")

        cam_hits = route_skills("ROS 2 camera topic empty and image bandwidth high", skills)
        self.assertTrue(cam_hits)
        self.assertEqual(cam_hits[0].name, "ros2-camera-and-images")

        npu_hits = route_skills("Running Q4_0 GGUF on Hexagon NPU QNN llama.cpp", skills)
        self.assertTrue(npu_hits)
        self.assertEqual(npu_hits[0].name, "npu-qnn")

        body = load_skill(npu_hits[0])
        self.assertFalse(body.startswith("---"))
        self.assertIn("GGML_HEXAGON_NDEV", body)

    def test_extra_skills_dirs_discovery_and_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            extra_dir = Path(tmp)
            custom = extra_dir / "canopen-servo"
            custom.mkdir()
            (custom / "SKILL.md").write_text(
                "---\n"
                "name: canopen-servo\n"
                "description: Use when configuring CANopen servo drives over CAN-FD.\n"
                "---\n\n"
                "# CANopen Servo\nCheck bitrate 1000000.\n",
                encoding="utf-8",
            )

            # Also override an existing built-in skill
            override = extra_dir / "edl-recovery"
            override.mkdir()
            (override / "SKILL.md").write_text(
                "---\n"
                "name: edl-recovery\n"
                "description: Custom overridden EDL recovery flow.\n"
                "---\n\n"
                "# Overridden EDL\nUse local mirror.\n",
                encoding="utf-8",
            )

            skills = discover_skills([default_skills_dir(), extra_dir])
            by_name = {s.name: s for s in skills}
            self.assertIn("canopen-servo", by_name)
            self.assertIn("Use local mirror.", load_skill(by_name["edl-recovery"]))

            routed = route_skills("CANopen servo drive on CAN-FD", skills)
            self.assertTrue(routed)
            self.assertEqual(routed[0].name, "canopen-servo")


if __name__ == "__main__":
    unittest.main()
