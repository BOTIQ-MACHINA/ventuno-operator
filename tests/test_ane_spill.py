"""Unit tests for the >=20 KB ANE spill summarizer hook."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ventuno_op.config import OperatorConfig
from ventuno_op.loop import _spill_if_needed


class TestAneSpill(unittest.TestCase):
    def test_under_threshold_does_not_call_ane(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            small = "\n".join(f"line {i}" for i in range(150))  # >120 lines, <2 KB
            cfg = OperatorConfig(ane_spill_enabled=True, ane_spill_min_bytes=20_000)
            with mock.patch("ventuno_op.loop._ane_summarize_spill") as m_ane:
                preview, spilled, path = _spill_if_needed(small, 1, 1, Path(tmp), cfg)
            self.assertTrue(spilled)
            self.assertIsNotNone(path)
            m_ane.assert_not_called()
            self.assertNotIn("[ANE summary", preview)

    def test_over_threshold_calls_ane_and_embeds_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            big = "\n".join(f"log line {i:04d} ok payload=xxxxxxxxxxxxxxxxxxxxxxxxxxxx" for i in range(500))
            self.assertGreaterEqual(len(big.encode("utf-8")), 20_000)
            cfg = OperatorConfig(ane_spill_enabled=True, ane_spill_min_bytes=20_000)
            with mock.patch("ventuno_op.loop._ane_summarize_spill", return_value="- ERROR on /camera/raw") as m_ane:
                preview, spilled, path = _spill_if_needed(big, 2, 1, Path(tmp), cfg)
            self.assertTrue(spilled)
            self.assertIsNotNone(path)
            m_ane.assert_called_once()
            self.assertIn("[ANE summary of full", preview)
            self.assertIn("ERROR on /camera/raw", preview)

    def test_ane_failure_falls_back_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            big = "\n".join(f"log line {i:04d} ok payload=xxxxxxxxxxxxxxxxxxxxxxxxxxxx" for i in range(500))
            cfg = OperatorConfig(ane_spill_enabled=True, ane_spill_min_bytes=20_000)
            with mock.patch("ventuno_op.loop._ane_summarize_spill", return_value=None):
                preview, spilled, _ = _spill_if_needed(big, 3, 1, Path(tmp), cfg)
            self.assertTrue(spilled)
            self.assertNotIn("[ANE summary", preview)
            self.assertIn("lines omitted", preview)


if __name__ == "__main__":
    unittest.main()
