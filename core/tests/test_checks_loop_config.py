"""Check the loop table through the same discovery used by cos check."""

from __future__ import annotations

import sys
import unittest
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory

LIB = Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))

from checks import _discovery, loop_config


class LoopConfigCheck(unittest.TestCase):
    def test_checks_own_file_and_child_initiatives_without_probing(self):
        with TemporaryDirectory() as folder:
            home = Path(folder)
            notes = home / "initiatives" / "shop"
            notes.mkdir(parents=True)
            path = notes / "initiative.toml"
            self.assertEqual(loop_config.problems(home), [])
            path.write_text('[loops.shop]\ncheck = "shop-check"\n', encoding="utf-8")
            self.assertEqual(loop_config.problems(home), [])
            path.write_text('[loops.shop]\nsocket = "shop.sock"\nwaiting_after = false\n', encoding="utf-8")
            [problem] = loop_config.problems(notes)
            self.assertIn(f"{path}: loops.shop: waiting_after", problem)
            self.assertEqual(_discovery.problems(home, LIB / "checks", import_module), [problem])
