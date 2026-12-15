"""Exercise send, read, and the old sources together in a log-only home."""

from __future__ import annotations

from unittest.mock import patch

from test_cos_mcp import ROOT, Base, cos_mcp
from watch import load_sources


class LogOnlyTest(Base):
    """Both the portfolio and initiative sessions use the portfolio's setting."""

    def setUp(self) -> None:
        """Opt in without changing the signals engine."""
        super().setUp()
        (self.home / "manager.toml").write_text('[hub]\nmessages = "log"\n', encoding="utf-8")
        self.manager = self.hub(self.home, "t1")
        self.im = self.hub(self.shop, "t2")

    def test_offline_task_and_quiet_report_use_the_log_only(self) -> None:
        """An offline task waits and the report closes it without waking the manager."""
        brief, report = self.shop / "briefs" / "stock.md", self.shop / "reports" / "count.md"
        for document in (brief, report):
            document.parent.mkdir()
            document.write_text("Full document", encoding="utf-8")
        self.term("shop", "im", app="")
        self.herdr.labels.pop("t2")
        with patch.object(self.manager, "wake") as wake:
            self.manager.send("shop", "Count the stock", "task", "Stock", file=str(brief))
            wake.assert_not_called()
        self.assertIn("Stock", self.manager.status())
        self.assertIn(str(brief), self.im.read_messages())
        self.assertEqual(self.im.read_messages(), "no messages")
        self.term("shop", "im", app="claude-code")
        self.im.register()
        self.im.send("manager", "Counted the stock", "report", "Count", file=str(report), re=str(brief))
        self.assertEqual(self.manager.dispatch.run_once(), 0)
        self.assertNotIn("Stock", self.manager.status())
        self.assertIn(str(brief), self.manager.read_messages())
        self.assertFalse((self.shop / "inbox").exists())
        self.assertFalse((self.shop / "outbox").exists())

    def test_sources_follow_the_log_without_mailbox_folders(self) -> None:
        """The watchdog sees only the log and the decision source raises an item."""
        folder = ROOT / "core" / "sources"
        sources = {source.name: source for source in load_sources(folder, home=self.home)}
        inbox = next(source for source in load_sources(folder, home=self.shop) if source.name == "initiative_inbox")
        self.assertEqual(inbox.poll({}), [])
        self.assertEqual(sources["initiative_reports"].poll({}), [])
        watchdog = sources["initiative_watchdog"]
        memory: dict = {}
        with patch.object(watchdog, "sessions", return_value={}):
            self.assertEqual(watchdog.poll(memory), [])
            self.im.send("manager", "Choose a price", "decision", "Price")
            self.assertEqual(watchdog.poll(memory), [])
            self.assertTrue(memory["shop"]["started"])
        self.assertEqual(sources["attention_decisions"].poll({}), [])
        queue = cos_mcp.attention.queue_dir(self.home)
        self.assertEqual(len(list(queue.glob("*.md"))), 1)
