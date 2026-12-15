"""Exercise Lookup and Model outcomes in the classifier."""

from __future__ import annotations

import sys
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from bus.event import Event
from bus.tree import UNSURE, Drop, Keep, Lookup, Model, ModelAnswer, Pick, Raise, classify, find_leaf


class TreeNodeTests(unittest.TestCase):
    def test_lookup_gets_only_facts_and_distinguishes_failures_from_unknown_answers(self) -> None:
        event = Event("orders:1", "orders", "order", "Private text", 1, facts={"initiative": "shop"})
        node = Lookup("books", "in_books", {"yes": Keep()}, unsure=None)

        def answer(name, ident, facts):
            self.assertEqual((name, ident, dict(facts)), ("in_books", "orders:1", {"initiative": "shop"}))
            return "yes"

        result = classify(event, node, lookups=answer)
        self.assertEqual((result.path, result.leaf, result.classified_by), ((), Keep(), "lookup:books"))
        self.assertEqual(find_leaf(node, ""), ((), Keep()))
        self.assertIsNone(classify(event, node, lookups=lambda *_: "unknown").leaf)
        self.assertIs(classify(event, node, lookups=lambda *_: None).leaf, UNSURE)
        self.assertIs(classify(event, node).leaf, UNSURE)

    def test_models_keep_lowest_confidence_and_never_take_a_low_confidence_leaf(self) -> None:
        event = Event("orders:1", "orders", "order", "Private text", 1)
        inner = Model("routine", lambda e: ModelAnswer("yes", 0.7 if e.text else 0), 0.7, {"yes": Drop("routine")})
        root = Model("initiative", lambda _: ModelAnswer("shop", 0.9), 0.8, {"shop": inner})
        accepted = classify(event, root)
        self.assertEqual(
            (accepted.leaf, accepted.confidence, accepted.classified_by), (Drop("routine"), 0.7, "model:routine")
        )
        unsafe = Pick("initiative", lambda _: "shop", {"shop": replace(inner, threshold=0.8, unsure=Raise("review"))})
        unsure = classify(event, unsafe)
        self.assertIs(unsure.leaf, UNSURE)
        self.assertEqual((unsure.path, unsure.unsure_at, unsure.confidence), (("shop",), "routine", 0.7))
        broken = replace(inner, ask=lambda _: ModelAnswer("yes", float("nan")))
        self.assertEqual(classify(event, broken).confidence, 0)
        self.assertIs(classify(event, broken).leaf, UNSURE)
