"""Public Codex messages cross the same boundary as other chat adapters."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import agent_read
import codex_record
from chat import transcript
from chat.timeline import Timeline


class CodexRead(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.sid = "01912345-1234-7123-8123-123456789abc"
        day = datetime.fromtimestamp((UUID(self.sid).int >> 80) / 1000, timezone.utc)
        path = self.root / ".codex/sessions" / day.strftime("%Y/%m/%d")
        path.mkdir(parents=True)
        self.path = path / f"rollout-test-{self.sid}.jsonl"
        self.row("session_meta", {"id": self.sid, "cwd": str(self.root)})
        path = agent_read.record_path(self.root, "codex", str(self.root), self.sid)
        self.record = transcript.Record(path, "codex", str(self.root), self.sid)
        self.make = partial(Timeline, "codex", check_item=lambda _: None)

    def row(self, kind, payload):
        with self.path.open("a") as f:
            print(json.dumps({"type": kind, "payload": payload}), file=f)

    def message(self, kind, text):
        self.row(
            "event_msg", {"type": "item_completed", "item": {"type": kind, "content": [{"type": "text", "text": text}]}}
        )

    def test_chat(self):
        self.message("UserMessage", "hello")
        self.message("Reasoning", "hidden")
        self.message("AgentMessage", "world")
        read = transcript.read(self.record, "", limit=20, make=self.make)
        self.assertEqual([x["type"] for x in read.events], ["owner", "assistant"])
        self.message("UserMessage", "[cos hub] message")
        more = transcript.read(self.record, read.cursor, limit=20, make=self.make)
        self.assertEqual([x["type"] for x in more.events], ["hub_in"])
        self.assertFalse(transcript.read(self.record, more.cursor, limit=20, make=self.make).events)

    def test_binding(self):
        for other in (self.record._replace(cwd="/other"), self.record._replace(session="different")):
            with self.assertRaises(ValueError):
                transcript.read(other, "", limit=20, make=self.make)

    def test_activity_and_public_tool_outcomes(self):
        self.row("response_item", {"type": "custom_tool_call", "call_id": "call_1", "input": "SECRET"})
        read = transcript.read(self.record, "", limit=20, make=self.make)
        self.assertTrue(read.events[0]["active"])
        for item in [
            {
                "type": "McpToolCall",
                "server": "cos",
                "tool": "status",
                "arguments": "SECRET",
                "result": {"content": "SECRET"},
            },
            {
                "type": "CommandExecution",
                "command": ["SECRET"],
                "exit_code": 2,
                "duration": {"secs": 1, "nanos": 500000000},
            },
            {"type": "FileChange", "changes": {"SECRET": {}}, "status": "declined"},
            {"type": "McpToolCall", "server": "bad name", "tool": "bad name", "result": {"isError": True}},
        ]:
            self.row("event_msg", {"type": "item_completed", "item": item})
        self.row("response_item", {"type": "custom_tool_call_output", "call_id": "call_1", "output": "SECRET"})
        self.message("AgentMessage", "done")
        all_events = transcript.read(self.record, read.cursor, limit=20, make=self.make).events
        self.assertNotIn("SECRET", json.dumps(all_events))
        self.assertEqual(
            [x["tool"] for x in all_events if x["type"] == "step"], ["cos.status", "Shell", "Apply patch", "MCP.tool"]
        )
        self.assertEqual(
            [x["status"] for x in all_events if x["type"] == "step_result"], ["ok", "error", "denied", "error"]
        )
        self.assertEqual(all_events[2]["summary"], "exit 2 · 1.5 s")
        self.assertFalse(all_events[-2]["active"])
        self.assertEqual(all_events[-1]["text"], "done")
        old = read.cursor.replace("cx3.", "cx2.")
        self.assertTrue(transcript.read(self.record, old, limit=20, make=self.make).reset)
        for event in all_events:
            read = transcript.read(self.record, read.cursor, limit=1, make=self.make)
            self.assertEqual(read.events, [event])
        self.assertFalse(transcript.read(self.record, read.cursor, limit=1, make=self.make).events)

    def test_tail_drops_an_orphan_result_without_losing_the_reply(self):
        self.row("event_msg", {"type": "item_completed", "item": {"type": "CommandExecution", "exit_code": 0}})
        self.message("AgentMessage", "done")
        page = transcript.read(self.record, "", limit=2, make=self.make)
        self.assertEqual([x["type"] for x in page.events], ["assistant"])

    def test_a_managers_launch_prompt_is_not_owner_speech(self):
        launch = "You are the installed manager in Herdr. Read your records.\nHerdr launch ID: " + "a" * 32
        self.message("UserMessage", launch)
        self.message("UserMessage", "You are the installed one, I said")
        self.message("AgentMessage", "Ready")
        with self.path.open() as src:
            rows = (json.loads(line) for line in src)
            said = [m["content"] for m in codex_record.messages(rows, str(self.root), self.sid)]
        self.assertEqual(said, ["You are the installed one, I said", "Ready"])
        read = transcript.read(self.record, "", limit=20, make=self.make)
        self.assertEqual([x["type"] for x in read.events], ["notice", "owner", "assistant"])

    def test_a_rollout_swapped_for_a_link_or_a_pipe_is_not_read(self):
        here = codex_record.locate(self.root, str(self.root), self.sid)
        self.assertEqual(here, self.path)
        real = self.path.with_name("elsewhere.jsonl")
        self.path.rename(real)
        self.path.symlink_to(real)
        self.assertIsNone(codex_record.locate(self.root, str(self.root), self.sid))
        self.path.unlink()
        os.mkfifo(self.path)
        self.assertIsNone(codex_record.locate(self.root, str(self.root), self.sid))
