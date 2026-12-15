"""The owner file is opt-in, local to the home and safe to initialize twice."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "lib"))

from owner.store import init, read, write


class StoreTests(unittest.TestCase):
    """Use the real template and only temporary homes."""

    def test_init_reads_the_legacy_name_and_never_overwrites(self) -> None:
        """Use the rendered mission description, not the agent's front matter name."""
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            path, mission = home / "owner.toml", home / "mission.md"
            template = CORE / "templates/owner.toml"
            self.assertIsNone(read(path))
            text = (CORE / "templates/mission.md").read_text(encoding="utf-8").replace("{{owner}}", "Ann")
            mission.write_text(text, encoding="utf-8")
            init(path, template, mission)
            self.assertEqual(read(path), {"name": "Ann", "company": "", "language": "", "timezone": "", "tools": []})
            write(path, {"name": 'Ann "Acme"', "tools": ["mail"]})
            init(path, template, mission)
            self.assertEqual(read(path), {"name": 'Ann "Acme"', "tools": ["mail"]})
            self.assertEqual(mission.read_text(encoding="utf-8"), text)

    def test_missing_mission_and_bad_file(self) -> None:
        """Do not guess a legacy name or accept fields outside the profile."""
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            path = home / "owner.toml"
            init(path, CORE / "templates/owner.toml", home / "mission.md")
            self.assertIn('name = ""', path.read_text(encoding="utf-8"))
            path.write_text('name = "Ann"\n', encoding="utf-8")
            with self.assertRaises(ValueError):
                read(path)
