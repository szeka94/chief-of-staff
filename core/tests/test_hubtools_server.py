"""The stdio server uses the composed hub's tools."""

from __future__ import annotations

import io
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from hub import AGENT, Spool
from hubtools import Hub
from hubtools.server import Server


class ServerTests(unittest.TestCase):
    def test_lists_the_hubs_tools_without_python_handlers(self):
        with TemporaryDirectory() as tmp, patch.dict("os.environ", {}, clear=True):
            home = Path(tmp)
            h = Hub(home, role=AGENT, herdr=Mock(), spool=Spool(home / "hub"))
            server = Server(h, out=io.StringIO())
            result = server.handle({"id": 1, "method": "tools/list"})
            self.assertEqual(
                result["result"]["tools"],
                [{key: value for key, value in tool.items() if key != "handler"} for tool in h.tools()],
            )
            self.assertTrue(server.ready.is_set())
