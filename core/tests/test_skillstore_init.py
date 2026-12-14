"""The skill store package declares its component layers."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from skillstore import LAYERS


class SkillstorePackageTest(unittest.TestCase):
    def test_layers(self) -> None:
        self.assertEqual(LAYERS, {"__init__": "model", "provider": "logic"})
