"""The bus declares the layers of its components."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from bus import LAYERS


class BusPackageTest(unittest.TestCase):
    def test_model_layers(self) -> None:
        for name in ("__init__", "event", "levels", "tags"):
            self.assertEqual(LAYERS[name], "model")
