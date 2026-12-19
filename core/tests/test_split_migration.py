"""Rehearse the offline switch with real CLI commands and a disposable portfolio."""

from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core/lib"))

from release.version import Stamp, write_stamp
from wiring import layout
from wiring.install_links import prepare_home

DAY = "2030-03-10"


class SplitMigration(unittest.TestCase):
    def setUp(self) -> None:
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.home = self.base / "Ann's manager"
        self.backup = self.base / "combined"
        for name in (
            "mission.md",
            "owner.toml",
            ".claude/settings.json",
            "core/local.py",
            ".git/config",
            "initiatives/shop/state.md",
            "initiatives/shop/overrides/initiative-manager.md",
            ".signals/state.json",
            "launchers/start",
            ".claude/skills/local/SKILL.md",
            ".claude/skills/session-start/SKILL.md",
            "bin/manager-local",
            "notes.md",
        ):
            path = self.home / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("" if name == "owner.toml" else name, encoding="utf-8")
        (self.home / ".claude/settings.json").write_bytes((ROOT / "core/templates/settings.json").read_bytes())
        (self.home / "initiatives/shop/core").symlink_to("../../core")
        (self.home / "projects").symlink_to("outside")
        self.env = {**os.environ, "HOME": str(self.base)}
        self.env.pop("MANAGER_HOME", None)

    def cli(self, *args: str) -> str:
        return subprocess.check_output([self.home / "bin/cos", *args], cwd=self.base, text=True, env=self.env)

    def test_legacy_and_checkout_refuse_new_before_handling_the_name(self) -> None:
        for folder in (self.home, ROOT):
            result = subprocess.run(
                [sys.executable, ROOT / "core/bin/cos.py", "new", "../bad-name"],
                env={**self.env, "MANAGER_HOME": str(folder)},
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("install --home" if folder == ROOT else "migrate-install", result.stderr)
            self.assertFalse((self.home / "bad-name").exists())

    def test_move_restore_and_verify(self) -> None:
        self.assertEqual(layout.detect(self.home), "legacy")
        write_stamp(self.home, Stamp("0.1.0", "", DAY, DAY, 1))
        preview = subprocess.check_output(
            [sys.executable, ROOT / "core/bin/cos.py", "layout", "--home", self.home, "--plan"],
            cwd=self.base,
            env=self.env,
            text=True,
        )
        self.assertIn("Copy: initiatives", preview)
        self.assertIn("Review separately: notes.md", preview)
        self.assertFalse((self.home / ".cos/root").is_symlink())
        self.home.rename(self.backup)
        output = subprocess.check_output(
            [sys.executable, ROOT / "core/bin/cos.py", "install", "--home", self.home, "--from-legacy", self.backup],
            cwd=self.base,
            env=self.env,
            text=True,
        )
        self.assertIn("notes.md", output)
        self.assertIn(".claude/skills/session-start", output)
        self.assertEqual(self.cli("layout").strip(), "split")
        self.assertIn(str(self.home), self.cli("version"))
        self.assertEqual(self.cli("wire", "--check", "--in-install-only"), "")
        self.assertIn("playbooks", self.cli("migrate", "--dry-run"))
        self.assertIn("Applied: playbooks", self.cli("migrate"))
        self.assertIn("name: session-start", self.cli("context"))
        for name in (
            "mission.md",
            ".signals/state.json",
            "launchers/start",
            ".claude/skills/local/SKILL.md",
            "bin/manager-local",
            "initiatives/shop/state.md",
            ".claude/settings.json",
        ):
            self.assertEqual((self.home / name).read_bytes(), (self.backup / name).read_bytes())
        self.assertEqual((self.home / "projects").readlink(), Path("outside"))
        self.assertEqual((self.home / "initiatives/shop/core").resolve(), ROOT / "core")
        old = self.backup / "initiatives/shop/overrides/initiative-manager.md"
        self.assertEqual((self.home / "initiatives/shop/playbook.md").read_bytes(), old.read_bytes())
        self.assertFalse((self.home / ".git").exists())
        self.assertFalse((self.home / "core/local.py").exists())
        self.assertEqual(layout.detect(self.backup), "legacy")
        with self.assertRaisesRegex(ValueError, "new home"):
            prepare_home(ROOT, self.home, day=DAY, backup=self.backup)

    def test_refuse_nested_destinations_and_linked_settings(self) -> None:
        with self.assertRaisesRegex(ValueError, "apart"):
            prepare_home(ROOT, ROOT / "private", day=DAY)
        with self.assertRaisesRegex(ValueError, "separate"):
            prepare_home(ROOT, self.home / "child", day=DAY, backup=self.home)
        self.assertFalse((self.home / "child").exists())
        self.home.rename(self.backup)
        settings = self.backup / ".claude/settings.json"
        settings.unlink()
        settings.symlink_to(self.backup / "mission.md")
        with self.assertRaisesRegex(ValueError, "regular file"):
            prepare_home(ROOT, self.home, day=DAY, backup=self.backup)
        self.assertFalse(self.home.exists())

    def test_damaged_split_is_never_treated_as_a_combined_home(self) -> None:
        prepare_home(ROOT, self.backup, day=DAY)
        (self.backup / "core").unlink()
        with self.assertRaisesRegex(ValueError, "cos wire"):
            layout.check(self.backup, ROOT)
        marker = self.backup / ".cos/version.toml"
        marker.write_text("invalid")
        with self.assertRaisesRegex(ValueError, "version.toml"):
            layout.detect(self.backup)
        marker.unlink()
        with self.assertRaisesRegex(ValueError, "missing split"):
            layout.detect(self.backup)
