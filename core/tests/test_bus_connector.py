"""Step the connector with a real log and bookmarks but no real session."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from bus import bookmarks, waiting
from bus.connector import Connector, ConnectorHooks
from bus.entries import DeliverySpec, MessageSpec, make_delivery, make_event, make_message
from bus.event import Event
from bus.levels import BusSettings


class ConnectorTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.bus = Path(folder.name)
        self.now = 100.0
        self.push = Mock()
        self.raise_attention = Mock()
        self.connector = self.make_connector("manager")
        self.log = self.connector.log
        self.marks = self.bus / "bookmarks"

    def make_connector(self, listener: str) -> Connector:
        hooks = ConnectorHooks(self.push, self.raise_attention, 42, "t1", "channel")
        return Connector(self.bus, listener, clock=lambda: self.now, settings=BusSettings(long_absence=10), hooks=hooks)

    def signal(self, key: str, to: str, *, role: str = "owner", level: str = "urgent", due: float = 0) -> int:
        ident = f"orders:{key}"
        self.log.append(make_event(Event(ident, "orders", "order", "Check order", self.now, level=level)))
        return self.log.append(
            make_delivery(
                DeliverySpec(ident, to, role, level, due, chain=(to,) if role == "owner" else ()),
                self.now,
            )
        )

    def message(self, ident: str, kind: str) -> int:
        return self.log.append(
            make_message(
                MessageSpec(ident, "im.shop", "initiative-manager", "shop", "manager", kind, "Shop", "Check order"),
                self.now,
            )
        )

    def test_messages_before_due_signals_and_preserve_quiet_items(self) -> None:
        self.connector.heartbeat()
        briefing = self.signal("brief", "manager", role="briefing", level="info")
        report = self.message("msg-1", "report")
        info = self.signal("info", "manager", role="fyi", level="info", due=1000)
        msg = self.message("msg-2", "question")
        self.assertEqual(self.connector.pass_once(), 1)
        self.assertEqual(bookmarks.get(self.marks, "manager").signals, 0)
        self.assertEqual(
            self.push.call_args.args[1],
            {
                "sender": "im.shop",
                "kind": "question",
                "listener": "manager",
                "message_id": "msg-2",
            },
        )
        self.now += 10
        urgent = self.signal("urgent", "manager")
        self.assertEqual(self.connector.pass_once(), 2)
        content, meta = self.push.call_args.args
        self.assertEqual(content, "URGENT [orders:urgent · owner] order: Check order\norder (1): orders:info")
        self.assertEqual(
            meta,
            {
                "sender": "signals",
                "kind": "signals",
                "listener": "manager",
                "event_ids": "orders:urgent,orders:info",
                "owned_ids": "orders:urgent",
            },
        )
        self.assertLess(info, urgent)
        mark = bookmarks.get(self.marks, "manager")
        self.assertEqual((mark.signals, mark.messages), (urgent, msg))
        self.assertEqual((mark.held_signals, mark.held_messages), ((briefing,), (report,)))
        self.assertEqual(self.connector.pass_once(), 0)
        view = waiting.take(self.log, self.marks, "manager", now=self.now)
        self.assertEqual([row["seq"] for row in view.signals + view.messages], [briefing, report])

    def test_failed_push_does_not_consume_signal_or_its_quiet_neighbor(self) -> None:
        self.connector.heartbeat()
        briefing = self.signal("brief", "manager", role="briefing")
        seq = self.signal("open", "manager")
        original = bookmarks.get(self.marks, "manager")
        self.push.side_effect = BrokenPipeError("channel closed")
        with self.assertRaises(BrokenPipeError):
            self.connector.pass_once()
        self.assertEqual(bookmarks.get(self.marks, "manager"), original)
        self.push.side_effect = None
        self.assertEqual(self.connector.pass_once(), 1)
        mark = bookmarks.get(self.marks, "manager")
        self.assertEqual((mark.signals, mark.held_signals), (seq, (briefing,)))

    def test_failed_second_message_does_not_repeat_first(self) -> None:
        self.connector.heartbeat()
        first = self.message("msg-1", "question")
        quiet = self.message("msg-2", "report")
        self.message("msg-3", "question")
        self.push.side_effect = [None, BrokenPipeError("channel closed")]
        with self.assertRaises(BrokenPipeError):
            self.connector.pass_once()
        self.assertEqual(bookmarks.get(self.marks, "manager").messages, first)
        self.push.side_effect = None
        self.assertEqual(self.connector.pass_once(), 1)
        self.assertEqual(bookmarks.get(self.marks, "manager").held_messages, (quiet,))

    def test_im_starts_at_tail_and_only_pushes_its_queue(self) -> None:
        old = self.signal("old", "im.shop")
        im = self.make_connector("im.shop")
        im.heartbeat()
        self.assertEqual(bookmarks.get(self.marks, "im.shop").signals, old)
        own = self.signal("new", "im.shop")
        self.signal("other", "manager")
        self.signal("owner", "owner", role="attention")
        self.assertEqual(im.pass_once(), 1)
        self.assertEqual(self.push.call_args.args[1]["event_ids"], "orders:new")
        self.raise_attention.assert_not_called()
        self.assertEqual(bookmarks.live_listeners(self.bus / "listeners", self.now, lambda pid: pid == 42), {"im.shop"})
        im.close()
        self.assertEqual(bookmarks.live_listeners(self.bus / "listeners", self.now, lambda _: True), set())
        self.assertEqual(bookmarks.get(self.marks, "im.shop").signals, own)

    def test_attention_retries_until_raised(self) -> None:
        seq = self.signal("owner", "owner", role="attention")
        self.raise_attention.side_effect = OSError("item not written")
        with self.assertRaises(OSError):
            self.connector.pass_once()
        self.assertEqual(bookmarks.get(self.marks, "owner").signals, 0)
        self.raise_attention.side_effect = None
        self.assertEqual(self.connector.pass_once(), 1)
        self.assertEqual(self.raise_attention.call_args.args[1]["id"], "orders:owner")
        self.assertEqual(bookmarks.get(self.marks, "owner").signals, seq)
        self.assertEqual(self.connector.pass_once(), 0)
        self.assertEqual(self.raise_attention.call_count, 2)

    def test_no_hooks_does_not_advertise_a_live_session(self) -> None:
        connector = Connector(self.bus, "manager", clock=lambda: self.now, settings=BusSettings())
        self.assertEqual(connector.pass_once(), 0)
        connector.close()
        self.assertFalse((self.bus / "listeners").exists())
