"""Exercise the one-time import and its handoff from legacy spool to log."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from message_import import configure_messages, import_mailboxes
from message_queue import MessageQueue
from test_cos_mcp import Base, hub, instance


class ImportTest(Base):
    """Use the real ledger and log with only temporary mailboxes."""

    def test_imports_only_undelivered_entries_and_leaves_originals_in_place(self) -> None:
        """A baseline mark is not a delivery receipt; reports remain quiet."""
        task = instance.write_entry(self.shop / "inbox", "task", "shop", "Count stock", "Original brief")
        report = instance.write_entry(self.shop / "outbox", "report", "shop", "Counted", "Original report")
        skipped = instance.write_entry(self.shop / "outbox", "decision", "shop", "Order stock", "Original decision")
        self.spool.mark(str(task))
        self.spool.mark(f"delivered:{skipped.resolve()}")
        originals = {path: path.read_bytes() for path in (task, report, skipped)}
        queue = configure_messages(self.home, self.spool, lambda: self.t[0], mode="log")
        assert queue is not None
        import_mailboxes(queue, self.spool.root)
        rows = queue.log.read()
        self.assertEqual({row["file"] for row in rows}, {str(task), str(report)})
        self.assertEqual(len(rows), 2)
        self.assertNotIn("Original brief", str(rows))
        queue.handoff({"manager": "t1", "im.shop": "t2"}, self.spool)
        self.assertFalse(self.queued("t1"))
        self.assertIn(str(report), queue.take("manager", self.spool)[0])
        self.assertEqual({path: path.read_bytes() for path in originals}, originals)
        instance.write_entry(self.shop / "outbox", "report", "shop", "Later", "Not imported")
        import_mailboxes(queue, self.spool.root)
        self.assertEqual(queue.log.read(), rows)

    def test_import_surfaces_a_malformed_entry_without_losing_its_file(self) -> None:
        """An unreadable entry still reaches the recipient as a pointer with its parse error."""
        path = self.shop / "inbox" / "stock.md"
        path.parent.mkdir()
        path.write_text("Count stock, but without frontmatter.\n", encoding="utf-8")
        (self.home / "manager.toml").write_text('[hub]\nmessages = "log"\n', encoding="utf-8")
        im = self.hub(self.shop, "t2")
        result = im.read_messages()
        self.assertIn("no frontmatter: the file must start with a --- line", result)
        self.assertIn(str(path), result)
        self.assertEqual(path.read_text(encoding="utf-8"), "Count stock, but without frontmatter.\n")

    def test_other_modes_keep_the_legacy_baseline(self) -> None:
        """Classic and dual modes still baseline the legacy ledger."""
        path = instance.write_entry(self.shop / "inbox", "task", "shop", "Count", "Count stock")
        self.assertIsNone(configure_messages(self.home, self.spool, lambda: self.t[0], mode="mailbox"))
        self.assertFalse(self.spool.mark(str(path)))
        self.assertIsInstance(configure_messages(self.home, self.spool, lambda: self.t[0], mode="both"), MessageQueue)

    def test_switching_from_both_does_not_duplicate_unread_work(self) -> None:
        """A quiet report already in the queue is not imported a second time."""
        config = self.home / "manager.toml"
        config.write_text('[hub]\nmessages = "both"\n', encoding="utf-8")
        self.hub(self.shop, "t2").send("manager", "Report", "report", "Stock")
        config.write_text('[hub]\nmessages = "log"\n', encoding="utf-8")
        manager = self.hub(self.home, "t1")
        self.assertEqual(len(manager.dispatch.queue.unread("manager")), 1)
        self.assertEqual(len(manager.dispatch.queue.log.read()), 1)

    def test_legacy_spool_and_import_deliver_only_once(self) -> None:
        """A pending legacy spool copy is replaced by the imported log pointer."""
        path = instance.write_entry(self.shop / "inbox", "task", "shop", "Count", "Count stock")
        self.spool.put("t2", hub.message(hub.Agent("t1", "manager"), "t2", "Count stock", "task", "Count", str(path)))
        (self.home / "manager.toml").write_text('[hub]\nmessages = "log"\n', encoding="utf-8")
        im = self.hub(self.shop, "t2")
        self.assertEqual(im.dispatch.run_once(), 1)
        self.assertEqual(len(self.pushed["t2"]), 1)
        self.assertIn(str(path), self.pushed["t2"][0][0])
        self.assertTrue(path.exists())
