"""Checks are found by listing the folder, not a registration list."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from checks import _discovery


class Discovery(unittest.TestCase):
    def test_lists_check_modules_in_order(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("shop.py", "blog.py", "_helper.py", "acme.txt"):
                (root / name).touch()

            def load(name):
                module = ModuleType(name)
                module.problems = lambda home: [f"{name} at {home.name}"]
                return module

            self.assertEqual(
                _discovery.problems(root / "ann", root, load), ["checks.blog at ann", "checks.shop at ann"]
            )
