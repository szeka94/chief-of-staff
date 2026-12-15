"""Distinguish a live channel handoff from mail queued for an offline session."""

from __future__ import annotations

from test_cos_mcp import Base


class MessageReceiptTests(Base):
    def test_only_a_live_channel_is_described_as_a_push(self):
        (self.home / "manager.toml").write_text('[hub]\nmessages = "log"\n')
        manager = self.hub(self.home, "t1")
        shop = self.hub(self.shop, "t2")
        self.assertEqual(manager.send("shop", "Pricing note"), "queued for shop: its hub pushes it in")
        self.assertEqual(manager.send("blog", "Blog note"), "queued for blog")
        self.assertEqual(shop.dispatch.run_once(), 1)
        self.assertIn("Pricing note", self.pushed["t2"][0][0])
