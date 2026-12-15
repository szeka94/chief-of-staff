"""Exercise claim transitions in memory and against records read from the log."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from bus.bookmarks import ensure
from bus.claims import ResolveAction, expire, resolve, state
from bus.entries import DeliverySpec, make_delivery, make_event
from bus.event import Event
from bus.levels import BusSettings
from bus.log import Log
from bus.router import route
from bus.tree import Route, classify
from bus.waiting import waiting


class ClaimsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.ident = "orders:1"
        self.settings = BusSettings(pass_urgent=5, pass_important=10, day_ends="15:00")
        self.tz = ZoneInfo("Europe/London")
        self.chain = ("im.shop", "manager")
        self.owner = make_delivery(DeliverySpec(self.ident, "im.shop", "owner", "important", 110, self.chain), 100)

    def test_handled_closes_claim_and_keeps_one_line_note(self) -> None:
        claims = state([self.owner])
        records = resolve(
            claims,
            self.ident,
            ResolveAction("im.shop", "handled", "  Filed\n  statement ", 105),
            settings=self.settings,
        )
        self.assertEqual([(r["outcome"], r["note"]) for r in records], [("handled", "Filed statement")])
        self.assertIn(self.ident, claims)
        self.assertEqual(state([self.owner, *records]), {})
        with self.assertRaisesRegex(ValueError, "not open"):
            resolve(
                state(records), self.ident, ResolveAction("im.shop", "handled", "Filed", 106), settings=self.settings
            )

    def test_delegation_keeps_owner_and_resets_deadline(self) -> None:
        claims = state([self.owner])
        records = resolve(claims, self.ident, ResolveAction("im.shop", "delegated", " ", 109), settings=self.settings)
        self.assertEqual(records[0]["note"], "delegated")
        claims = state([self.owner, *records])
        claim = claims[self.ident]
        self.assertEqual((claim.owner, claim.chain, claim.since), ("im.shop", self.chain, 109))
        self.assertEqual(expire(claims, now=118, up={"im.shop"}, tz=self.tz, settings=self.settings), [])
        passed, delivery = expire(claims, now=119, up={"im.shop"}, tz=self.tz, settings=self.settings)
        self.assertEqual((passed["outcome"], delivery["to"], delivery["due"]), ("passed", "manager", 119))

    def test_rejects_missing_claim_wrong_owner_and_bad_outcome_or_note(self) -> None:
        claims = state([self.owner])
        for action in (
            ResolveAction("im.blog", "handled", "Filed", 105),
            ResolveAction("im.shop", "other", "Filed", 105),
            ResolveAction("im.shop", "handled", " ", 105),
            ResolveAction("im.shop", "passed", "\n", 105),
        ):
            with self.subTest(action=action), self.assertRaises(ValueError):
                resolve(claims, self.ident, action, settings=self.settings)
        for by, role in (("im.blog", "fyi"), ("manager", "briefing"), ("owner", "attention")):
            entry = make_delivery(DeliverySpec(self.ident, by, role, "info", 100), 100)
            self.assertEqual(state([entry]), {})
            with self.assertRaisesRegex(ValueError, "not open"):
                resolve(state([entry]), self.ident, ResolveAction(by, "handled", "Filed", 105), settings=self.settings)

    def test_deadlines_for_levels_use_pass_settings_and_local_day_end(self) -> None:
        since = datetime(2030, 7, 1, 12, tzinfo=self.tz).timestamp()
        day_end = datetime(2030, 7, 1, 15, tzinfo=self.tz).timestamp()
        for level, deadline in (("urgent", since + 5), ("important", since + 10), ("info", day_end)):
            with self.subTest(level=level):
                claims = state([{**self.owner, "ts": since, "level": level, "due": since + 1}])
                self.assertEqual(
                    expire(claims, now=deadline - 1, up={"im.shop"}, tz=self.tz, settings=self.settings), []
                )
                _, delivery = expire(claims, now=deadline, up={"im.shop"}, tz=self.tz, settings=self.settings)
                self.assertEqual((delivery["to"], delivery["due"]), ("manager", deadline))

    def test_down_owner_passes_urgent_but_not_other_levels_immediately(self) -> None:
        urgent = {**self.owner, "level": "urgent"}
        info = {**self.owner, "level": "info", "event_id": "orders:2"}
        important = {**self.owner, "event_id": "orders:3"}
        passed, delivery = expire(
            state([urgent, info, important]), now=100, up=set(), tz=self.tz, settings=self.settings
        )
        self.assertEqual((passed["event_id"], delivery["event_id"]), (self.ident, self.ident))
        self.assertIn("owner is down", str(passed["note"]))
        self.assertEqual((delivery["to"], delivery["due"]), ("manager", 100))

    def test_route_log_queue_and_replay_through_attention_handoff(self) -> None:
        event = Event(self.ident, "orders", "statement", "Shop statement", 100)
        decision = classify(event, Route(self.chain, fyi=("manager",)))
        with TemporaryDirectory() as folder:
            log = Log(Path(folder) / "log", lambda: 100)
            marks = Path(folder) / "bookmarks"
            ensure(marks, "im.shop", log.tail_seq())
            log.append(make_event(event))
            for entry in route(event, decision, set(self.chain), settings=self.settings):
                log.append(entry)
            queue = waiting(log, marks, "im.shop", now=700, settings=self.settings)
            self.assertEqual([r["event_id"] for r in queue.pushable_signals], [self.ident])
            for entry in resolve(
                state(log.read()),
                self.ident,
                ResolveAction("im.shop", "passed", "Needs review", 701),
                settings=self.settings,
            ):
                log.append(entry)
            first_pass = log.read()[-1]
            self.assertEqual((first_pass["to"], first_pass["chain"], first_pass["due"]), ("manager", ["manager"], 701))
            claims = state(log.read())
            with self.assertRaisesRegex(ValueError, "does not own"):
                resolve(claims, self.ident, ResolveAction("im.shop", "handled", "Filed", 702), settings=self.settings)
            result, attention = resolve(
                claims, self.ident, ResolveAction("manager", "passed", "Ann to decide", 703), settings=self.settings
            )
            self.assertEqual(result["next_owner"], "owner")
            self.assertEqual(
                (attention["to"], attention["role"], attention["attention_kind"]), ("owner", "attention", "decision")
            )
            self.assertEqual(attention["notes"], ["im.shop: Needs review", "manager: Ann to decide"])
            log.append(result)
            log.append(attention)
            self.assertEqual(state(log.read()), {})
