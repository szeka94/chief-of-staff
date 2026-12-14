"""Release note ranges, validation and the notes shipped with this release."""

from __future__ import annotations

import sys
import unittest
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "lib"))

from release import migrations, notes, version
from watch import load_sources


class ReleaseNotesTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)

    def note(self, number: str, *, replacements: tuple[str, str] = ("", "")) -> Path:
        path = self.folder / f"{number}.md"
        text = f"""---
# A release
version: {number}
date: 2030-03-10
kind: security # tell the owner
summary: Fix #2
news: shop, blog
migrations:
---
## What changed
A check was fixed.

## What you must do
Nothing.
"""
        path.write_text(text.replace(*replacements), encoding="utf-8")
        return path

    def test_numeric_range_and_render(self) -> None:
        for number in ("1.10.0", "1.8.0", "1.9.0", "1.11.0"):
            self.note(number)
        (self.folder / "README.md").touch()
        releases = notes.between(self.folder, "1.8.0", "1.10.0")
        self.assertEqual([note.version for note in releases], ["1.9.0", "1.10.0"])
        self.assertEqual(releases[0].news, ("shop", "blog"))
        self.assertEqual(releases[0].migrations, ())
        text = notes.render(releases)
        self.assertTrue(text.startswith("# 1.9.0 (security) — Fix #2"))
        self.assertIn("## What you must do\nNothing.", text)
        self.assertEqual(notes.render([]), "")

    def test_invalid_notes_name_the_file(self) -> None:
        for replacement in (
            ("---", ""),
            ("kind:", "kind"),
            ("news: shop, blog", "news: shop, shop"),
            ("migrations:\n", ""),
            ("version: 1.0.0", "version: 1.0.1"),
            ("2030-03-10", "2030-02-30"),
            ("kind: security", "kind: other"),
        ):
            with self.subTest(replacement=replacement), self.assertRaisesRegex(ValueError, r"1\.0\.0\.md:"):
                notes.read(self.note("1.0.0", replacements=replacement))

    def test_every_shipped_note_reads_and_every_news_id_is_listed_once(self) -> None:
        releases = [notes.read(path) for path in (CORE / "releases").glob("*.md") if path.name != "README.md"]
        self.assertIn(version.current(CORE.parent), [note.version for note in releases])
        source = next(source for source in load_sources(CORE / "sources") if source.name == "news")
        read_news = type(source).poll.__globals__["read_note"]
        news_ids = {read_news(path)["id"] for path in (CORE / "news").glob("*.md") if path.name != "README.md"}
        self.assertEqual(Counter(item for note in releases for item in note.news), dict.fromkeys(news_ids, 1))
        migration_ids = {step.id for step in migrations.load(CORE.parent)}
        self.assertEqual({item for note in releases for item in note.migrations}, migration_ids)
