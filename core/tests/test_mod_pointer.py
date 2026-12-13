"""The panel, installer, check and health source agree on the home in a split install."""

from __future__ import annotations

import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "core" / part) for part in ("lib", "sources")]

from attention_health import AttentionHealth

import attention

CLI = runpy.run_path(str(ROOT / "core/bin/attention.py"))
HARNESS = ROOT / "core/tests/attention_mod/harness.mjs"


class ModPointer(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.home = self.make_home("shop")
        self.other = self.make_home("blog")
        self.herdr = self.root / "herdr"
        self.target = self.herdr / "mods/attention"
        self.target.parent.mkdir(parents=True)
        self.pointer = self.herdr / "cos-home"
        self.user_home = self.root / "ann"
        self.user_home.mkdir()
        self.env = {"HOME": str(self.user_home), "PATH": os.environ["PATH"], "XDG_RUNTIME_DIR": str(self.root / "hub")}

    def make_home(self, name: str) -> Path:
        home = self.root / name
        home.mkdir()
        (home / "core").symlink_to(ROOT / "core")
        (home / "manager.toml").write_text('[instance]\nkind = "manager"\n', encoding="utf-8")
        return home

    def test_install_and_check_use_the_places_herdr_home(self) -> None:
        (self.home / "manager.toml").write_text('[machine]\nkey = "shop"\nherdr_home = "../herdr"\n', encoding="utf-8")
        with patch.dict(os.environ, {**self.env, "HERDR_APP_HOME": str(self.root / "unused")}, clear=True):
            self.assertIn("linked", CLI["install_mod"](home=self.home))
            self.assertEqual(self.target.readlink(), self.home / "core/herdr/attention")
            self.assertEqual(self.pointer.read_text(encoding="utf-8"), f"{self.home}\n")
            self.pointer.write_text(f"{self.other}\n", encoding="utf-8")
            lines, good = CLI["check_mod"](self.home)
            self.assertFalse(good)
            self.assertTrue(any("cos-home" in line and str(self.other) in line for line in lines), lines)
            self.assertIn("already; reloaded", CLI["install_mod"](home=self.home))
            lines, good = CLI["check_mod"](self.home)
            self.assertTrue(good, lines)

    def test_link_does_not_follow_core_to_confuse_two_homes(self) -> None:
        self.target.symlink_to(self.other / "core/herdr/attention")
        self.assertTrue(attention.mod_link(self.other, self.herdr)["ours"])
        self.assertFalse(attention.mod_link(self.home, self.herdr)["ours"])

    def test_health_reports_the_pointer_once_until_fixed(self) -> None:
        (self.home / "manager.toml").write_text('[machine]\nkey = "shop"\nherdr_home = "../herdr"\n', encoding="utf-8")
        self.target.symlink_to(self.home / "core/herdr/attention")
        source = AttentionHealth()
        source.home = self.home
        source.now = lambda: 0.0
        memory: dict = {}
        with patch.dict(os.environ, {**self.env, "HERDR_APP_HOME": str(self.root / "unused")}, clear=True):
            self.assertEqual(source.poll(memory), [])
            self.pointer.write_text(f"{self.other}\n", encoding="utf-8")
            (signal,) = source.poll(memory)
            self.assertEqual(signal.kind, "attention_mod_link")
            self.assertIn("cos-home", signal.text)
            self.assertEqual(source.poll(memory), [])
            self.pointer.unlink()
            self.assertEqual(source.poll(memory), [])
            self.assertNotIn("link", memory)

    def panel(self) -> dict:
        node = shutil.which("node")
        self.assertIsNotNone(node, "the Node harness is required for the home lookup tests")
        result = subprocess.run(
            [node, str(HARNESS), "home", str(self.herdr)],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
            env=self.env,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertEqual(out["errors"], [])
        return out

    def test_panel_calls_the_pointed_homes_cli(self) -> None:
        self.target.symlink_to(self.other / "core/herdr/attention")
        self.pointer.write_text(f"{self.home}\n", encoding="utf-8")
        out = self.panel()
        self.assertNotIn("readlink", [call[0] for call in out["commands"]])
        self.assertIn(["python3", str(self.home / "core/bin/attention.py"), "list", "--json"], out["commands"])
        self.assertIsNone(out["unknown"])
        self.assertTrue((self.home / "attention").is_dir())
        self.assertFalse((self.other / "attention").exists())

    def test_panel_without_a_pointer_uses_the_links_first_hop(self) -> None:
        self.target.symlink_to(self.home / "core/herdr/attention")
        out = self.panel()
        self.assertEqual(out["commands"][0], ["readlink", str(self.target)])
        self.assertIn(["python3", str(self.home / "core/bin/attention.py"), "list", "--json"], out["commands"])
        self.assertIsNone(out["unknown"])
        self.assertTrue((self.home / "attention").is_dir())

    def test_panel_without_a_pointer_accepts_a_relative_mod_link(self) -> None:
        self.target.symlink_to("../../shop/core/herdr/attention")
        self.assertTrue(attention.mod_link(self.home, self.herdr)["ours"])
        self.assertIsNone(self.panel()["unknown"])
        self.assertTrue((self.home / "attention").is_dir())

    def test_a_bad_pointer_is_not_a_request_to_follow_the_link(self) -> None:
        self.target.symlink_to(self.home / "core/herdr/attention")
        self.pointer.write_text("shop\n", encoding="utf-8")
        self.assertIn("one absolute home path", attention.mod_link(self.home, self.herdr)["pointer_problem"])
        out = self.panel()
        self.assertEqual(out["commands"], [])
        self.assertIn("cos-home", out["unknown"])

    def test_panel_without_manager_toml_shows_unknown(self) -> None:
        self.target.symlink_to(self.other / "core/herdr/attention")
        self.pointer.write_text(f"{self.home}\n", encoding="utf-8")
        (self.home / "manager.toml").unlink()
        out = self.panel()
        self.assertIn("not a manager's home (no manager.toml)", out["unknown"])
        self.assertFalse((self.home / "attention").exists())
        self.assertFalse((self.other / "attention").exists())
