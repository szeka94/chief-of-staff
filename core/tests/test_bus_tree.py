"""Test classification without loading install code or delivering events."""

from __future__ import annotations

import sys
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from bus.event import Event
from bus.tree import UNSURE, Drop, Keep, Pick, Raise, Route, Rule, RuleInput, classify, find_leaf, walk


class TreeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.event = Event("orders:1", "orders", "statement", "Private text", 1, facts={"initiative": "shop"})

    def test_rule_receives_only_structured_fields(self) -> None:
        def matches(data: RuleInput) -> bool:
            self.assertEqual(set(vars(data)), {"source", "kind", "level", "facts"})
            self.assertEqual((data.source, data.kind, data.level), ("orders", "statement", "important"))
            self.assertEqual(data.facts["initiative"], "shop")
            return True

        route = Route(("im.shop", "manager"), fyi=("im.blog",), labels=("statement",))
        clock = iter((1.0, 1.125))
        result = classify(self.event, Rule("shop", matches, route, Keep()), clock=lambda: next(clock))
        self.assertEqual(result.leaf, route)
        self.assertEqual(result.path, ("shop",))
        self.assertEqual(result.labels, ("shop", "statement"))
        self.assertEqual(result.classified_by, "rule:shop")
        self.assertEqual(result.confidence, 1)
        self.assertEqual(result.cost_ms, 125)

    def test_raising_rule_stops_at_current_branch(self) -> None:
        def broken(data: RuleInput) -> bool:
            return bool(data.facts["topic"])

        rule = Rule("payments", broken, Keep(), Raise("review"))
        result = classify(self.event, Pick("initiative", lambda _: "shop", {"shop": rule}))
        self.assertIs(result.leaf, UNSURE)
        self.assertEqual(result.path, ("shop",))
        self.assertEqual(result.unsure_at, "payments")
        self.assertEqual(result.steps, ("initiative", "payments"))

    def test_pick_unsure_no_branch_and_fallback(self) -> None:
        pick = Pick("initiative", lambda _: "acme", {"shop": Keep()})
        result = classify(self.event, pick)
        self.assertIs(result.leaf, UNSURE)
        self.assertEqual(result.path, ())
        self.assertEqual(result.labels, ("unclassified",))
        dead = classify(self.event, replace(pick, unsure=None))
        self.assertIsNone(dead.leaf)
        self.assertIsNone(dead.unsure_at)
        self.assertEqual(classify(self.event, replace(pick, unsure=Raise("decision"))).leaf, Raise("decision"))

    def test_false_rule_takes_no_edge_without_a_match(self) -> None:
        result = classify(self.event, Rule("routine", lambda _: False, Drop("routine"), Keep()))
        self.assertEqual(result.path, ())
        self.assertEqual(result.leaf, Keep())

    def test_urgent_drop_is_replaced_inside_branch_and_at_root(self) -> None:
        drop = Drop("routine")
        root = Pick("initiative", lambda _: "shop", {"shop": Rule("routine", lambda _: True, drop)})
        self.assertEqual(classify(self.event, root).leaf, drop)
        urgent = replace(self.event, level="urgent")
        result = classify(urgent, root)
        self.assertEqual(result.path, ("shop", "routine"))
        self.assertTrue(result.drop_refused)
        self.assertEqual(result.leaf, Route(("im.shop", "manager"), level="urgent"))
        self.assertEqual(classify(urgent, drop).leaf, Route(("manager",), level="urgent"))

    def test_walk_and_find_leaf_use_paths_not_extra_labels(self) -> None:
        route = Route(("manager",), labels=("statement",))
        root = Pick("initiative", lambda _: "shop", {"shop": route, "blog": route})
        self.assertEqual(list(walk(root)), [((), root), (("shop",), route), (("blog",), route), ((), UNSURE)])
        self.assertEqual(find_leaf(root, "blog"), (("blog",), route))
        self.assertIsNone(find_leaf(root, "statement"))
