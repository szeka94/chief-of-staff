"""Tests for core/lib/backup_ask.py, core/asks/backup.toml, skill guidance, and news gating."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core" / "lib"))

import asks
import backup_ask
import flat_toml
from release.version import Stamp, write_stamp
from watch import INFO, load_sources

DAY = "2030-03-10"


class BackupAskCheckTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)

    def test_toml_variants_for_declined(self) -> None:
        self.assertFalse(backup_ask.is_declined(self.home))
        cases = [
            ("", False),
            ('[secrets]\nprovider = "none"\n', False),
            ('[backup]\nchoice = ""\n', False),
            ('[backup]\nchoice = "later"\n', False),
            ("[backup]\nchoice = true\n", False),
            ("[backup]\nchoice = 1\n", False),
            ('backup = "declined"\n', False),
            ("not valid toml\n", False),
            ('[backup]\nchoice = "declined"\n', True),
            ("[backup]\nchoice = 'declined' # owner opted out\n", True),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                (self.home / "manager.toml").write_text(text, encoding="utf-8")
                self.assertEqual(backup_ask.is_declined(self.home), expected)

    def test_template_has_empty_backup_choice(self) -> None:
        text = (ROOT / "core" / "templates" / "manager.toml").read_text(encoding="utf-8")
        data = flat_toml.loads(text)
        self.assertEqual(data["backup"], {"choice": ""})
        (self.home / "manager.toml").write_text(text, encoding="utf-8")
        self.assertFalse(backup_ask.is_declined(self.home))

    def test_has_remote_checks_git_remotes(self) -> None:
        self.assertFalse(backup_ask.has_remote(self.home))
        subprocess.run(["git", "-C", str(self.home), "init", "-q"], check=True)
        self.assertFalse(backup_ask.has_remote(self.home))
        subprocess.run(
            ["git", "-C", str(self.home), "remote", "add", "origin", "https://example.com/ann/manager.git"],
            check=True,
        )
        self.assertTrue(backup_ask.has_remote(self.home))

    def test_has_remote_handles_missing_git(self) -> None:
        with mock.patch.object(subprocess, "run", side_effect=FileNotFoundError):
            self.assertFalse(backup_ask.has_remote(self.home))


class BackupAskLifecycleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        os.symlink(ROOT / "core", self.home / "core")
        (self.home / "manager.toml").write_text('[secrets]\nprovider = "none"\n', encoding="utf-8")

    def test_seeded_without_remote_and_not_seeded_with_remote(self) -> None:
        created = asks.seed(self.home, ROOT / "core" / "asks", on=DAY)
        self.assertEqual(created, ["backup"])

        other = Path(self.tmp.name) / "with-remote"
        other.mkdir()
        os.symlink(ROOT / "core", other / "core")
        (other / "manager.toml").write_text('[secrets]\nprovider = "none"\n', encoding="utf-8")
        subprocess.run(["git", "-C", str(other), "init", "-q"], check=True)
        subprocess.run(
            ["git", "-C", str(other), "remote", "add", "origin", "https://example.com/ann/m.git"],
            check=True,
        )
        self.assertEqual(asks.seed(other, ROOT / "core" / "asks", on=DAY), [])

    def test_seeded_in_home_inside_repo_with_remote(self) -> None:
        subprocess.run(["git", "-C", str(self.home), "init", "-q"], check=True)
        subprocess.run(
            ["git", "-C", str(self.home), "remote", "add", "origin", "https://example.com/ann/m.git"],
            check=True,
        )
        (self.home / ".gitignore").write_text("/local-manager/\n", encoding="utf-8")
        child = self.home / "local-manager"
        child.mkdir()
        os.symlink(ROOT / "core", child / "core")
        (child / "manager.toml").write_text('[secrets]\nprovider = "none"\n', encoding="utf-8")
        self.assertEqual(asks.seed(child, ROOT / "core" / "asks", on=DAY), ["backup"])
        self.assertFalse(backup_ask.has_remote(child))

    def test_custom_backup_ask_keeps_ordinary_guidance(self) -> None:
        ask = asks.new("Back up the shop database?", "Yes", "shop notes", ask_id="backup", on=DAY)
        asks.save(self.home, ask)
        source = next(s for s in load_sources(ROOT / "core" / "sources") if s.name == "ask_owner")
        source.home = self.home

        with mock.patch.object(asks, "today", lambda: DAY):
            signals = source.poll({})
        self.assertEqual([s.kind for s in signals], ["ask_owner"])
        self.assertIn("(the ask-owner skill)", signals[0].action)
        self.assertNotIn("BACKUP.md", signals[0].action)

    def test_closed_once_declined_and_never_reseeded(self) -> None:
        asks.seed(self.home, ROOT / "core" / "asks", on=DAY)
        source = next(s for s in load_sources(ROOT / "core" / "sources") if s.name == "ask_owner")
        source.home = self.home

        with mock.patch.object(asks, "today", lambda: DAY):
            signals = source.poll({})
            self.assertEqual([s.kind for s in signals], ["ask_owner"])
            self.assertIn("ask-owner/BACKUP.md", signals[0].action)

            (self.home / "manager.toml").write_text(
                '[secrets]\nprovider = "none"\n[backup]\nchoice = "declined"\n',
                encoding="utf-8",
            )
            closed_signals = source.poll({})
            self.assertEqual([s.kind for s in closed_signals], ["ask_owner_closed"])

        self.assertFalse((self.home / "asks" / "backup.toml").exists())
        self.assertTrue((self.home / "asks" / "closed" / "backup.toml").is_file())
        self.assertEqual(asks.seed(self.home, ROOT / "core" / "asks", on=DAY), [])


class BackupSkillAndNewsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        write_stamp(self.home, Stamp("0.1.0", "", DAY, DAY, 2))
        self.news_dir = Path(self.tmp.name) / "news"
        self.news_dir.mkdir()
        note_src = ROOT / "core" / "news" / "2026-12-15-backup-ask.md"
        (self.news_dir / note_src.name).write_text(note_src.read_text(encoding="utf-8"), encoding="utf-8")
        self.source = next(s for s in load_sources(ROOT / "core" / "sources") if s.name == "news")
        self.source.home = self.home
        self.source.folder = self.news_dir

    def test_skill_guidance_and_note_link_backup_doc(self) -> None:
        doc = ROOT / ".claude" / "skills" / "ask-owner" / "BACKUP.md"
        self.assertTrue(doc.is_file())
        text = doc.read_text(encoding="utf-8").lower()
        self.assertIn("never create a repository", text)
        self.assertIn('choice = "declined"', text)
        note_text = (ROOT / "core" / "news" / "2026-12-15-backup-ask.md").read_text(encoding="utf-8")
        self.assertIn("ask-owner/BACKUP.md", note_text)

    def test_news_is_silent_without_eligible_ask(self) -> None:
        self.assertEqual(self.source.poll({}), [])

        # Open ask, but declined in manager.toml -> silent.
        asks.seed(self.home, ROOT / "core" / "asks", on=DAY)
        (self.home / "manager.toml").write_text('[backup]\nchoice = "declined"\n', encoding="utf-8")
        self.assertEqual(self.source.poll({}), [])

        # Open ask, but git remote exists -> silent.
        (self.home / "manager.toml").write_text('[backup]\nchoice = ""\n', encoding="utf-8")
        subprocess.run(["git", "-C", str(self.home), "init", "-q"], check=True)
        subprocess.run(
            ["git", "-C", str(self.home), "remote", "add", "origin", "https://example.com/ann/m.git"],
            check=True,
        )
        self.assertEqual(self.source.poll({}), [])

    def test_news_is_silent_for_custom_backup_asks(self) -> None:
        for origin in ("manager", "core"):
            with self.subTest(origin=origin):
                ask = asks.new(
                    "Back up the shop database?", "Yes", "shop notes", origin=origin, ask_id="backup", on=DAY,
                )
                asks.save(self.home, ask)
                memory: dict = {"had": []}
                self.assertEqual(self.source.poll(memory), [])
                self.assertEqual(memory["had"], [])

    def test_news_is_silent_for_initiative_manager(self) -> None:
        asks.seed(self.home, ROOT / "core" / "asks", on=DAY)
        (self.home / "manager.toml").write_text(
            f'[instance]\nkind = "initiative"\ninitiative = "shop"\nparent = "{self.tmp.name}"\n',
            encoding="utf-8",
        )
        self.assertEqual(self.source.poll({}), [])

    def test_news_sent_once_when_eligible_on_first_poll(self) -> None:
        asks.seed(self.home, ROOT / "core" / "asks", on=DAY)
        memory: dict = {}
        signals = self.source.poll(memory)
        self.assertEqual([(s.kind, s.level) for s in signals], [("news", INFO)])
        self.assertEqual(memory["had"], ["backup-ask"])
        self.assertEqual(self.source.poll(memory), [])

    def test_news_sent_once_when_eligible_and_after_becoming_eligible(self) -> None:
        memory: dict = {}
        self.assertEqual(self.source.poll(memory), [])
        self.assertEqual(memory["had"], [])

        asks.seed(self.home, ROOT / "core" / "asks", on=DAY)
        signals = self.source.poll(memory)
        self.assertEqual(len(signals), 1)
        self.assertEqual((signals[0].kind, signals[0].level), ("news", INFO))
        self.assertEqual(memory["had"], ["backup-ask"])
        self.assertEqual(self.source.poll(memory), [])


if __name__ == "__main__":
    unittest.main()
