"""Exercise routing with decisions produced by the tree in-process."""

from __future__ import annotations

import sys
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from bus.event import Event
from bus.levels import BusSettings
from bus.router import route
from bus.tree import UNSURE, Drop, Keep, Pick, Raise, Route, classify


class RouterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.event = Event("orders:1", "orders", "statement", "Shop statement", 10, facts={"initiative": "shop"})
        self.known = {"im.shop", "im.blog", "im.acme", "manager"}
        self.settings = BusSettings(wait_important=20)

    def test_only_first_known_owner_and_fyi_receive_initial_deliveries(self) -> None:
        leaf = Route(
            ("agent.acme", "im.shop", "im.shop", "manager"), fyi=("im.shop", "im.blog", "manager", "agent.acme")
        )
        records = route(self.event, classify(self.event, leaf), self.known, settings=self.settings, now=100)
        self.assertEqual(
            [(r["to"], r["role"]) for r in records], [("im.shop", "owner"), ("im.blog", "fyi"), ("manager", "fyi")]
        )
        self.assertEqual([r["chain"] for r in records], [["im.shop", "manager"], [], []])
        self.assertTrue(all(r["ts"] == 100 and r["due"] == 120 for r in records))

    def test_delivery_wait_uses_level_and_within_overrides(self) -> None:
        event = replace(self.event, within=3)
        leaf = Route(("manager",), level="info")
        [delivery] = route(event, classify(event, leaf), self.known, settings=self.settings)
        self.assertEqual((delivery["level"], delivery["due"]), ("info", 13))
        leaf = replace(leaf, within=0)
        [delivery] = route(event, classify(event, leaf), self.known, settings=self.settings)
        self.assertEqual(delivery["due"], 10)

    def test_unsure_uses_branch_not_event_facts(self) -> None:
        for branch, chain in (("shop", ["im.shop", "manager"]), ("acme", ["manager"]), ("", ["manager"])):
            with self.subTest(branch=branch):
                root = Pick("initiative", lambda _, branch=branch: branch, {"shop": UNSURE, "acme": UNSURE})
                decision = classify(self.event, root)
                [delivery] = route(self.event, decision, {"im.shop", "manager"}, settings=self.settings)
                self.assertEqual(delivery["chain"], chain)
                self.assertEqual(delivery["to"], chain[0])
                self.assertTrue(delivery["unsure"])
                self.assertFalse(delivery["dead_letter"])
                self.assertEqual(decision.labels, (branch or "unclassified",))

    def test_dead_letter_goes_to_manager_even_without_known_recipients(self) -> None:
        no_branch = Pick("initiative", lambda _: "acme", {"shop": Keep()}, unsure=None)
        for root, reason in ((no_branch, "no_branch"), (Route(("im.acme",)), "no_recipient")):
            with self.subTest(root=root):
                dead, delivery = route(self.event, classify(self.event, root), set(), settings=self.settings)
                self.assertEqual((dead["type"], dead["reason"], dead["event_id"]), ("dead", reason, self.event.id))
                self.assertEqual(
                    (delivery["to"], delivery["role"], delivery["chain"]), ("manager", "owner", ["manager"])
                )
                self.assertTrue(delivery["dead_letter"])

    def test_fyi_alone_cannot_replace_an_owner(self) -> None:
        leaf = Route(("agent.acme",), fyi=("im.blog",))
        dead, owner, fyi = route(self.event, classify(self.event, leaf), self.known, settings=self.settings)
        self.assertEqual(dead["type"], "dead")
        self.assertEqual((owner["to"], fyi["to"], fyi["role"]), ("manager", "im.blog", "fyi"))

    def test_briefing_and_attention_have_no_agent_chain(self) -> None:
        [briefing] = route(self.event, classify(self.event, Keep()), self.known, settings=self.settings)
        self.assertEqual((briefing["to"], briefing["role"], briefing["chain"]), ("manager", "briefing", []))
        [attention] = route(self.event, classify(self.event, Raise("review")), self.known, settings=self.settings)
        self.assertEqual((attention["to"], attention["role"], attention["chain"]), ("owner", "attention", []))
        self.assertEqual((attention["attention_kind"], attention["due"]), ("review", 10))

    def test_drop_is_logged_but_urgent_twin_is_delivered(self) -> None:
        root = Pick("initiative", lambda _: "shop", {"shop": Drop("Already filed")})
        [dropped] = route(self.event, classify(self.event, root), self.known, settings=self.settings)
        self.assertEqual((dropped["type"], dropped["path"], dropped["reason"]), ("drop", "shop", "Already filed"))
        urgent = replace(self.event, level="urgent")
        for decision in (classify(urgent, root), classify(self.event, root)):
            [delivery] = route(urgent, decision, self.known, settings=self.settings)
            self.assertEqual((delivery["type"], delivery["to"], delivery["level"]), ("delivery", "im.shop", "urgent"))
