"""The package exports a hub that combines the tool concerns."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from hub import Spool
from hubtools import Hub, Refused


class HubTests(unittest.TestCase):
    def test_resolves_handlers_across_concerns(self):
        with TemporaryDirectory() as tmp, patch.dict("os.environ", {}, clear=True):
            home = Path(tmp)
            h = Hub.session(home, False, herdr=Mock(), spool=Spool(home / "hub"))
            self.assertEqual(h.call("read_messages", {}), "no messages")
            with self.assertRaisesRegex(Refused, "request_permission is for pi"):
                h.call("request_permission", {})
