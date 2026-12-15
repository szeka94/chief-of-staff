"""The initiative loader recognises and validates loop entries."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import initiative


class InitiativeLoopTable(unittest.TestCase):
    def test_table_is_optional_and_loaded(self):
        with TemporaryDirectory() as folder:
            home = Path(folder)
            notes = initiative.notes_folder(home, "shop")
            notes.mkdir(parents=True)
            path = notes / initiative.FILE
            parts = '[parts]\nblog = "printf blog"\n'
            path.write_text(parts, encoding="utf-8")
            self.assertEqual(initiative.load(home, "shop").loops, {})
            path.write_text(parts + '[loops.blog]\ncheck = "printf running"\n', encoding="utf-8")
            loaded = initiative.load(home, "shop")
            self.assertEqual(loaded.problems, [])
            self.assertEqual(loaded.loops["blog"].check, ("printf", "running"))
            path.write_text(parts + '[loops.blog]\nsocket = "shop.sock"\nwaiting_after = 0\n', encoding="utf-8")
            [problem] = initiative.load(home, "shop").problems
            self.assertIn("loops.blog: waiting_after", problem)
