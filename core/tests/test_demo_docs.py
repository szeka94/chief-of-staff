"""Verify demo documentation, beat table sync, pointers, news note, and design status."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core" / "lib"))

from demo.beats import load_beats, render_beats_table
from watch import load_sources


class DemoDocsTests(unittest.TestCase):
    def test_demo_md_beats_table_is_current(self) -> None:
        demo_doc = (ROOT / "docs" / "DEMO.md").read_text(encoding="utf-8")
        expected_table = render_beats_table(load_beats(ROOT / "core" / "demo" / "tour" / "beats"))
        _, _, tour = demo_doc.partition("\n## The tour\n\n")
        table, _, _ = tour.partition("\n\n")
        self.assertEqual(expected_table, table + "\n")

    def test_demo_md_marks_isolation_checks_as_headless_only(self) -> None:
        demo_doc = (ROOT / "docs" / "DEMO.md").read_text(encoding="utf-8")
        tour = demo_doc.split("\n## The tour\n", 1)[1].split("\n## ", 1)[0]
        self.assertIn("The isolation checks in `990-nothing-leaked` run only in the headless tour.", tour)

    def test_demo_md_documents_temp_dir_fallback(self) -> None:
        demo_doc = (ROOT / "docs" / "DEMO.md").read_text(encoding="utf-8")
        self.assertIn("If `$TMPDIR` is inside `$HOME`, the demo uses `/tmp/cos-demo-<uid>` instead.", demo_doc)

    def test_demo_md_sections_and_versions(self) -> None:
        demo_doc = (ROOT / "docs" / "DEMO.md").read_text(encoding="utf-8")
        for token in (
            "./bin/demo",
            "./bin/demo tour",
            "./bin/demo rm",
            "./bin/demo --headless",
            "no model, no account, no network",
            "manifest.json",
            "herdr-app 0.1.21",
            "hc 0.1.23",
        ):
            self.assertIn(token, demo_doc)

    def test_pointers_in_readme_and_guide(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        guide = (ROOT / "docs" / "GUIDE.md").read_text(encoding="utf-8")
        self.assertIn("bin/demo", readme)
        self.assertIn("docs/DEMO.md", readme)
        self.assertIn("bin/demo", guide)
        self.assertIn("DEMO.md", guide)

    def test_design_status_updated(self) -> None:
        for path in sorted((ROOT / "docs" / "design").glob("*.md")):
            if path.name != "vision.md":
                with self.subTest(design=path.name):
                    self.assertIn("\n## Status\n", path.read_text(encoding="utf-8"))

    def test_default_news_does_not_announce_demo(self) -> None:
        source = next(item for item in load_sources(ROOT / "core" / "sources") if item.name == "news")
        with TemporaryDirectory() as folder:
            home = Path(folder) / "home"
            home.mkdir()
            source.home = home
            signals = source.poll({"had": []})
            self.assertFalse(any("-demo.md" in signal.action for signal in signals))
