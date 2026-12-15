"""Agent tool specs preserve the pi restart gate."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from hub import AGENT, MANAGER, Spool
from hubtools.agents import Agents, specs


class AgentTests(unittest.TestCase):
    def test_restart_listed_when_the_manager_has_pi_sessions(self):
        with TemporaryDirectory() as tmp, patch.dict("os.environ", {}, clear=True):
            home = Path(tmp)
            h = Agents(home, role=MANAGER, herdr=Mock(), spool=Spool(home / "hub"))
            self.assertEqual(set(specs(h)), {"open_agent", "read_agent", "close_agent"})
            (h.spool.root / "sessions").mkdir(parents=True)
            self.assertEqual(specs(h)["restart_agent"]["handler"], h.restart_agent)
            h.role = AGENT
            self.assertEqual(specs(h), {})
