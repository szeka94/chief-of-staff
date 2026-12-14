"""The classic watch stores added event fields without changing delivered lines."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from watch import Signal, Source, Watch, drop


class Orders(Source):
    name = "orders"

    def poll(self, memory: dict) -> list[Signal]:
        return [
            Signal("payout", "Payout received", tag="shop", key="ord_99", facts={"amount": 84}),
            Signal("note", "Payout note"),
        ]


class WatchEventsTest(unittest.TestCase):
    def test_keyed_dedupe_survives_restart_and_flush(self) -> None:
        with TemporaryDirectory() as tmp:
            state = Path(tmp)
            logs: list[str] = []
            watch = Watch([Orders()], state, clock=lambda: 10, log=logs.append)
            first = watch.poll(force=True)
            self.assertEqual(first[0]["id"], "orders:ord_99")
            self.assertEqual(first[0]["facts"], {"amount": 84})
            self.assertEqual(watch.flush(), ["IMPORTANT [shop] payout: Payout received", "IMPORTANT note: Payout note"])
            watch = Watch([Orders()], state, clock=lambda: 10, log=logs.append)
            repeat = watch.poll(force=True)
            self.assertEqual(len(repeat), 1)
            self.assertNotEqual(repeat[0]["id"], first[1]["id"])
            self.assertEqual(repeat[0]["facts"], {})
            saved = json.loads((state / "state.json").read_text())
            self.assertEqual(saved["seen_ids"], {"orders": ["orders:ord_99"]})
            self.assertEqual(saved["pending"], repeat)
            journal = (state / "log.jsonl").read_text().splitlines()
            self.assertEqual([json.loads(line) for line in journal], first + repeat)
            self.assertIn("duplicate id 'orders:ord_99'", logs[0])

    def test_new_and_old_inbox_drops(self) -> None:
        with TemporaryDirectory() as tmp:
            state = Path(tmp)
            logs: list[str] = []
            watch = Watch([], state, clock=lambda: 10, log=logs.append)
            keyed = Signal("payout", "Payout received", key="ord_99", facts={"amount": 84})
            self.assertTrue(drop(state, keyed).exists())
            self.assertEqual(watch.poll()[0]["facts"], {"amount": 84})
            repeat = drop(state, keyed)
            old = repeat.with_name("old.json")
            old.write_text('{"kind": "note", "text": "Payout note"}', encoding="utf-8")
            taken = watch.poll()
            self.assertEqual(len(taken), 1)
            self.assertEqual(taken[0]["kind"], "note")
            self.assertEqual(taken[0]["facts"], {})
            self.assertFalse(old.exists())
            self.assertFalse(repeat.exists())
            self.assertIn("duplicate id 'inbox:ord_99'", logs[0])

    def test_signal_rejects_invalid_metadata(self) -> None:
        with self.assertRaises(ValueError):
            Signal("note", "Payout note", facts={"nested": {}})
        with self.assertRaises(TypeError):
            Signal("note", "Payout note", unknown=True)
