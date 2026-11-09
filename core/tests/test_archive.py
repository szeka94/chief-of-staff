"""Tests for core/bin/archive.py. Run: python3 -m unittest discover -s core/tests"""

from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "archive", Path(__file__).resolve().parents[1] / "bin" / "archive.py"
)
archive = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(archive)

TODAY = "2030-01-02"
YESTERDAY = "2030-01-01"

TODO = f"""# TODO

## Owner

### Initiative A
- [ ] Open item #a
- [x] Ticked today, no date #a
- [x] Done yesterday #a ✅ {YESTERDAY}

## Agents
- [x] (manager) Dropped ✖ not needed #a ✅ {YESTERDAY}
- [ ] (manager) Still open #a

## Done today
- [x] Already here #a ✅ {TODAY}
"""

JOURNAL = f"""# Journal

Header line.

## {YESTERDAY}
09:00 [a] yesterday's entry

## {TODAY}
08:00 [global] today's entry
"""


class ArchiveTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_todo(self) -> None:
        (self.home / "TODO.md").write_text(TODO, encoding="utf-8")
        archive.tidy_todo(self.home, TODAY)
        todo = (self.home / "TODO.md").read_text(encoding="utf-8")
        self.assertIn("- [ ] Open item #a", todo)
        self.assertIn("- [ ] (manager) Still open #a", todo)
        done = todo.split("## Done today", 1)[1]
        self.assertIn(f"Ticked today, no date #a ✅ {TODAY}", done)
        self.assertIn("Already here", done)
        self.assertNotIn("Done yesterday", todo)
        day = (self.home / "archive" / "todos" / f"{YESTERDAY}.md").read_text(encoding="utf-8")
        self.assertIn("Done yesterday", day)
        self.assertIn("✖ not needed", day)

    def test_todo_is_idempotent(self) -> None:
        (self.home / "TODO.md").write_text(TODO, encoding="utf-8")
        archive.tidy_todo(self.home, TODAY)
        first = (self.home / "TODO.md").read_text(encoding="utf-8")
        archive.tidy_todo(self.home, TODAY)
        self.assertEqual(first, (self.home / "TODO.md").read_text(encoding="utf-8"))
        day = (self.home / "archive" / "todos" / f"{YESTERDAY}.md").read_text(encoding="utf-8")
        self.assertEqual(day.count("Done yesterday"), 1)

    def test_journal(self) -> None:
        (self.home / "journal.md").write_text(JOURNAL, encoding="utf-8")
        archive.roll_journal(self.home, TODAY)
        journal = (self.home / "journal.md").read_text(encoding="utf-8")
        self.assertIn("Header line.", journal)
        self.assertIn("today's entry", journal)
        self.assertNotIn("yesterday's entry", journal)
        day = (self.home / "archive" / "journal" / f"{YESTERDAY}.md").read_text(encoding="utf-8")
        self.assertIn("yesterday's entry", day)

    def test_journal_opens_today(self) -> None:
        (self.home / "journal.md").write_text(
            f"# Journal\n\n## {YESTERDAY}\n09:00 [a] old\n", encoding="utf-8"
        )
        archive.roll_journal(self.home, TODAY)
        journal = (self.home / "journal.md").read_text(encoding="utf-8")
        self.assertIn(f"## {TODAY}", journal)
        self.assertNotIn("old", journal)


if __name__ == "__main__":
    unittest.main()
