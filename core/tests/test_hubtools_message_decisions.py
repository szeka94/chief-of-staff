"""Project log decisions into Attention without consuming the manager's queue."""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from hubtools.message_decisions import raise_decisions
from test_cos_mcp import Base, cos_mcp, instance

NOW = datetime(2030, 3, 10, 14, 5, tzinfo=timezone.utc)


class DecisionsTest(Base):
    """Use the actual decision dispatcher and Attention store."""

    def test_first_scan_raises_decisions_even_if_messages_have_been_read(self) -> None:
        """Distinct messages referencing one report stay distinct and replay is safe."""
        (self.home / "manager.toml").write_text('[hub]\nmessages = "log"\n', encoding="utf-8")
        manager = self.hub(self.home, "t1")
        im = self.hub(self.shop, "t2")
        document = self.shop / "reports" / "options.md"
        document.parent.mkdir()
        document.write_text("The proposed prices.", encoding="utf-8")
        for title in ("Price", "Timing"):
            im.send("manager", "Choose before ordering", "decision", title, file=str(document))
        self.assertIn("Price", manager.read_messages())
        queue = cos_mcp.attention.queue_dir(self.home)
        for _ in range(2):
            self.assertEqual(raise_decisions(self.home, 0, NOW, herdr=self.herdr, spool=self.spool), 2)
            self.assertEqual(len(list(queue.glob("*.md"))), 2)
        path = next(queue.glob("*.md"))
        item, body = cos_mcp.attention.load(queue, path.stem)
        self.assertEqual(item["file"], str(document))
        self.assertEqual(item["initiative"], "shop")
        self.assertIn("Choose before ordering", body)

    def test_missing_document_does_not_block_decisions(self) -> None:
        """Keep the summary and a note about the missing pointer, then read further decisions."""
        (self.home / "manager.toml").write_text('[hub]\nmessages = "log"\n', encoding="utf-8")
        im = self.hub(self.shop, "t2")
        document = self.shop / "reports" / "options.md"
        document.parent.mkdir()
        document.write_text("The proposed prices.", encoding="utf-8")
        im.send("manager", "Choose before ordering", "decision", "Price", file=str(document))
        document.unlink()
        im.send("manager", "Choose a date", "decision", "Timing")
        self.assertEqual(raise_decisions(self.home, 0, NOW, herdr=self.herdr, spool=self.spool), 2)
        queue = cos_mcp.attention.queue_dir(self.home)
        items = {}
        for path in queue.glob("*.md"):
            item, body = cos_mcp.attention.load(queue, path.stem)
            items[item["title"]] = body
        self.assertIn("Choose before ordering", items["Price"])
        self.assertIn(str(document), items["Price"])
        self.assertIn("Choose a date", items["Timing"])

    def test_import_keeps_existing_attention_identity(self) -> None:
        """Do not duplicate an open item already raised from the original mailbox file."""
        file = instance.write_entry(self.shop / "outbox", "decision", "shop", "Order stock", "Order now")
        attention = cos_mcp.attention
        queue = attention.queue_dir(self.home)
        ident = attention.from_decision(queue, file, "shop", instance.read_entry(file, "outbox"))
        (self.home / "manager.toml").write_text('[hub]\nmessages = "log"\n', encoding="utf-8")
        self.hub(self.home, "t1")
        raise_decisions(self.home, 0, NOW, herdr=self.herdr, spool=self.spool)
        self.assertEqual([path.stem for path in queue.glob("*.md")], [ident])
