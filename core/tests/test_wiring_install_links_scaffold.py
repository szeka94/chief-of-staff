"""Prepare a split home without inventing answers or touching other folders."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core/lib"))

from release import version
from wiring.install_links import prepare_home

DAY = "2030-03-10"


class ScaffoldTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.home = self.base / "ann"

    def test_templates_folders_stamp_and_wiring(self) -> None:
        prepare_home(ROOT, self.home, day=DAY)
        for relative in ("mission.md", "state.md", "journal.md", "TODO.md", "IDEAS.md", "sources/PLAYBOOK.md"):
            self.assertEqual(
                (self.home / relative).read_bytes(), (ROOT / "core/templates" / Path(relative).name).read_bytes()
            )
        for relative in ("reports", "briefings", "archive/journal", "archive/todos"):
            self.assertTrue((self.home / relative / ".gitkeep").is_file())
        self.assertEqual(list((self.home / "initiatives").iterdir()), [])
        self.assertEqual(version.read_stamp(self.home), version.Stamp(version.current(ROOT), "", DAY, DAY, 2))
        self.assertEqual((self.home / ".cos/root").readlink(), ROOT)
        self.assertEqual((self.home / "core").readlink(), Path(".cos/root/core"))
        self.assertEqual((self.home / "docs").readlink(), Path(".cos/root/docs"))
        self.assertEqual((self.home / ".claude/agents/manager.md").resolve(), self.home / "mission.md")
        self.assertTrue((self.home / ".claude/skills/install/SKILL.md").is_file())
        self.assertTrue((self.home / "bin/manager").stat().st_mode & 0o100)
        for relative in (".git", "manager.toml", ".claude/settings.json"):
            self.assertFalse((self.home / relative).exists())

    def test_repeat_preserves_answers_and_stamp_but_can_restore_a_link(self) -> None:
        self.home.mkdir()
        prepare_home(ROOT, self.home, day=DAY)
        mission = self.home / "mission.md"
        mission.write_text("Ann\n", encoding="utf-8")
        stamp = (self.home / ".cos/version.toml").read_bytes()
        (self.home / "docs").unlink()
        (self.home / "sources/PLAYBOOK.md").unlink()
        prepare_home(ROOT, self.home, day="2030-03-11")
        self.assertEqual(mission.read_text(encoding="utf-8"), "Ann\n")
        self.assertEqual((self.home / ".cos/version.toml").read_bytes(), stamp)
        self.assertTrue((self.home / "docs").is_symlink())
        self.assertFalse((self.home / "sources/PLAYBOOK.md").exists())

    def test_repeat_refuses_to_replace_foreign_wiring(self) -> None:
        prepare_home(ROOT, self.home, day=DAY)
        docs = self.home / "docs"
        docs.unlink()
        docs.mkdir()
        notes = docs / "shop.md"
        notes.write_text("Ann\n", encoding="utf-8")
        with self.assertRaisesRegex(FileExistsError, "left it alone"):
            prepare_home(ROOT, self.home, day=DAY)
        self.assertEqual(notes.read_text(encoding="utf-8"), "Ann\n")

    def test_nonempty_and_layout_one_homes_are_not_adopted(self) -> None:
        self.home.mkdir()
        old = self.home / "mission.md"
        old.write_text("Ann\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "not empty"):
            prepare_home(ROOT, self.home, day=DAY)
        self.assertEqual(list(self.home.iterdir()), [old])
        version.write_stamp(self.home, version.Stamp("0.1.0", "", DAY, DAY, 1))
        with self.assertRaisesRegex(ValueError, "not a split install"):
            prepare_home(ROOT, self.home, day=DAY)
        self.assertEqual(old.read_text(encoding="utf-8"), "Ann\n")
        self.assertFalse((self.home / "core").exists())

    def test_never_follows_a_link_to_another_home_or_stamp(self) -> None:
        other = self.base / "blog"
        other.mkdir()
        self.home.symlink_to(other)
        with self.assertRaises(NotADirectoryError):
            prepare_home(ROOT, self.home, day=DAY)
        self.home.unlink()
        self.home.mkdir()
        (self.home / ".cos").symlink_to(other)
        with self.assertRaises(NotADirectoryError):
            prepare_home(ROOT, self.home, day=DAY)
        self.assertEqual(list(other.iterdir()), [])
        (self.home / ".cos").unlink()
        prepare_home(ROOT, other, day=DAY)
        (self.home / ".cos").mkdir()
        (self.home / ".cos/version.toml").symlink_to(other / ".cos/version.toml")
        with self.assertRaisesRegex(ValueError, "not a split install"):
            prepare_home(ROOT, self.home, day=DAY)
        self.assertFalse((self.home / "core").is_symlink())

    def test_rejects_framework_and_multiline_home(self) -> None:
        with self.assertRaisesRegex(ValueError, "apart from the framework"):
            prepare_home(ROOT, ROOT, day=DAY)
        bad = self.home.with_name("ann\nblog")
        with self.assertRaisesRegex(ValueError, "one line"):
            prepare_home(ROOT, bad, day=DAY)
        self.assertFalse(bad.exists())
