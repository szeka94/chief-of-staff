"""Exercise the durable positions and runtime handoff with isolated folders."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import agent_record
from bus import bookmarks
from hub import Spool
from message_log import message_entry
from message_queue import MessageQueue


class QueueTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.now = 1_700_000_000.0
        self.queue = MessageQueue(self.home, lambda: self.now)
        self.spool = Spool(self.home / "run")
        self.origin = {"id": "t1", "role": "manager", "initiative": "", "session": ""}

    def put(self, to="im.shop", *, kind="question", body="For Ann", cc=()):
        row = message_entry(self.origin, to, {"kind": kind, "title": "Shop", "body": body}, cc=cc)
        self.queue.append(row)
        return row["id"]

    def envelopes(self, terminal):
        return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(self.spool.waiting(2e9).get(terminal, []))]

    def test_new_listener_starts_at_tail_but_the_first_send_waits(self):
        historic = message_entry(self.origin, "im.shop", {"kind": "question", "title": "Old", "body": "Old"})
        self.queue.log.append(historic)
        self.assertEqual(self.queue.unread("im.shop"), [])
        self.assertFalse(self.queue.marks.exists())
        new = self.put()
        self.assertEqual([row["id"] for row in self.queue.unread("im.shop")], [new])
        self.assertEqual(bookmarks.get(self.queue.marks, "im.shop").signals, 1)
        self.assertIn("For Ann", self.queue.take("im.shop", self.spool)[0])
        self.assertEqual(self.queue.take("im.shop", self.spool), [])
        self.assertEqual(bookmarks.get(self.queue.marks, "im.shop").signals, 1)

    def test_handoff_and_confirmation_preserve_a_quiet_report(self):
        self.put(kind="report", body="Quiet")
        self.put(body="First")
        self.put(body="Second")
        live = {"manager": "t1", "im.shop": "t2"}
        self.queue.handoff(live, self.spool)
        self.queue.handoff(live, self.spool)
        first, second = self.envelopes("t2")
        self.assertEqual([first["body"], second["body"]], ["First", "Second"])
        push = Mock()
        self.assertIsNone(self.queue.transmit(second, "im.shop", self.spool, push))
        self.assertFalse(self.queue.transmit(first, "im.blog", self.spool, push))
        push.assert_not_called()
        with self.assertRaises(OSError):
            self.queue.transmit(first, "im.shop", self.spool, Mock(side_effect=OSError))
        self.assertEqual([row["body"] for row in self.queue.unread("im.shop")], ["Quiet", "First", "Second"])
        self.assertTrue(self.queue.transmit(first, "im.shop", self.spool, push))
        self.assertFalse(self.queue.transmit(first, "im.shop", self.spool, push))
        self.assertTrue(self.queue.transmit(second, "im.shop", self.spool, push))
        self.assertEqual(push.call_count, 2)
        self.assertIn("Quiet", self.queue.take("im.shop", self.spool)[0])

    def test_claimed_handoff_is_not_republished_but_new_spool_recovers(self):
        self.put("agent.shop-worker")
        live = {"agent.shop-worker": "t3"}
        self.queue.handoff(live, self.spool)
        path = self.spool.waiting(2e9)["t3"][0]
        claimed = self.spool.claim(path)
        self.assertTrue(claimed.exists())
        self.queue.handoff(live, self.spool)
        self.assertEqual(self.envelopes("t3"), [])
        self.spool = Spool(self.home / "new-run")
        self.queue.handoff({"agent.shop-worker": "t7"}, self.spool)
        self.assertEqual(self.envelopes("t7")[0]["body"], "For Ann")

    def record_close(self, session):
        agent_record.save(
            self.home,
            {
                "session": session,
                "harness": "pi",
                "initiative": "shop",
                "role": "agent",
                "tab": "review",
                "space": "shop",
                "folder": str(self.home),
                "opened_by": "t2",
                "tab_id": "tab-1",
                "position": 1,
                "closed_at": self.now,
            },
        )

    def test_closed_worker_gets_a_day_and_dead_letter_goes_to_both_listeners(self):
        session = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
        worker = f"agent.{session}"
        self.origin.update(role="initiative-manager", initiative="shop", id="t2")
        self.record_close(session)
        self.now += 86399
        ident = self.put(worker)
        self.queue.expire([])
        self.assertEqual(len(self.queue.unread(worker)), 1)
        self.now += 1
        self.queue.expire([])
        self.queue.expire([])
        self.assertEqual(self.queue.unread(worker), [])
        dead = [row for row in self.queue.log.read() if row["type"] == "dead"]
        self.assertEqual([row["event_id"] for row in dead], [ident])
        for address in ("manager", "im.shop"):
            self.assertIn("Not delivered", self.queue.take(address, self.spool)[0])

    def test_resume_retires_the_older_close_time(self):
        session = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
        worker = f"agent.{session}"
        self.put(worker)
        self.record_close(session)
        self.now += 86400
        self.queue.expire([worker])
        # The next hub process sees an unrecorded exit, not the previous recorded one.
        self.queue = MessageQueue(self.home, lambda: self.now)
        self.queue.expire([])
        self.assertEqual(len(self.queue.unread(worker)), 1)
        self.now += 86400
        self.queue.expire([])
        self.assertEqual(self.queue.unread(worker), [])

    def test_unrecorded_exit_times_from_first_absence_and_a_live_pass_clears_it(self):
        worker = "agent.shop-worker"
        self.put(worker)
        self.now += 86400
        self.queue.expire([])
        self.assertEqual(len(self.queue.unread(worker)), 1)
        self.now += 86400
        self.queue.expire([worker])
        self.queue.expire([])
        self.assertEqual(len(self.queue.unread(worker)), 1)
        self.now += 86400
        self.queue.expire([])
        self.assertEqual(self.queue.unread(worker), [])

    def test_next_pass_notifies_a_dead_letter_if_the_previous_pass_stopped(self):
        worker = "agent.shop-worker"
        ident = self.put(worker)
        self.queue.log.append({"type": "dead", "event_id": ident, "to": worker, "reason": "Closed", "detail": "Shop"})
        self.queue.expire([])
        self.assertIn("Not delivered: Closed", self.queue.take("manager", self.spool)[0])

    def test_mailbox_ingest_has_a_durable_file_ledger(self):
        path = self.home / "shop" / "outbox" / "note.md"
        path.parent.mkdir(parents=True)
        path.write_text("---\n---\n  Details.\n", encoding="utf-8")
        meta = {"kind": "report", "title": "For Ann"}
        self.queue.ingest_file(path, meta, None)
        self.queue.ingest_file(path, meta, None)
        self.assertEqual(len(self.queue.log.read()), 1)
        self.assertIn("Details.", self.queue.take("manager", self.spool)[0])
        self.assertFalse(self.spool.mark(f"delivered:{path}"))
