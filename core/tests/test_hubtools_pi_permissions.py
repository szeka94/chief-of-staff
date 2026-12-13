"""Permission specs distinguish requesters from reviewers."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from hub import AGENT, MANAGER, Spool
from hubtools.pi_permissions import PiPermissions, specs


class PiPermissionTests(unittest.TestCase):
    def test_pi_worker_requests_and_pi_manager_can_review(self):
        with TemporaryDirectory() as tmp, patch.dict("os.environ", {"COS_HARNESS": "pi"}, clear=True):
            home = Path(tmp)
            h = PiPermissions(home, role=AGENT, herdr=Mock(), spool=Spool(home / "hub"))
            self.assertEqual(set(specs(h)), {"request_permission"})
            h.role = MANAGER
            self.assertEqual(specs(h)["decide_permission"]["handler"], h.decide_permission)
