"""The listener queue over real log and bookmark files in a temporary home."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from bus import bookmarks
from bus.levels import BusSettings
from bus.log import Log
from bus.waiting import digest, render_signal, take, waiting


class WaitingTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name) / ".signals" / "bus"
        self.log = Log(folder / "log", lambda: 1000.0)
        self.marks = folder / "bookmarks"

    def _signal(self, key, *, ts, due, level="info", role="owner", to="manager"):
        self.log.append({"type": "event", "id": key, "kind": "orders", "text": f"Order {key}", "ts": ts})
        return self.log.append(
            {"type": "delivery", "event_id": key, "to": to, "role": role, "ts": ts, "due": due, "level": level}
        )

    def _view(self, now, settings=None):
        return waiting(self.log, self.marks, "manager", now=now, settings=settings)

    def test_first_due_signal_readies_whole_batch_urgent_then_oldest(self):
        self._signal("shop:old", ts=10, due=20)
        self.assertEqual(self._view(500).signals, [])
        bookmarks.ensure(self.marks, "manager", self.log.tail_seq())
        first = self._signal("shop:1", ts=100, due=300)
        second = self._signal("shop:2", ts=200, due=400, role="fyi")
        urgent = self._signal("shop:3", ts=210, due=210, level="urgent")
        self._signal("blog:1", ts=50, due=50, to="im.blog")
        message = self.log.append({"type": "message", "to": "im.shop", "cc": ["manager"], "kind": "update"})
        not_due = self._view(209)
        self.assertFalse(not_due.due)
        self.assertEqual(not_due.pushable_signals, [])
        self.assertEqual([entry["seq"] for entry in not_due.pushable_messages], [message])
        ready = self._view(210)
        self.assertTrue(ready.due)
        self.assertEqual(ready.urgent, 1)
        self.assertEqual([entry["seq"] for entry in ready.pushable_signals], [urgent, first, second])
        self.assertEqual(ready.signals_seq, urgent)
        self.assertEqual(ready.messages_seq, message)

    def test_new_delivery_can_refer_to_an_event_before_registration(self):
        event = self.log.append({"type": "event", "id": "shop:1", "kind": "orders", "text": "Payout failed"})
        bookmarks.ensure(self.marks, "manager", event)
        delivery = self.log.append(
            {"type": "delivery", "event_id": "shop:1", "to": "manager", "role": "owner", "level": "urgent", "due": 1000}
        )
        view = self._view(1000)
        self.assertEqual(view.events["shop:1"]["seq"], event)
        self.assertEqual(view.signals_seq, delivery)
        self.assertEqual(view.messages_seq, event)

    def test_quiet_items_survive_later_pushes_and_take_clears_them(self):
        bookmarks.ensure(self.marks, "manager", 0)
        keep = self._signal("shop:1", ts=10, due=10, role="briefing")
        report = self.log.append({"type": "message", "to": "manager", "kind": "report"})
        self.assertFalse(self._view(500).due)
        signal = self._signal("shop:2", ts=400, due=500)
        message = self.log.append({"type": "message", "to": "manager", "kind": "update"})
        view = self._view(500)
        self.assertEqual([entry["seq"] for entry in view.pushable_signals], [signal])
        self.assertEqual([entry["seq"] for entry in view.pushable_messages], [message])
        self.assertEqual((view.skipped_signals, view.skipped_messages), ((keep,), (report,)))
        with bookmarks.lock(self.marks, "manager"):
            bookmarks.advance(self.marks, "manager", "messages", seq=message, add_held=view.skipped_messages)
            self.assertEqual(bookmarks.get(self.marks, "manager").signals, 0)
            bookmarks.advance(self.marks, "manager", "signals", seq=signal, add_held=view.skipped_signals)
        new = self._signal("shop:3", ts=600, due=900)
        result = take(self.log, self.marks, "manager", now=600)
        self.assertEqual([entry["seq"] for entry in result.messages], [report])
        self.assertEqual([entry["seq"] for entry in result.signals], [keep, new])
        self.assertEqual(set(result.events), {"shop:1", "shop:3"})
        self.assertEqual(result.skipped_signals, ())
        self.assertEqual(bookmarks.get(self.marks, "manager"), bookmarks.Bookmark(new, message))
        self.assertEqual(self._view(1000).signals + self._view(1000).messages, [])
        self.assertEqual(self.log.tail_seq(), new)

    def test_catch_up_groups_nonurgent_signals_but_keeps_urgent_text(self):
        bookmarks.ensure(self.marks, "manager", 0)
        self._signal("shop:1", ts=100, due=110)
        self._signal("shop:2", ts=200, due=210)
        self._signal("shop:3", ts=300, due=300, level="urgent")
        self.assertFalse(self._view(300, BusSettings(long_absence=201)).long_absence)
        view = self._view(300, BusSettings(long_absence=200))
        self.assertTrue(view.long_absence)
        self.assertEqual(
            digest(view.signals, view.events, long_absence=view.long_absence),
            ["URGENT [shop:3 · owner] orders: Order shop:3", "orders (2): shop:1, shop:2"],
        )
        self.assertEqual(len(digest(view.signals, view.events, long_absence=False)), 3)

    def test_render_roles_labels_action_and_notes(self):
        delivery = {
            "event_id": "shop:1",
            "level": "urgent",
            "role": "owner",
            "unsure": True,
            "notes": ["check", "retry"],
        }
        event = {
            "kind": "orders",
            "text": "Payout failed",
            "labels": ["shop/payments"],
            "tag": "shop",
            "action": "retry",
        }
        self.assertEqual(
            render_signal(delivery, event),
            "URGENT [shop:1 · owner · unsure] [shop/payments] orders: Payout failed → retry (notes: check | retry)",
        )
        self.assertEqual(
            render_signal({**delivery, "dead_letter": True, "notes": []}, {**event, "labels": [], "action": ""}),
            "URGENT [shop:1 · owner · dead-letter] [shop] orders: Payout failed",
        )
