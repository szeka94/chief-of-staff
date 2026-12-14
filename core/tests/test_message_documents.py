"""Exercise document record fields and open task projection in-process."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from message_log import document_fields, message_entry
from message_queue import open_tasks


class DocumentFields(unittest.TestCase):
    def test_references_are_canonical_and_scoped(self):
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            brief = home / "initiatives/shop/briefs/stock.md"
            report = home / "reports/stock.md"
            for path in (brief, report):
                path.parent.mkdir(parents=True)
                path.touch()
            alias = brief.with_name("alias.md")
            alias.symlink_to(brief)
            fields = document_fields(home, "shop", "report", file=str(report), re=str(alias.relative_to(home)))
            self.assertEqual(fields, {"file": str(report), "re": str(brief)})
            entry = message_entry({}, "im.shop", {"kind": "report", "title": "Stock", "body": "Done", **fields})
            self.assertEqual(entry["re"], str(brief))
            for field in (str(report), str(brief.parent), str(brief) + "\x00", "missing.md"):
                with self.subTest(field=field), self.assertRaisesRegex(ValueError, "re must name"):
                    document_fields(home, "shop", "report", file="", re=field)
            with self.assertRaisesRegex(ValueError, "file must name"):
                document_fields(home, "blog", "decision", file=str(brief), re="")

    def test_manager_can_point_to_its_own_report_without_an_initiative(self):
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            report = home / "reports/note.md"
            report.parent.mkdir()
            report.touch()
            fields = document_fields(home, "", "decision", file="reports/note.md", re="")
            self.assertEqual(fields["file"], str(report))


class OpenTasks(unittest.TestCase):
    def test_only_later_report_from_primary_recipient_to_sender_closes_task(self):
        brief = "initiatives/shop/briefs/stock.md"
        task = {"type": "message", "from": "manager", "to": "im.shop", "kind": "task", "file": brief, "mailbox": ""}
        report = {"type": "message", "from": "im.shop", "to": "manager", "kind": "report", "re": brief}
        other = {**task, "to": "agent.stock", "cc": ["im.shop"]}
        rows = [
            report,
            {"type": "event"},
            {**task, "file": ""},
            {key: value for key, value in task.items() if key != "mailbox"},
            task,
            other,
            {**report, "from": "im.blog"},
            {**report, "to": "agent.stock"},
            {**report, "kind": "decision"},
        ]
        self.assertEqual(open_tasks(rows, "im.shop"), [task])
        self.assertEqual(open_tasks([*rows, report]), [other])
        self.assertEqual(open_tasks([*rows, report, task], "im.shop"), [task])

    def test_latest_task_is_kept_per_brief_sender_and_recipient(self):
        task = {
            "type": "message",
            "from": "manager",
            "to": "im.shop",
            "kind": "task",
            "title": "First stock check",
            "file": "initiatives/shop/briefs/stock.md",
            "mailbox": "",
        }
        updated = {**task, "title": "Revised stock check"}
        other_sender = {**task, "from": "agent.stock"}
        other_brief = {**task, "file": "initiatives/shop/briefs/orders.md"}
        rows = [task, other_sender, other_brief, updated]
        self.assertCountEqual(open_tasks(rows, "im.shop"), [updated, other_sender, other_brief])
        reply = {"type": "message", "from": "im.shop", "to": "manager", "kind": "report", "re": task["file"]}
        self.assertCountEqual(open_tasks([*rows, reply], "im.shop"), [other_sender, other_brief])
