"""Send document pointers through the hub, queue, mailbox and status."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import patch

from test_cos_mcp import Base, cos_mcp


class HubDocuments(Base):
    def setUp(self):
        super().setUp()
        self.config = self.home / "manager.toml"
        self.config.write_text('[hub]\nmessages = "both"\n', encoding="utf-8")
        self.manager = self.hub(self.home, "t1")
        self.im = self.hub(self.shop, "t2")
        self.queue = self.manager.dispatch.queue
        self.brief = self.document("initiatives/shop/briefs/stock.md")
        self.report = self.document("initiatives/shop/reports/stock.md")

    def document(self, relative: str) -> Path:
        path = self.home / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("Ann's document body", encoding="utf-8")
        return path

    def test_task_survives_delivery_and_quiet_report_closes_it(self):
        self.manager.call(
            "send",
            {
                "to": "shop",
                "body": "Check stock",
                "kind": "task",
                "title": "Stock check",
                "file": str(self.brief.relative_to(self.home)),
            },
        )
        task = self.queue.open_tasks("im.shop")[0]
        mailbox = Path(task["mailbox"])
        self.assertEqual(task["file"], str(self.brief))
        self.assertEqual(task["body"], "Check stock")
        self.assertIn(str(self.brief), mailbox.read_text(encoding="utf-8"))
        self.queue.ingest_file(mailbox, cos_mcp.instance.read_entry(mailbox, "inbox"), None)
        self.assertEqual(self.queue.log.read(), [task])
        self.assertEqual(self.im.dispatch.run_once(), 1)
        self.assertIn(str(self.brief), self.pushed["t2"][0][0])
        self.assertEqual(self.pushed["t2"][0][1]["file"], str(self.brief))
        self.assertTrue(cos_mcp.instance.delivered(mailbox))
        self.assertEqual(self.queue.unread("im.shop"), [])
        for session in (self.manager, self.im):
            self.assertIn(f"open task: Stock check ({self.brief})", session.status())
        self.assertNotIn("Stock check", self.manager.status("blog"))
        self.im.send("manager", "Counted", "report", "Stock checked", file=str(self.report), re=str(self.brief))
        self.assertEqual(self.manager.dispatch.run_once(), 0)
        self.assertEqual(self.queue.open_tasks("im.shop"), [])
        self.assertNotIn("open task:", self.manager.status())
        reply = self.manager.read_messages()
        self.assertIn(f"(record: {self.report})", reply)
        self.assertIn(f"(in reply to: {self.brief})", reply)
        self.assertNotIn("Ann's document body", reply)
        self.assertTrue(cos_mcp.instance.delivered(next((self.shop / "outbox").glob("*.md"))))

    def test_offline_task_keeps_mailbox_and_waits_in_queue(self):
        self.term("shop", "im", app="")
        self.herdr.labels.pop("t2")
        with patch.object(self.manager, "wake", return_value="Started shop") as wake:
            reply = self.manager.send("shop", "Count it", "task", "Stock check", file=str(self.brief))
        wake.assert_called_once_with("shop")
        self.assertIn("Started shop", reply)
        self.assertIn("1 messages waiting", self.manager.status("shop"))
        self.assertIn(str(self.brief), self.im.read_messages())
        self.assertEqual(len(self.queue.open_tasks("im.shop")), 1)

    def test_worker_can_answer_its_task_without_a_mailbox(self):
        with patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"}):
            worker = self.hub(self.shop, "t3", agent=True, opened_by="t2")
        worker.register()
        self.im.send("t3", "Count it", "task", "Stock check", file=str(self.brief))
        self.assertEqual(worker.dispatch.run_once(), 1)
        self.assertIn(str(self.brief), self.pushed["t3"][0][0])
        self.assertIn("open task: Stock check", self.im.status())
        self.assertFalse((self.shop / "inbox").exists())
        worker.send("shop", "Counted", "report", re=str(self.brief))
        self.assertNotIn("open task:", self.im.status())
        self.assertIn(f"(in reply to: {self.brief})", self.im.read_messages())

    def test_invalid_pointers_do_not_write_or_queue(self):
        outside = self.document("initiatives/blog/briefs/stock.md")
        symlink = self.brief.with_name("elsewhere.md")
        symlink.symlink_to(outside)
        for path in (
            outside,
            symlink,
            self.report,
            self.brief.parent / "missing.md",
            self.brief.parent / "../briefs/stock.md",
        ):
            with self.subTest(path=path), self.assertRaisesRegex(cos_mcp.Refused, "file must name"):
                self.manager.send("shop", "Count it", "task", "Stock check", file=str(path))
        with self.assertRaisesRegex(cos_mcp.Refused, "re is only for a report"):
            self.im.send("manager", "Question", "question", re=str(self.brief))
        with self.assertRaisesRegex(cos_mcp.Refused, "stable session id"):
            self.manager.send("t3", "Count it", "task", "Stock check", file=str(self.brief))
        self.assertEqual(self.queue.log.read(), [])
        self.assertFalse((self.shop / "inbox").exists())
        self.assertFalse((self.shop / "outbox").exists())

    def test_document_task_sender_needs_a_session_to_receive_the_report(self):
        sender = self.shell("t3")
        with self.assertRaisesRegex(cos_mcp.Refused, "sender with a stable session id"):
            sender.send("manager", "Count it", "task", "Stock check", file=str(self.brief))
        self.assertEqual(self.queue.log.read(), [])

    def test_unset_mode_has_no_document_fields_or_document_status(self):
        self.config.unlink()
        manager = self.hub(self.home, "t1")
        tool = next(spec for spec in manager.tools() if spec["name"] == "send")
        self.assertNotIn("file", tool["inputSchema"]["properties"])
        self.assertNotIn("re", tool["inputSchema"]["properties"])
        with self.assertRaisesRegex(cos_mcp.Refused, 'messages = "both"'):
            manager.send("shop", "Count it", "task", "Stock check", file=str(self.brief))
        self.assertNotIn("open task", manager.status())
