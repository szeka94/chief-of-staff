"""An instance uses the shared home resolver when no home is passed."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core/lib"))

import instance


class InstanceHomeTest(unittest.TestCase):
    """Keep instance scope and home selection separate."""

    def test_defaults_and_override(self) -> None:
        """An explicit home still wins, and no environment means the clone."""
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {}, clear=True):
            os.environ["XDG_CONFIG_HOME"] = folder  # no install is recorded there, as one may be on this machine
            home = Path(folder)
            self.assertEqual(instance.default_home(), ROOT)
            os.environ["MANAGER_HOME"] = folder
            self.assertEqual(instance.load().home, home)
            self.assertEqual(instance.load(home / "shop").home, home / "shop")
