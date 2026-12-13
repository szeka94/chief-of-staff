"""Initiative tools describe the caller's scope."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from hub import INITIATIVE_MANAGER, MANAGER, Spool
from hubtools.initiatives import Initiatives, specs


class InitiativeTests(unittest.TestCase):
    def test_scaffold_is_only_listed_for_the_manager(self):
        with TemporaryDirectory() as tmp, patch.dict("os.environ", {}, clear=True):
            home = Path(tmp)
            h = Initiatives(home, role=MANAGER, herdr=Mock(), spool=Spool(home / "hub"))
            self.assertEqual(specs(h)["new_initiative"]["handler"], h.new_initiative)
            h.role = INITIATIVE_MANAGER
            self.assertEqual(set(specs(h)), {"status", "start", "stop", "restart", "check"})
