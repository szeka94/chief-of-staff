"""Shared setup and call dispatch for a single hub session."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from hub import MANAGER, Spool
from hubtools.base import HubBase, Refused


class HubBaseTests(unittest.TestCase):
    def test_session_role_and_dispatch(self):
        with TemporaryDirectory() as tmp, patch.dict("os.environ", {}, clear=True):
            home = Path(tmp)
            session = HubBase.session(home, False, herdr=Mock(), spool=Spool(home / "hub"))
            handler = Mock(return_value="sent")
            with patch.object(session, "tools", return_value=[{"name": "send", "handler": handler}]):
                self.assertEqual(session.role, MANAGER)
                self.assertTrue(session.manages)
                self.assertEqual(session.call("send", {"to": "shop"}), "sent")
                handler.assert_called_once_with(to="shop")
                with self.assertRaisesRegex(Refused, "no tool"):
                    session.call("absent", {})
