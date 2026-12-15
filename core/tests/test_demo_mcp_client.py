"""Run the client against line streams without a server process."""

from __future__ import annotations

import json
import sys
import unittest
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from demo.mcp_client import McpClient, ToolReply


class ClientTests(unittest.TestCase):
    def test_wire_and_log(self):
        push = {"method": "notifications/claude/channel", "params": {"content": "Ping shop"}}
        ok = {"content": [{"type": "text", "text": "shop"}]}
        error = {**ok, "isError": True}
        incoming = StringIO(
            "".join(
                json.dumps(row) + "\n"
                for row in [
                    {"id": 1, "result": {"instructions": "Ann"}},
                    {"id": 2, "result": {"tools": [{"name": "status"}]}},
                    push,
                    {"id": 3, "result": ok},
                    {"id": 4, "result": error},
                    push,
                ]
            )
        )
        outgoing = StringIO()
        with TemporaryDirectory() as temp:
            log = Path(temp) / "im.shop.jsonl"
            client = McpClient(incoming, outgoing, log, lambda: 4.0)
            self.assertEqual(client.connect("session", "im.shop", bridge="pi"), {"instructions": "Ann"})
            self.assertEqual(client.list_tools(), [{"name": "status"}])
            self.assertEqual(client.call_tool("status", {}), ToolReply("shop"))
            self.assertEqual(client.call_tool("status", {}), ToolReply("shop", is_error=True))
            self.assertEqual(client.drain_pushes(), [push, push])
            self.assertEqual(client.drain_pushes(), [])
            rows = [json.loads(line) for line in log.read_text().splitlines()]
            self.assertEqual([row["type"] for row in rows], ["init", "push", "result", "result", "push"])
            self.assertTrue(all(row["role"] == "im.shop" and row["ts"] == 4 for row in rows))
        sent = [json.loads(line) for line in outgoing.getvalue().splitlines()]
        self.assertEqual(
            [row["method"] for row in sent],
            [
                "initialize",
                "notifications/initialized",
                "claude/channel/ready",
                "tools/list",
                "tools/call",
                "tools/call",
            ],
        )
        self.assertEqual([row.get("id") for row in sent], [1, None, None, 2, 3, 4])

    def test_protocol_errors(self):
        cases = [
            ("", EOFError),
            ('{"id": 3}\n', ValueError),
            ('{"id": 1, "error": {}}\n', ValueError),
            ('{"id": 1, "result": {}}\n', TypeError),
        ]
        with TemporaryDirectory() as temp:
            for text, error in cases:
                with self.subTest(text=text), self.assertRaises(error):
                    McpClient(StringIO(text), StringIO(), Path(temp) / "log", lambda: 0).list_tools()
