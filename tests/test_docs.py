"""Unit tests for BM25 docs search, surgical line-range read, and extra_docs_dirs."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from ventuno_op.config import default_docs_dir
from ventuno_op.docs import DocsIndex, main as docs_main


class TestDocs(unittest.TestCase):
    def test_builtin_docs_indexed_and_spec_excluded(self) -> None:
        index = DocsIndex.from_dirs([default_docs_dir()])
        names = [name for name, _ in index.list_docs()]
        self.assertIn("ventuno-q-overview.md", names)
        self.assertIn("app-lab-cli.md", names)
        self.assertIn("npu-and-local-ai.md", names)
        self.assertIn("ros2-on-edge.md", names)
        self.assertNotIn("SPEC.md", names)

    def test_bm25_search_deterministic_and_relevant(self) -> None:
        index = DocsIndex.from_dirs([default_docs_dir()])
        hits_a = index.search("Hexagon NPU Q4_0 GGML_HEXAGON_NDEV", limit=3)
        hits_b = index.search("Hexagon NPU Q4_0 GGML_HEXAGON_NDEV", limit=3)
        self.assertTrue(hits_a)
        self.assertEqual(hits_a, hits_b)
        self.assertEqual(hits_a[0].doc_name, "npu-and-local-ai.md")
        self.assertGreaterEqual(hits_a[0].start_line, 1)
        self.assertGreaterEqual(hits_a[0].end_line, hits_a[0].start_line)

    def test_surgical_line_range_read(self) -> None:
        index = DocsIndex.from_dirs([default_docs_dir()])
        excerpt = index.read("app-lab-cli.md", 1, 5)
        lines = excerpt.splitlines()
        self.assertEqual(len(lines), 5)
        self.assertTrue(lines[0].startswith("1: "))
        self.assertTrue(lines[4].startswith("5: "))

        with self.assertRaises(ValueError):
            index.read("app-lab-cli.md", 0, 5)
        with self.assertRaises(ValueError):
            index.read("app-lab-cli.md", 10, 5)
        with self.assertRaises(FileNotFoundError):
            index.read("nonexistent.md", 1, 5)

    def test_extra_docs_dirs_and_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            extra = Path(tmp)
            custom_doc = extra / "custom-sensor.md"
            custom_doc.write_text(
                "# Custom Sensor\n\n## Wiring\nConnect Qwiic bus to 3.3V MCU port.\n",
                encoding="utf-8",
            )

            index = DocsIndex.from_dirs([default_docs_dir(), extra])
            hits = index.search("Custom Sensor Qwiic 3.3V", limit=3)
            self.assertTrue(any(h.doc_name == "custom-sensor.md" for h in hits))
            self.assertIn("Connect Qwiic bus", index.read("custom-sensor.md", 1, 4))

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = docs_main(
                    ["--docs-dir", str(extra), "search", "Custom Sensor", "--json"]
                )
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertTrue(any(item["doc_name"] == "custom-sensor.md" for item in payload))


if __name__ == "__main__":
    unittest.main()
