"""Workers reach the manager without creating mailbox entries or starting anyone."""

from __future__ import annotations

from unittest import mock

from test_cos_mcp import Base, cos_mcp, hub


class WorkerMessages(Base):
    def test_both_worker_roles_deliver_one_copy_to_their_own_initiative_manager(self) -> None:
        manager = self.hub(self.home, "t1")
        im = self.hub(self.shop, "t2")
        hub.register(self.herdr, "t5", hub.INITIATIVE_MANAGER, channel=False, initiative="blog")
        for worker, target, role in (
            (self.shell("t3"), "manager", "ticket agent"),
            (self.hub(self.shop, "t3", agent=True, opened_by="t2"), "t1", "agent"),
        ):
            with self.subTest(role=role):
                self.assertIn("queued for t1", worker.send(target, "Checkout is ready.", "question", "Checkout"))
                self.assertEqual(manager.dispatch.run_once(), 1)
                text, meta = self.pushed["t1"][-1]
                self.assertIn(f"question from t3 ({role} of shop", text)
                self.assertIn("shop's initiative manager has a copy. Answer through it unless it is down.", text)
                self.assertNotIn('send to "t3"', text)
                self.assertEqual(meta, {"sender": "t3", "kind": "question"})
                self.assertEqual(im.dispatch.run_once(), 1)
                copy, meta = self.pushed["t2"][-1]
                self.assertIn(": Checkout\n\nCopy of what t3 sent the manager:\n\nCheckout is ready.", copy)
                self.assertEqual(meta, {"sender": "t3", "kind": "fyi"})
                self.assertEqual(manager.dispatch.run_once() + im.dispatch.run_once(), 0)
        self.assertEqual(self.herdr.sent, [])  # No copy to blog's initiative manager.
        self.assertFalse((self.shop / "inbox").exists())
        self.assertFalse((self.shop / "outbox").exists())

    def test_a_down_initiative_manager_is_not_started(self) -> None:
        self.herdr.dead.add(self.tab_id("im"))
        worker = self.shell("t3")
        with mock.patch.object(worker, "wake", side_effect=AssertionError("must not start a copy recipient")):
            out = worker.send("manager", "Checkout is blocked.")
        self.assertIn("queued for t1", out)
        self.assertIn("No copy: shop's initiative manager isn't running.", out)
        self.assertFalse((self.spool.root / "mail" / "t2").exists())
        self.assertEqual(self.herdr.calls, [])
        self.assertEqual(self.hub(self.home, "t1").dispatch.run_once(), 1)
        text, _ = self.pushed["t1"][-1]
        self.assertIn('send to "t3"', text)
        self.assertNotIn("has a copy", text)

    def test_live_recipients_without_channels_get_typed_delivery(self) -> None:
        for terminal in ("t1", "t2"):
            self.herdr.labels[terminal]["cos.hub"] = "tools"
        self.assertIn("typed into t1", self.shell("t3").send("manager", "Checkout is ready."))
        by_recipient = dict(self.herdr.sent)
        self.assertEqual(set(by_recipient), {"t1", "t2"})
        self.assertIn("Answer through it", by_recipient["t1"])
        self.assertIn("Copy of what t3 sent the manager", by_recipient["t2"])

    def test_an_opened_agent_without_an_initiative_needs_no_copy(self) -> None:
        worker = self.hub(self.home, "t6", agent=True)
        out = worker.send("manager", "The draft is ready.")
        self.assertIn("queued for t1", out)
        self.assertNotIn("No copy", out)
        self.assertEqual(self.queued("t2"), [])
        self.assertEqual(self.hub(self.home, "t1").dispatch.run_once(), 1)
        self.assertNotIn("has a copy", self.pushed["t1"][-1][0])

    def test_a_down_manager_is_still_unreachable_to_a_worker(self) -> None:
        self.herdr.dead.add(self.tab_id("manager"))
        with self.assertRaisesRegex(cos_mcp.Refused, "manager isn't running"):
            self.shell("t3").send("manager", "Checkout is blocked.")
        self.assertEqual(self.queued("t2"), [])
