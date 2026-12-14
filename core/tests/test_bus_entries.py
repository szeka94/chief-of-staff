"""Test the append-ready bus record formats and their validation."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from bus.entries import (
    ENTRY_TYPES,
    DeliverySpec,
    EventTrace,
    MessageSpec,
    ResolveSpec,
    make_dead,
    make_delivery,
    make_drop,
    make_event,
    make_message,
    make_resolve,
    make_source,
    validate_entry,
)
from bus.event import Event


class EntriesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.event = Event("orders:1", "orders", "statement", "Shop statement", 10, facts={"initiative": "shop"})
        self.records = {
            "event": make_event(self.event, EventTrace(("shop",), "rule:shop", 0.9, ("initiative",))),
            "delivery": make_delivery(
                DeliverySpec(self.event.id, "im.shop", "owner", "important", 20, ("im.shop",)), 10
            ),
            "resolve": make_resolve(ResolveSpec(self.event.id, "im.shop", "passed", "Needs review", "owner"), 10),
            "message": make_message(
                MessageSpec(
                    "msg-1", "t2", "initiative-manager", "shop", "manager", "report", "Summary", "Done", ("im.blog",)
                ),
                10,
            ),
            "drop": make_drop(self.event.id, "shop", "Already filed", "rule:shop", ts=10),
            "dead": make_dead(self.event.id, "no_branch", "No matching branch", ts=10),
            "source": make_source("orders", "down", failures=3, detail="No statement", ts=10),
        }

    def test_all_builders_round_trip_with_log_metadata(self) -> None:
        self.assertEqual(set(self.records), set(ENTRY_TYPES))
        for seq, (kind, entry) in enumerate(self.records.items(), 1):
            with self.subTest(kind=kind):
                self.assertEqual((entry["type"], entry["ts"]), (kind, 10))
                self.assertNotIn("seq", entry)
                wire = {**entry, "seq": seq}
                self.assertEqual(json.loads(json.dumps(wire)), wire)
                validate_entry(wire)

    def test_wire_fields(self) -> None:
        event = self.records["event"]
        self.assertEqual(event["labels"], ["shop"])
        self.assertEqual(event["steps"], ["initiative"])
        self.assertEqual(event["classified_by"], "rule:shop")
        self.assertEqual(event["confidence"], 0.9)
        self.assertIsNot(event["facts"], self.event.facts)
        self.assertEqual(make_event(self.event)["classified_by"], "source")
        self.assertEqual(self.records["delivery"]["chain"], ["im.shop"])
        self.assertNotIn("attention_kind", self.records["delivery"])
        self.assertEqual(self.records["resolve"]["next_owner"], "owner")
        self.assertNotIn("next_owner", make_resolve(ResolveSpec(self.event.id, "im.shop", "delegated"), 10))
        self.assertEqual(self.records["message"]["from"], "t2")
        self.assertEqual(self.records["message"]["cc"], ["im.blog"])
        self.assertEqual(self.records["drop"]["path"], "shop")
        self.assertEqual(self.records["dead"]["reason"], "no_branch")
        self.assertEqual(self.records["source"]["event"], "down")

    def test_rejects_bad_envelope_and_payload_for_each_kind(self) -> None:
        cases = (
            ("event", {"type": "other"}),
            ("event", {"seq": True}),
            ("event", {"seq": 0}),
            ("event", {"ts": float("inf")}),
            ("event", {"facts": {"initiative": ["shop"]}}),
            ("event", {"confidence": 2}),
            ("event", {"within": -1}),
            ("delivery", {"to": "im.blog"}),
            ("delivery", {"chain": ["im.shop", "im.shop"]}),
            ("delivery", {"role": "fyi"}),
            ("delivery", {"role": "attention", "to": "owner", "chain": [], "attention_kind": "other"}),
            ("delivery", {"role": "briefing", "chain": []}),
            ("resolve", {"note": "   "}),
            ("resolve", {"next_owner": "im.shop"}),
            ("resolve", {"outcome": "handled"}),
            ("message", {"cc": ["../shop"]}),
            ("drop", {"event_id": ""}),
            ("dead", {"detail": None}),
            ("source", {"event": "other"}),
            ("source", {"failures": -1}),
        )
        for kind, fields in cases:
            with self.subTest(kind=kind, fields=fields), self.assertRaises((ValueError, TypeError)):
                validate_entry({**self.records[kind], **fields})
