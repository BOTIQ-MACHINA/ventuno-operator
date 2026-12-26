"""Unit tests for BM25 docs search, surgical line-range read, and extra_docs_dirs."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from ventuno_op.config import (
    OperatorConfig,
    default_docs_dir,
    default_ros2_docs_cache_dir,
)
from ventuno_op.docs import DocsIndex, main as docs_main


class TestDocs(unittest.TestCase):
    def test_builtin_docs_indexed_and_spec_excluded(self) -> None:
        index = DocsIndex.from_dirs([default_docs_dir()])
        names = [name for name, _ in index.list_docs()]
        self.assertIn("ventuno-q-overview.md", names)
        self.assertIn("app-lab-cli.md", names)
        self.assertIn("npu-and-local-ai.md", names)
        self.assertIn("ros2-on-edge.md", names)
        self.assertIn("ros2-qos-and-dds.md", names)
        self.assertIn("ros2-cli-cheatsheet.md", names)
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

    def test_new_ros2_docs_searchable_and_readable(self) -> None:
        index = DocsIndex.from_dirs([default_docs_dir()])

        qos_hits = index.search("TRANSIENT_LOCAL RMW_IMPLEMENTATION CYCLONEDDS_URI", limit=3)
        self.assertTrue(qos_hits)
        self.assertEqual(qos_hits[0].doc_name, "ros2-qos-and-dds.md")

        cli_hits = index.search("ros2 doctor report-failed wtf", limit=3)
        self.assertTrue(cli_hits)
        self.assertEqual(cli_hits[0].doc_name, "ros2-cli-cheatsheet.md")

        srv_hits = index.search("ros2 service call interface proto", limit=3)
        self.assertTrue(srv_hits)
        self.assertEqual(srv_hits[0].doc_name, "ros2-cli-cheatsheet.md")

        qos_excerpt = index.read("ros2-qos-and-dds.md", 1, 10)
        self.assertIn("QoS", qos_excerpt)
        cli_excerpt = index.read("ros2-cli-cheatsheet.md", 1, 10)
        self.assertIn("ROS 2 CLI Debugging Cheatsheet", cli_excerpt)

    def test_ventuno_docs_dirs_env_in_config_and_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            xdg_cache = root / "xdg-cache"
            dir_a = root / "dir_a"
            dir_b = root / "dir_b"
            dir_extra = root / "dir_extra"
            for d in (dir_a, dir_b, dir_extra):
                d.mkdir()

            (dir_a / "alpha-dds.md").write_text(
                "# Alpha DDS\n\nConfigure domain isolation for alpha.\n",
                encoding="utf-8",
            )
            (dir_b / "beta-rmw.md").write_text(
                "# Beta RMW\n\nCycloneDDS peer unicast profile beta.\n",
                encoding="utf-8",
            )
            (dir_extra / "gamma-extra.md").write_text(
                "# Gamma Extra\n\nExtra CLI directory doc.\n",
                encoding="utf-8",
            )

            env = {
                "XDG_CACHE_HOME": str(xdg_cache),
                "VENTUNO_DOCS_DIRS": f" {dir_a} : : {dir_b} :",
            }
            with (
                mock.patch.dict(os.environ, env, clear=False),
                mock.patch("ventuno_op.config.default_ros_concepts_dir", return_value=root / "no-ros"),
                mock.patch("ventuno_op.config.default_botiq_graph_vault_dir", return_value=root / "no-botiq"),
            ):
                cfg = OperatorConfig(extra_docs_dirs=[dir_extra])
                resolved = cfg.resolved_docs_dirs()
                self.assertEqual(
                    resolved,
                    [
                        default_docs_dir().resolve(),
                        dir_a.resolve(),
                        dir_b.resolve(),
                        dir_extra.resolve(),
                    ],
                )

                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = docs_main(["search", "CycloneDDS peer unicast profile beta", "--json"])
                self.assertEqual(rc, 0)
                payload = json.loads(buf.getvalue())
                self.assertEqual(payload[0]["doc_name"], "beta-rmw.md")

    def test_auto_include_cached_ros2_docs_when_present(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            xdg_cache = root / "xdg-cache"
            ros2_cache = xdg_cache / "ventuno-operator" / "ros2-docs"

            with (
                mock.patch.dict(
                    os.environ,
                    {"XDG_CACHE_HOME": str(xdg_cache), "VENTUNO_DOCS_DIRS": ""},
                    clear=False,
                ),
                mock.patch("ventuno_op.config.default_ros_concepts_dir", return_value=root / "no-ros"),
                mock.patch("ventuno_op.config.default_botiq_graph_vault_dir", return_value=root / "no-botiq"),
            ):
                self.assertEqual(default_ros2_docs_cache_dir(), ros2_cache.resolve())
                # Not included before the cache directory exists.
                self.assertEqual(
                    OperatorConfig().resolved_docs_dirs(),
                    [default_docs_dir().resolve()],
                )

                # Create cached upstream-style docs (both .md and .rst) and a .git dir to ignore.
                design_dir = ros2_cache / "design" / "articles"
                docs_rst_dir = ros2_cache / "ros2_documentation" / "source"
                git_dir = ros2_cache / "design" / ".git"
                design_dir.mkdir(parents=True)
                docs_rst_dir.mkdir(parents=True)
                git_dir.mkdir(parents=True)

                (design_dir / "qos_design.md").write_text(
                    "# Upstream QoS Design\n\nDeadline and liveliness semantics.\n",
                    encoding="utf-8",
                )
                (docs_rst_dir / "Discovery.rst").write_text(
                    "=============\nDDS Discovery\n=============\n\n"
                    "SPDP Multicast\n--------------\n\n"
                    "Nodes announce participant liveliness over UDP multicast.\n",
                    encoding="utf-8",
                )
                (git_dir / "ignored.md").write_text(
                    "# Secret Git File\n\nShould never be indexed.\n",
                    encoding="utf-8",
                )

                resolved = OperatorConfig().resolved_docs_dirs()
                self.assertEqual(
                    resolved,
                    [default_docs_dir().resolve(), ros2_cache.resolve()],
                )

                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = docs_main(["search", "SPDP Multicast participant liveliness", "--json"])
                self.assertEqual(rc, 0)
                payload = json.loads(buf.getvalue())
                self.assertTrue(payload)
                self.assertEqual(
                    payload[0]["doc_name"],
                    "ros2_documentation/source/Discovery.rst",
                )
                self.assertEqual(payload[0]["heading"], "SPDP Multicast")

                index = DocsIndex.from_dirs(resolved)
                names = [name for name, _ in index.list_docs()]
                self.assertIn("design/articles/qos_design.md", names)
                self.assertIn("ros2_documentation/source/Discovery.rst", names)
                self.assertNotIn("design/.git/ignored.md", names)

            # Verify fallback to $HOME/.cache when XDG_CACHE_HOME is empty.
            home_dir = root / "home"
            home_cache = home_dir / ".cache" / "ventuno-operator" / "ros2-docs"
            home_cache.mkdir(parents=True)
            with mock.patch.dict(
                os.environ,
                {"XDG_CACHE_HOME": "", "HOME": str(home_dir), "VENTUNO_DOCS_DIRS": ""},
                clear=False,
            ):
                self.assertEqual(default_ros2_docs_cache_dir(), home_cache.resolve())
                self.assertIn(home_cache.resolve(), OperatorConfig().resolved_docs_dirs())


if __name__ == "__main__":
    unittest.main()
