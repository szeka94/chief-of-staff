"""Message specs retain their role gates and invoke the message methods."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from hub import AGENT, MANAGER, Spool
from hubtools.messages import Messages, specs


class MessageTests(unittest.TestCase):
    def test_only_managers_read_mailboxes(self):
        with TemporaryDirectory() as tmp, patch.dict("os.environ", {}, clear=True):
            home = Path(tmp)
            h = Messages(home, role=MANAGER, herdr=Mock(), spool=Spool(home / "hub"))
            self.assertEqual(specs(h)["read_messages"]["handler"](), "no messages")
            h.role = AGENT
            self.assertEqual(set(specs(h)), {"send", "list_agents"})
