"""Event ids, scalar facts and record conversion."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from bus.event import Event, check_facts, event_id, from_record, next_unkeyed, seen_before, to_record


class EventTest(unittest.TestCase):
    def test_ids(self) -> None:
        self.assertEqual(event_id("shop", "ord_99", 1.25, 3), "shop:ord_99")
        self.assertEqual(event_id("shop", "ord_99", 2, 4), "shop:ord_99")
        self.assertEqual(event_id("shop", "", 2, 4), "shop:")
        self.assertEqual(event_id("shop", None, 1.25, 3), "shop:1250-3")
        self.assertNotEqual(event_id("shop", None, 1, next_unkeyed()), event_id("shop", None, 1, next_unkeyed()))
        with self.assertRaises(ValueError):
            event_id("shop", 1, 0, 0)

    def test_facts_are_small_flat_json_scalars(self) -> None:
        facts = {"initiative": "shop", "amount": 84, "rate": 1.25, "paid": False, "account": None}
        checked = check_facts(facts)
        self.assertEqual(checked, facts)
        self.assertIsNot(checked, facts)
        self.assertEqual(check_facts(None), {})
        for bad in (
            [1],
            {"shop": []},
            {"shop": {}},
            {1: "shop"},
            {"bad": float("nan")},
            {str(i): i for i in range(33)},
            {"text": "a" * 4096},
        ):
            with self.subTest(bad=type(bad)), self.assertRaises(ValueError):
                check_facts(bad)

    def test_event_round_trip(self) -> None:
        event = Event(
            id="shop:1", source="shop", kind="payout", text="Payout", ts=1, within=10, facts={"initiative": "shop"}
        )
        record = to_record(event)
        self.assertIsNot(record["facts"], event.facts)
        self.assertEqual(from_record(record), event)

    def test_legacy_tag_does_not_override_explicit_fact(self) -> None:
        record = {"ts": 1, "kind": "payout", "tag": "shop"}
        self.assertEqual(from_record(record).facts, {"initiative": "shop"})
        record["facts"] = {"initiative": "blog"}
        self.assertEqual(from_record(record).facts, {"initiative": "blog"})
        for bad in ({"facts": []}, {"tag": []}, {"ts": True}):
            with self.assertRaises((ValueError, TypeError)):
                from_record({**record, **bad})

    def test_keyed_window_has_a_bound_per_source(self) -> None:
        seen = {}
        for i in range(501):
            self.assertFalse(seen_before(seen, "shop", f"shop:{i}"))
        self.assertTrue(seen_before(seen, "shop", "shop:500"))
        self.assertEqual(len(seen["shop"]), 500)
        self.assertFalse(seen_before(seen, "shop", "shop:0"))
        self.assertFalse(seen_before(seen, "blog", "blog:500"))
