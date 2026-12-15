"""Dedupe happens before classification and survives a restart."""

from __future__ import annotations

import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from bus.ingest import Ingest, Seen

RAW = {"kind": "payout", "text": "Shop payout ready", "key": "payout-1", "tag": "blog"}


class IngestTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / "seen"

    def test_forced_scope_and_duplicate_across_reloads(self):
        received = []

        def on_event(event):
            received.append(event)
            return replace(event, level="urgent")

        ingest = Ingest(Seen(self.folder), lambda: 1100, on_event=on_event)
        event, duplicate = ingest.take(RAW, "shop.orders", forced_facts={"initiative": "shop"})
        self.assertFalse(duplicate)
        self.assertEqual(event.id, "shop.orders:payout-1")
        self.assertEqual(event.facts, {"initiative": "shop"})
        self.assertEqual(event.level, "urgent")
        ingest = Ingest(Seen(self.folder), lambda: 1200, on_event=on_event)
        self.assertEqual(ingest.take(RAW, "shop.orders"), (None, True))
        self.assertEqual(len(received), 1)

    def test_unkeyed_events_are_all_kept(self):
        ingest = Ingest(Seen(self.folder), lambda: 1100)
        raw = dict(RAW, key=None, id="fake", ts=3)
        first, _ = ingest.take(raw, "shop.orders")
        second, _ = ingest.take(raw, "shop.orders")
        self.assertNotEqual(first.id, second.id)
        self.assertEqual(first.ts, 1100)
        self.assertEqual(first.facts["initiative"], "blog")
        self.assertFalse(self.folder.exists())

    def test_window_and_hook_failure(self):
        def fail(event):
            raise ValueError("classification failed")

        seen = Seen(self.folder, limit=1)
        with self.assertRaises(ValueError):
            Ingest(seen, lambda: 100, on_event=fail).take(RAW, "orders")
        ingest = Ingest(seen, lambda: 100)
        self.assertFalse(ingest.take(RAW, "orders")[1])
        self.assertFalse(ingest.take(dict(RAW, key="payout-2"), "orders")[1])
        self.assertFalse(ingest.take(RAW, "orders")[1])
        for raw, source in ((RAW, "../orders"), ({"kind": "Not valid"}, "orders")):
            with self.subTest(raw=raw, source=source), self.assertRaises(ValueError):
                ingest.take(raw, source)
        with self.assertRaises(ValueError):
            Seen(self.folder, limit=0)
