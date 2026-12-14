"""Test queue handoff, receipts and the opted-in wire contract with stand-in terminals."""

from __future__ import annotations

import io
import json
import os
import sys
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import agent_record
import instance
from bus import bookmarks
from bus.entries import DeliverySpec, make_delivery, make_event
from bus.event import Event
from test_cos_mcp import Base, cos_mcp, hub

SESSION = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


class QueueHub(Base):
    def setUp(self):
        super().setUp()
        self.config = self.home / "manager.toml"
        self.config.write_text('[hub]\nmessages = "both"\n', encoding="utf-8")
        self.manager = self.hub(self.home, "t1")
        self.im = self.hub(self.shop, "t2")
        self.queue = self.manager.dispatch.queue

    def test_offline_recipient_queues_a_question_and_filed_task_in_order(self):
        term = self.term("shop", "im")
        term.update(app="")
        self.herdr.labels.pop("t2")
        self.assertIn("queued for shop", self.manager.send("shop", "First"))
        with patch.object(self.manager, "wake", return_value="Started shop") as wake:
            result = self.manager.send("shop", "Second", kind="task", title="Stock check")
            wake.assert_called_once_with("shop")
        self.assertIn("Started shop", result)
        self.assertIn("2 messages waiting", self.manager.status("shop"))
        self.manager.dispatch.run_once()
        self.assertEqual(self.queued("t2"), [])
        term.update(app="claude-code")
        self.im.register()
        self.assertEqual(self.im.dispatch.run_once(), 2)
        self.assertIn("First", self.pushed["t2"][0][0])
        self.assertIn("Second", self.pushed["t2"][1][0])
        self.assertNotIn("First", self.im.read_messages())
        self.assertIn("Second", self.im.read_messages())  # The mailbox record remains.
        file = next((self.shop / "inbox").glob("*.md"))
        self.assertTrue(instance.delivered(file))
        self.assertIn("0 messages waiting", self.manager.status("shop"))

    def test_quiet_report_is_counted_even_after_a_later_push(self):
        self.im.send("manager", "Quiet detail", "report", "Shop")
        self.im.send("manager", "Quick question")
        self.assertEqual(self.manager.dispatch.run_once(), 1)
        self.assertIn("Quick question", self.pushed["t1"][0][0])
        self.assertIn("manager · 1 messages waiting", self.manager.status())
        self.assertEqual(len(self.queue.unread("manager")), 1)
        result = self.manager.call("read_messages", {})
        self.assertIn("report from t2", result)
        self.assertIn("kind: report", result)
        self.assertEqual(self.queue.unread("manager"), [])

    def test_worker_copy_waits_without_waking_its_initiative_manager(self):
        self.term("shop", "im", app="")
        self.herdr.labels.pop("t2")
        worker = self.hub(self.shop, "t3", agent=True, opened_by="t2")
        with patch.object(worker, "wake") as wake:
            worker.send("manager", "Ready for review")
            wake.assert_not_called()
        self.assertEqual(self.manager.dispatch.run_once(), 1)
        self.assertIn("has a copy", self.pushed["t1"][0][0])
        self.assertIn("Copy of what", self.im.read_messages())

    def closed_worker(self):
        agent_record.save(
            self.home,
            {
                "session": SESSION,
                "harness": "claude",
                "initiative": "shop",
                "role": "agent",
                "tab": "review",
                "space": "shop",
                "folder": str(self.folder),
                "opened_by": "t2",
                "tab_id": "tab-1",
                "position": 1,
                "closed_at": self.t[0],
            },
        )
        self.term("shop", "review", app="")

    def test_worker_on_new_terminal_gets_queue_and_keeps_existing_scope_rules(self):
        self.closed_worker()
        with self.assertRaisesRegex(cos_mcp.Refused, "messages"):
            self.shell("t5").send(SESSION, "Not for blog")
        with self.assertRaisesRegex(cos_mcp.Refused, "no live agent"):
            self.manager.send("not-a-session", "Unknown worker")
        self.im.send(SESSION, "Resume this")
        waiting = f"worker {SESSION} · 1 messages waiting"
        self.assertIn(waiting, self.manager.status())
        self.assertIn(waiting, self.im.status())
        self.assertNotIn(waiting, self.manager.status("blog"))
        self.term("shop", "review", app="claude-code", terminal="t7")
        with patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": SESSION}):
            worker = self.hub(self.shop, "t7", agent=True, opened_by="t2")
        worker.register()
        self.assertIn("Resume this", worker.call("read_messages", {}))
        self.assertNotIn(waiting, self.manager.status())
        self.assertEqual(worker.dispatch.run_once(), 0)

    def test_worker_expiration_notifies_sender_and_manager(self):
        self.closed_worker()
        self.im.send(SESSION, "Abandoned question")
        self.t[0] += 86400
        self.assertEqual(self.manager.dispatch.run_once(), 1)
        self.assertEqual(self.im.dispatch.run_once(), 1)
        self.assertIn("Not delivered", self.pushed["t1"][0][0])
        self.assertIn("Abandoned question", self.pushed["t2"][0][0])
        self.assertEqual(self.manager.dispatch.run_once(), 0)

    def test_mailbox_written_by_hand_waits_for_a_down_recipient(self):
        self.term("shop", "im", app="")
        self.herdr.labels.pop("t2")
        path = instance.write_entry(self.shop / "inbox", "task", "shop", "Stock", "Count it")
        self.manager.dispatch.run_once()
        self.assertEqual(len(self.queue.unread("im.shop")), 1)
        self.assertFalse(instance.delivered(path))
        self.assertIn("Count it", self.im.read_messages())
        self.assertTrue(instance.delivered(path))

    def test_failed_channel_and_blocked_typed_transport_can_retry(self):
        self.manager.send("shop", "Try again")
        with patch.object(self.im, "notify", side_effect=BrokenPipeError), self.assertRaises(BrokenPipeError):
            self.im.dispatch.run_once()
        self.assertEqual(len(self.queue.unread("im.shop")), 1)
        self.assertEqual(self.im.dispatch.run_once(), 1)
        self.herdr.labels["t2"]["cos.hub"] = "tools"
        self.herdr.blocked.add("t2")
        self.manager.send("shop", "Wait for the draft")
        self.assertEqual(self.manager.dispatch.run_once(), 0)
        self.herdr.blocked.clear()
        self.t[0] += hub.RETRY
        self.assertEqual(self.manager.dispatch.run_once(), 1)
        self.assertIn("Wait for the draft", self.herdr.sent[0][1])

    def test_failed_append_leaves_the_mailbox_file_available_for_ingest(self):
        with patch.object(self.queue.log, "append", side_effect=OSError), self.assertRaises(OSError):
            self.manager.send("shop", "Recover from its mailbox", "task", "Stock check")
        self.manager.dispatch.run_once()
        self.assertEqual(len(self.queue.unread("im.shop")), 1)
        self.assertEqual(self.im.dispatch.run_once(), 1)
        self.assertIn("Recover from its mailbox", self.pushed["t2"][0][0])

    def test_typed_handoff_releases_its_claim_on_io_error(self):
        self.herdr.labels["t2"]["cos.hub"] = "tools"
        with patch.object(self.herdr, "send", side_effect=OSError):
            self.assertIn("retry", self.manager.send("shop", "Try again"))
        self.assertEqual(len(self.queue.unread("im.shop")), 1)
        self.assertEqual(self.manager.dispatch.run_once(), 1)

    def test_unknown_session_still_uses_live_transport_and_cannot_receive_a_quiet_report(self):
        self.assertIn("typed", self.manager.send("t3", "Live only"))
        with self.assertRaisesRegex(cos_mcp.Refused, "stable session id"):
            self.manager.send("t3", "Keep quiet", kind="report")

    def test_old_handoff_does_not_bounce_or_get_delivered_to_wrong_terminal(self):
        self.manager.send("shop", "For shop only")
        self.manager.dispatch.run_once()
        self.term("shop", "im", app="")
        self.herdr.labels.pop("t2")
        self.manager.dispatch.run_once()
        self.assertEqual(len(self.queue.unread("im.shop")), 1)
        self.assertEqual(self.queue.unread("manager"), [])

    def test_signal_connector_does_not_deliver_messages_or_pass_them_on_start(self):
        with self.config.open("a", encoding="utf-8") as config:
            config.write('[signals]\nengine = "bus"\n')
        manager = self.hub(self.home, "t1")
        self.im.send("manager", "Before signals")
        log = self.queue.log
        event = Event("orders:shop", "orders", "order", "Check stock", self.t[0], level="urgent")
        log.append(make_event(event))
        signal_seq = log.append(make_delivery(DeliverySpec(event.id, "manager", "fyi", "urgent", 0), self.t[0]))
        out = io.StringIO()
        server = cos_mcp.Server(manager, out=out)
        server.ready.set()
        self.assertFalse(server.messages_ready.is_set())
        stop = Mock()
        stop.is_set.return_value = False
        stop.wait.return_value = True
        manager.start_bus_connector(stop)
        self.assertEqual(out.getvalue(), "")
        server.watch(Mock(wait=Mock(side_effect=[False, True])))
        self.assertTrue(server.messages_ready.is_set())
        manager.start_bus_connector(stop)
        content = [json.loads(line)["params"]["content"] for line in out.getvalue().splitlines()]
        self.assertIn("Before signals", content[0])
        self.assertIn("Check stock", content[1])
        mark = bookmarks.get(self.queue.marks, "manager")
        self.assertEqual(mark.signals, signal_seq)
        self.im.send("manager", "Quiet", "report", "Shop")
        self.assertIn("report from t2", manager.read_messages())
        self.assertEqual(bookmarks.get(self.queue.marks, "manager").signals, signal_seq)

    def test_opted_in_tools_snapshot(self):
        worker = self.hub(self.shop, "t3", agent=True, opened_by="t2")
        tools = {"send", "read_messages", "status"}
        shape = {
            name: [
                {k: v for k, v in tool.items() if k != "handler"} for tool in session.tools() if tool["name"] in tools
            ]
            for name, session in (("manager", self.manager), ("initiative_manager", self.im), ("worker", worker))
        }
        actual = json.dumps(shape, indent=1, ensure_ascii=False) + "\n"
        path = Path(__file__).with_name("golden") / "durable-messages.json"
        if os.environ.get("COS_GOLDEN_WRITE") == "1":
            path.write_text(actual, encoding="utf-8")
        self.assertEqual(path.read_text(encoding="utf-8"), actual)

    def test_explicit_mailbox_and_reserved_log_keep_classic_delivery(self):
        for mode in ("mailbox", "log"):
            self.config.write_text(f'[hub]\nmessages = "{mode}"\n', encoding="utf-8")
            manager = self.hub(self.home, "t1")
            self.assertIsNone(manager.dispatch.queue)
            with self.assertRaisesRegex(cos_mcp.Refused, "isn't running"):
                manager.send("blog", "Wait")
