"""The feedback_new source: each new feedback record wakes the manager, and its initiative's
initiative manager, once, with the owner's words. Run: python3 -m pytest -q core/tests/test_feedback_signal.py"""

from __future__ import annotations

import os
import time
from pathlib import Path

import feedback
from test_initiative_manager import Base
from watch import IMPORTANT, TEXT_LIMIT, Watch

WINDOW = 3600


def agent(terminal: str, role: str = "specialist", initiative: str = "shop") -> dict:
    return {
        "role": role,
        "initiative": initiative,
        "terminal": terminal,
        "harness": "claude-code",
        "session": "",
        "cwd": "",
        "verified": False,
    }


class FeedbackSignalTest(Base):
    def setUp(self) -> None:
        super().setUp()
        self.now = time.time()

    def file(self, words: str, reporter: dict, *, relayed_by: dict | None = None, at: float | None = None) -> dict:
        """Capture through the real writer, stamped `at` (default: now), its file as old as its stamp."""
        when = self.now if at is None else at
        row = feedback.History(self.manager, lambda: when).capture(
            reporter, words, related=[], references=[], relayed_by=relayed_by
        )
        path = self.manager / ".signals" / "feedback" / "reports" / f"{row['id']}.json"
        os.utime(path, (when, when))
        return row

    def poll(self, home: Path, memory: dict, at: float | None = None) -> list:
        src = self.source("feedback_new", home)
        src.clock = lambda: self.now if at is None else at
        return src.poll(memory)

    def test_the_manager_gets_each_new_record_once_with_its_words(self) -> None:
        memory: dict = {}
        self.assertEqual(self.poll(self.manager, memory), [])
        row = self.file("Ann says:\nthe video tab should\nhave asked first.", agent("t7"))
        lines = self.poll(self.manager, memory)
        self.assertEqual([(s.kind, s.tag, s.level) for s in lines], [("feedback_new", "shop", IMPORTANT)])
        self.assertEqual(
            lines[0].text, f"{row['id']} from t7 (specialist, shop): Ann says: the video tab should have asked first."
        )
        self.assertIn(f"reports/{row['id']}.json", lines[0].action)
        self.assertEqual(self.poll(self.manager, memory), [])

    def test_the_action_leaves_the_fix_to_an_initiative_manager_when_there_is_one(self) -> None:
        memory: dict = {}
        self.file("A shop note.", agent("t7"))
        self.file("A plain note.", agent("t8", "agent", "plain"))
        self.file("A global note.", agent("t9", "other", ""))
        lines = {s.tag: s for s in self.poll(self.manager, memory)}
        self.assertIn("the shop initiative manager acts on it", lines["shop"].action)
        self.assertIn("act on it or route it within the hour", lines["plain"].action)
        self.assertIn(" from t9 (agent outside the initiatives): A global note.", lines[""].text)

    def test_the_initiative_manager_gets_only_its_own_agents_records(self) -> None:
        im_memory: dict = {}
        ours = self.file("Ours.", agent("t7"), at=self.now - 4)
        self.file("Theirs.", agent("t8", "agent", "blog"), at=self.now - 3)
        self.file("The im's own.", agent("t2", "initiative-manager"), at=self.now - 2)
        relayed_by_manager = self.file(
            "Relayed down.", agent("t7"), relayed_by=agent("t1", "manager", ""), at=self.now - 1
        )
        lines = self.poll(self.shop, im_memory)
        self.assertEqual([s.text.split(" ")[0] for s in lines], [ours["id"], relayed_by_manager["id"]])
        self.assertIn("relayed by t1", lines[1].text)
        self.assertIn("send it to the manager", lines[0].action)

    def test_no_one_is_told_of_what_it_filed_itself(self) -> None:
        self.file("The manager's own.", agent("t1", "manager", ""))
        down = self.file("Relayed by the manager.", agent("t7"), relayed_by=agent("t1", "manager", ""))
        up = self.file("Relayed by the im.", agent("t7"), relayed_by=agent("t2", "initiative-manager"))
        lines = self.poll(self.manager, {})
        self.assertEqual([s.text.split(" ")[0] for s in lines], [up["id"]])
        self.assertIn("(specialist, shop; relayed by t2)", lines[0].text)
        self.assertEqual([s.text.split(" ")[0] for s in self.poll(self.shop, {})], [down["id"]])

    def test_a_long_text_is_cut_to_the_line_and_keeps_its_id(self) -> None:
        row = self.file("word " * 200, agent("t7"))
        (line,) = self.poll(self.manager, {})
        self.assertTrue(line.text.startswith(f"{row['id']} from t7"))
        self.assertEqual(len(line.text), TEXT_LIMIT)
        self.assertTrue(line.text.endswith("…"))

    def test_a_first_poll_passes_on_only_the_last_hour(self) -> None:
        self.file("Long ago.", agent("t7"), at=self.now - 3 * WINDOW)
        recent = self.file("Just now.", agent("t7"), at=self.now - 60)
        self.assertEqual([s.text.split(" ")[0] for s in self.poll(self.manager, {})], [recent["id"]])

    def test_nothing_filed_while_the_watch_was_down_is_lost(self) -> None:
        memory: dict = {}
        self.poll(self.manager, memory, at=self.now - 8 * WINDOW)  # the last poll, eight hours ago
        overnight = self.file("Filed at night.", agent("t7"), at=self.now - 5 * WINDOW)
        self.assertEqual([s.text.split(" ")[0] for s in self.poll(self.manager, memory)], [overnight["id"]])
        self.assertLess(len(memory["seen"]), 2)  # memory keeps only the last hour's ids

    def test_a_record_written_after_a_poll_but_stamped_before_it_still_arrives(self) -> None:
        memory: dict = {}
        self.poll(self.manager, memory)
        late = self.file("Stamped early, written late.", agent("t7"), at=self.now - 30)
        self.assertEqual(len(self.poll(self.manager, memory, at=self.now + 5)), 1)
        self.assertIn(late["id"], memory["seen"])

    def test_a_restarted_watch_sends_each_record_exactly_once(self) -> None:
        state = self.manager / ".signals"

        def watch() -> Watch:
            src = self.source("feedback_new", self.manager)
            return Watch([src], state, log=lambda _line: None)

        watch().poll(force=True)
        row = self.file("Before the restart.", agent("t7"))
        first = watch().poll(force=True)
        self.assertEqual([r["kind"] for r in first], ["feedback_new"])
        self.assertEqual(watch().poll(force=True), [])  # a new process, same state.json
        pending = Watch([], state, log=lambda _line: None).data["pending"]
        self.assertEqual([r["text"].split(" ")[0] for r in pending], [row["id"]])

    def test_an_initiative_watch_drops_nothing_of_its_own(self) -> None:
        self.file("Ours.", agent("t7"))
        src = self.source("feedback_new", self.shop)
        records = Watch([src], self.shop / ".signals", log=lambda _line: None, scope="shop").poll(force=True)
        self.assertEqual([(r["kind"], r["tag"]) for r in records], [("feedback_new", "shop")])

    def test_no_history_yet_is_quiet(self) -> None:
        self.assertEqual(self.poll(self.manager, {}), [])
        self.assertEqual(self.poll(self.shop, {}), [])

    def test_a_broken_record_is_skipped_not_fatal(self) -> None:
        good = self.file("Fine.", agent("t7"))
        broken = self.manager / ".signals" / "feedback" / "reports" / ("fb-" + "0" * 32 + ".json")
        broken.write_text("{not json", encoding="utf-8")
        self.assertEqual([s.text.split(" ")[0] for s in self.poll(self.manager, {})], [good["id"]])

    def test_the_first_record_ever_arrives_however_late_the_watch_looks(self) -> None:
        memory: dict = {}
        self.poll(self.manager, memory, at=self.now - 9 * WINDOW)  # an empty history, long ago
        self.assertEqual(memory, {"floor": 0.0, "seen": {}})
        first = self.file("The very first.", agent("t7"), at=self.now - 5 * WINDOW)
        self.assertEqual([s.text.split(" ")[0] for s in self.poll(self.manager, memory)], [first["id"]])
