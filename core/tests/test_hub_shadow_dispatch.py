"""Check that mailbox and bounce shadow writes leave dispatch unchanged."""

from __future__ import annotations

import io
import os
import sys
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import hub
import instance
from bus.log import Log
from test_cos_mcp import OLD, Base


class ShadowDispatchTests(Base):
    def setUp(self):
        super().setUp()
        self.bus = self.home / ".signals" / "bus"
        self.bus.mkdir(parents=True)
        self.log = Log(self.bus / "log", lambda: self.t[0])

    def _handwrite(self, box, kind, title):
        path = instance.write_entry(self.shop / box, kind, "shop", title, "Details.")
        os.utime(path, (OLD, OLD))
        return path

    def test_mailbox_pass_keeps_baseline_and_logs_each_fresh_entry_once(self):
        self._handwrite("outbox", "escalation", "Already there")
        manager = self.hub(self.home, "t1")
        report = self._handwrite("outbox", "report", "Quiet")
        escalation = self._handwrite("outbox", "escalation", "By hand")
        self.herdr.dead.add(self.tab_id("im"))
        task = self._handwrite("inbox", "task", "Receiver down")
        self.assertEqual(manager.dispatch.run_once(), 1)
        self.assertEqual(manager.dispatch.run_once(), 0)
        entries = {entry["kind"]: entry for entry in self.log.read()}
        self.assertEqual(len(self.log.read()), 3)
        for kind, path, to in (
            ("report", report, "manager"),
            ("escalation", escalation, "manager"),
            ("task", task, "im.shop"),
        ):
            self.assertEqual((entries[kind]["file"], entries[kind]["to"]), (str(path), to))
        [(content, meta)] = self.pushed["t1"]
        self.assertIn("By hand", content)
        self.assertEqual(meta["file"], str(escalation))
        self.assertEqual(self.queued("t2"), [])

    def test_bounce_failure_does_not_stop_mailbox_or_bounce_delivery(self):
        manager = self.hub(self.home, "t1")
        self._handwrite("outbox", "escalation", "By hand")
        sender = hub.Agent("t1", hub.MANAGER)
        self.spool.put("t9", hub.message(sender, "t9", "Are you done?"))
        with redirect_stderr(io.StringIO()) as err, patch.object(Log, "append", side_effect=OSError):
            self.assertEqual(manager.dispatch.run_once(), 1)
            self.assertEqual(manager.dispatch.run_once(), 1)
        self.assertEqual(err.getvalue().count("could not append to the bus message log"), 2)
        self.assertEqual([meta["kind"] for _, meta in self.pushed["t1"]], ["escalation", "undelivered"])
        self.assertEqual(self.queued("t9"), [])

    def test_bounce_to_live_sender_logs_the_notice_not_the_original(self):
        manager = self.hub(self.home, "t1")
        sender = hub.Agent("t1", hub.MANAGER)
        self.spool.put("t9", hub.message(sender, "t9", "Are you done?"))
        self.assertEqual(manager.dispatch.run_once(), 0)
        (entry,) = self.log.read()
        self.assertEqual(entry["to"], "manager")
        self.assertEqual(entry["from"], {"id": "hub", "role": "hub", "initiative": "", "session": ""})
        self.assertEqual(entry["kind"], "undelivered")
        self.assertEqual(entry["body"], "Not delivered: its agent has ended. It said:\n\nAre you done?")
        self.assertEqual(manager.dispatch.run_once(), 1)
        self.assertEqual(len(self.log.read()), 1)
