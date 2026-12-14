"""The specialists package declares the layers of its components."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from specialists import LAYERS


class SpecialistsPackageTest(unittest.TestCase):
    def test_layers(self) -> None:
        self.assertEqual(LAYERS["__init__"], "model")
        self.assertEqual(LAYERS["store"], "store")
