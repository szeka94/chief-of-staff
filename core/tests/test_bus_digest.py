"""Check daily statistics and the manager's digest event independently."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from bus.digest import daily, daily_event, leaf_pass_rates, node_stats, saved_daily, source_health


class DigestTests(unittest.TestCase):
    def test_day_filters_drops_and_dead_letters_in_the_owner_timezone(self) -> None:
        tz = ZoneInfo("Europe/London")
        ts = datetime(2030, 4, 1, 0, 30, tzinfo=tz).timestamp()
        rows = [
            {
                "type": "event",
                "id": "a",
                "labels": ["shop"],
                "steps": ["initiative", "books"],
                "unsure_at": "books",
                "classified_by": "model:books",
                "confidence": 0.6,
            },
            {"type": "event", "id": "b", "labels": ["shop"], "steps": ["initiative", "books"]},
            {"type": "delivery", "event_id": "a", "role": "owner"},
            {"type": "delivery", "event_id": "a", "role": "owner"},
            {"type": "delivery", "event_id": "b", "role": "owner"},
            {"type": "resolve", "event_id": "a", "outcome": "passed"},
            {"type": "drop", "path": "shop/yes"},
            {"type": "dead", "reason": "no_branch"},
            {"type": "source", "source": "shop.orders", "event": "unapproved"},
        ]
        entries = [{**row, "ts": ts} for row in rows] + [{"ts": ts - 3600, "type": "drop", "path": "blog"}]
        states = {"shop.orders": {}, "blog.orders": {"next_run": ts}, "acme.orders": {"down": True}, "orders": {}}
        self.assertEqual(
            node_stats(entries)["books"],
            {"visits": 2, "unsure": 1, "unsure_rate": 0.5, "drops": 0, "mean_confidence": 0.6},
        )
        self.assertEqual(leaf_pass_rates(entries)["shop"], {"owned": 2, "passed": 1, "pass_rate": 0.5})
        self.assertEqual(source_health(states, entries, now=ts)["orders"]["status"], "ok")
        text = daily(entries, states, day="2030-04-01", tz=tz)
        for line in (
            "Events: 2; unsure: 1 (50%)",
            "Drops: 1",
            "shop/yes: 1",
            "Dead letters: 1",
            "no_branch: 1",
            "books: 50% unsure",
            "shop: 50% passed",
            "Source shop.orders: unapproved",
            "Source blog.orders: silent",
            "Source acme.orders: down",
        ):
            self.assertIn(line, text)

    def test_daily_event_deduplicates_and_repairs_a_missing_delivery(self) -> None:
        args = {"day": "2030-04-01", "now": 1.0, "tz": ZoneInfo("UTC")}
        event, delivery = daily_event([], {}, **args)
        self.assertEqual(event["kind"], "bus_daily_digest")
        self.assertEqual((delivery["to"], delivery["role"], delivery["event_id"]), ("manager", "fyi", event["id"]))
        self.assertEqual(saved_daily([event], "2030-04-01"), event["text"])
        self.assertEqual(daily_event([event], {}, **args), [delivery])
        self.assertEqual(daily_event([event, delivery], {}, **args), [])
