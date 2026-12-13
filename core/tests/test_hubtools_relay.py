"""The Claude Code relay ignores requests when there are no rules."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from hub import AGENT, Spool
from hubtools.relay import Relay


class RelayTests(unittest.TestCase):
    def test_unmatched_request_leaves_no_prompt(self):
        with TemporaryDirectory() as tmp, patch.dict("os.environ", {}, clear=True):
            home = Path(tmp)
            h = Relay(home, role=AGENT, herdr=Mock(), spool=Spool(home / "hub"))
            self.assertEqual(h.permission_request({"request_id": "shop", "tool_name": "Read"}), "")
            self.assertEqual(h.prompts, {})
