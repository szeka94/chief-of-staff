"""Replay uses structured history and reports the changed outcomes."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from bus.replay import classic_entries, replay
from bus.tree import Drop, Keep, Pick, Route, Rule


class ReplayTests(unittest.TestCase):
    def test_diff_has_move_drop_unsure_same_and_skipped(self) -> None:
        root = Route(("manager",))
        candidate = Pick(
            "initiative",
            lambda r: r.kind,
            {"shop": Rule("routine", lambda _: True, Drop("routine")), "blog": Keep()},
            unsure=root,
        )
        candidate = Rule("known", lambda r: r.kind == "acme", Pick("topic", lambda _: "unknown", {}), candidate)
        entries = [
            {"type": "event", "ts": 1, "source": "orders", "id": kind, "kind": kind, "facts": {}}
            for kind in ("shop", "blog", "acme", "same")
        ]
        diff = replay([{"type": "dead"}, {"type": "event", "tag": "shop"}, *entries], root, candidate)
        self.assertEqual((diff.same, diff.skipped), (1, 1))
        self.assertEqual([e.event_id for e in diff.moved], ["blog"])
        self.assertEqual([e.new_path for e in diff.newly_dropped], ["shop/routine"])
        self.assertEqual([e.event_id for e in diff.newly_unsure], ["acme"])
        self.assertEqual(replay([dict(entries[0], level="urgent")], root, candidate).newly_dropped, [])

    def test_classic_journal_ignores_partial_line_and_does_not_guess_facts(self) -> None:
        with TemporaryDirectory() as temp:
            journal = Path(temp) / "log.jsonl"
            self.assertEqual(list(classic_entries(journal)), [])
            journal.write_text('{"tag":"shop"}\n[]\n{', encoding="utf-8")
            self.assertEqual(list(classic_entries(journal)), [{"type": "event", "tag": "shop"}])
