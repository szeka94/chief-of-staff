"""Check document links when a brief lives at the manager-home root."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from message_log import document_fields, message_entry
from message_queue import open_tasks


class InstallBriefs(unittest.TestCase):
    def test_manager_brief_is_addressable_and_a_report_can_close_it(self):
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            brief = home / "briefs/shop-pricing.md"
            report = home / "reports/shop-pricing.md"
            for path in (brief, report):
                path.parent.mkdir()
                path.touch()
            task_fields = document_fields(home, "shop", "task", file="briefs/shop-pricing.md", re="")
            report_fields = document_fields(
                home, "shop", "report", file="reports/shop-pricing.md", re="briefs/shop-pricing.md"
            )
            self.assertEqual(task_fields["file"], str(brief))
            self.assertEqual(report_fields, {"file": str(report), "re": str(brief)})
            with self.assertRaises(ValueError):
                document_fields(home, "shop", "task", file=str(report), re="")
            manager = {"id": "t1", "initiative": "", "role": "manager", "session": ""}
            shop = {"id": "t2", "initiative": "shop", "role": "initiative-manager", "session": ""}
            task = message_entry(
                manager,
                "im.shop",
                {"kind": "task", "title": "Pricing", "body": "Check it", **task_fields, "mailbox": ""},
            )
            answer = message_entry(
                shop, "manager", {"kind": "report", "title": "Pricing", "body": "Checked", **report_fields}
            )
            self.assertEqual(open_tasks([task]), [task])
            self.assertEqual(open_tasks([task, answer]), [])
