"""Test the shadow writer against the shared bus log, in-process."""

from __future__ import annotations

import io
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from bus.log import Log
from hub import AGENT, INITIATIVE_MANAGER, MANAGER, Agent
from message_log import ShadowLog

_NOW = 1_700_000_000.0


class ShadowLogTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.bus = self.home / ".signals" / "bus"
        self.shadow = ShadowLog(self.home, lambda: _NOW)
        self.log = Log(self.bus / "log", lambda: _NOW)
        self.sender = Agent("t1", AGENT, "shop", session="s-1")
        self.manager = Agent("t2", MANAGER)
        self.msg = {"from": "t1", "kind": "question", "title": "For Ann", "body": "First line\n" + "é" * 8000}

    def test_unset_does_not_create_any_state(self):
        self.shadow.append(self.sender, self.manager, self.msg)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_messages_share_signal_sequence_and_have_distinct_ids(self):
        self.log.append({"type": "event"})
        copy = Agent("t3", INITIATIVE_MANAGER, "shop")
        self.shadow.append(self.sender, self.manager, self.msg, copy=copy)
        self.shadow.append(self.manager, self.sender, {**self.msg, "from": "t2"})
        _, entry, reply = self.log.read()
        self.assertEqual((entry["seq"], reply["seq"], entry["ts"]), (2, 3, _NOW))
        self.assertNotEqual(entry["id"], reply["id"])
        self.assertEqual(
            entry,
            {
                "seq": 2,
                "ts": _NOW,
                "type": "message",
                "id": entry["id"],
                "from": {"id": "t1", "role": AGENT, "initiative": "shop", "session": "s-1"},
                "to": "manager",
                "cc": ["im.shop"],
                "kind": "question",
                "title": "For Ann",
                "body": self.msg["body"],
                "file": "",
                "re": "",
            },
        )
        self.assertEqual(reply["to"], "agent.s-1")

    def test_missing_session_does_not_turn_a_terminal_into_a_listener(self):
        self.bus.mkdir(parents=True)
        self.shadow.append(self.manager, Agent("t1", AGENT), self.msg)
        self.assertIsNone(self.log.read()[0]["to"])

    def test_append_failure_is_reported_even_for_a_broken_head(self):
        folder = self.bus / "log"
        folder.mkdir(parents=True)
        (folder / "head").write_text("not a sequence", encoding="ascii")
        err = io.StringIO()
        with redirect_stderr(err):
            self.shadow.append(self.sender, self.manager, self.msg)
        self.assertIn("could not append to the bus message log (ValueError)", err.getvalue())
        self.assertEqual(list(folder.glob("*.jsonl")), [])

    def test_a_truncated_compressed_segment_is_reported(self):
        folder = self.bus / "log"
        folder.mkdir(parents=True)
        (folder / "2023-01.jsonl.gz").write_bytes(b"\x1f\x8b")
        with redirect_stderr(io.StringIO()) as err:
            self.shadow.append(self.sender, self.manager, self.msg)
        self.assertIn("could not append to the bus message log (EOFError)", err.getvalue())

    def test_a_closed_diagnostic_stream_cannot_refuse_a_message(self):
        self.bus.mkdir(parents=True)
        err = io.StringIO()
        err.close()
        with redirect_stderr(err), patch.object(Log, "append", side_effect=OSError):
            self.shadow.append(self.sender, self.manager, self.msg)

    def test_mailbox_with_no_live_agents_keeps_both_role_identities(self):
        self.bus.mkdir(parents=True)
        for box, kind in (("outbox", "report"), ("inbox", "task")):
            path = self.home / "initiatives" / "shop" / box / "note.md"
            path.parent.mkdir(parents=True)
            path.write_text("---\n---\n  Details.\n", encoding="utf-8")
            self.shadow.mailbox(path, {"kind": kind, "title": "Note"}, None, None)
        report, task = self.log.read()
        self.assertEqual(
            report["from"], {"id": INITIATIVE_MANAGER, "role": INITIATIVE_MANAGER, "initiative": "shop", "session": ""}
        )
        self.assertEqual((report["to"], report["kind"], report["body"]), ("manager", "report", "Details."))
        self.assertEqual((task["to"], task["kind"], task["file"]), ("im.shop", "task", str(path)))
