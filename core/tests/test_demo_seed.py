"""Render the seed into a disposable home and check its links and local git setup."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import paths
import toml_lite
from demo.model import derive_key
from demo.seed import SeedPaths, init_shop, materialize
from flat_toml import loads


class SeedTests(unittest.TestCase):
    def test_materialize(self):
        with TemporaryDirectory() as folder:
            target = Path(folder) / 'shop "blog" __DEMO_KEY__'
            target.mkdir()
            key = derive_key(target)
            seed = SeedPaths(paths.ROOT, target)
            materialize(seed, key)
            home = target / "home"
            machine = loads((home / "manager.toml").read_text())["machine"]
            self.assertEqual(machine, {"key": key, "herdr_home": str(target / ".herdr")})
            self.assertIn("Ann's Bakehouse", (home / "mission.md").read_text())
            self.assertEqual((home / "core").resolve(), paths.ROOT / "core")
            self.assertEqual((home / "docs").resolve(), paths.ROOT / "docs")
            self.assertEqual((home / ".claude" / "skills").resolve(), paths.ROOT / ".claude" / "skills")
            for name in ("shop", "blog", "acme"):
                self.check_initiative(home, name)
            init_shop(seed, {"HOME": str(target / "os-home"), "GIT_DIR": str(target / "blog")})
            self.assertIn("ann@example.invalid", (target / "work" / "shop" / ".git" / "config").read_text())
            self.assertFalse((target / "blog").exists())

    def check_initiative(self, home, name):
        ini = home / "initiatives" / name
        self.assertTrue((ini / "charter.md").is_file())
        self.assertTrue((ini / "state.md").is_file())
        self.assertEqual(
            toml_lite.loads((ini / "initiative.toml").read_text())["folder"], str(home.parent / "work" / name)
        )
        self.assertEqual(json.loads((home / "policies" / f"{name}.json").read_text())["version"], 1)
        if name == "acme":
            self.assertFalse((ini / "manager.toml").exists())
            return
        self.assertNotIn("machine", loads((ini / "manager.toml").read_text()))
        settings = json.loads((ini / ".claude" / "settings.json").read_text())
        self.assertEqual(settings["env"]["MANAGER_HOME"], str(ini))
        self.assertEqual((ini / ".claude" / "agents" / "initiative-manager.md").resolve(), ini / "mission.md")
