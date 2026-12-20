"""Distinguish a live channel handoff from mail queued for an offline session."""

from __future__ import annotations

from unittest.mock import patch

from test_cos_mcp import Base


class MessageReceiptTests(Base):
    def test_another_dispatcher_claiming_the_head_is_not_a_confirmed_send(self):
        manager = self.hub(self.home, "t1")
        put = manager.spool.put

        def claim_first(to, msg):
            path = put(to, msg)
            manager.spool.claim(path)
            return path

        with patch.object(manager.spool, "put", side_effect=claim_first):
            reply = manager.send("t3", "Check the build")
        self.assertIn("receipt unconfirmed", reply)
        self.assertEqual(self.herdr.sent, [])

    def test_only_a_live_channel_is_described_as_a_push(self):
        (self.home / "manager.toml").write_text('[hub]\nmessages = "log"\n')
        manager = self.hub(self.home, "t1")
        shop = self.hub(self.shop, "t2")
        self.assertEqual(manager.send("shop", "Pricing note"), "queued for shop. Recipient receipt unconfirmed.")
        self.assertEqual(manager.send("blog", "Blog note"), "queued for blog. Recipient receipt unconfirmed.")
        self.assertEqual(shop.dispatch.run_once(), 1)
        self.assertIn("Pricing note", self.pushed["t2"][0][0])
