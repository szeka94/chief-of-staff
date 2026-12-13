"""Attention tools are bound to the caller's hub."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from hub import AGENT, Spool
from hubtools.attention_tools import AttentionTools, specs


class AttentionTests(unittest.TestCase):
    def test_worker_can_list_its_items(self):
        with TemporaryDirectory() as tmp, patch.dict("os.environ", {}, clear=True):
            home = Path(tmp)
            h = AttentionTools(home, role=AGENT, herdr=Mock(available=lambda: False), spool=Spool(home / "hub"))
            tools = specs(h)
            self.assertEqual(set(tools), {"raise", "answer", "attention"})
            self.assertEqual(tools["attention"]["handler"](), "no open items you raised")
