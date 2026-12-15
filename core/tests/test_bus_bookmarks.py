"""Registration, independent cursors, held items and fake heartbeats."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from bus import bookmarks


class BookmarksTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.marks = Path(tmp.name) / "bookmarks"
        self.beats = Path(tmp.name) / "listeners"

    def test_initial_tail_and_independent_cursors(self):
        self.assertEqual(bookmarks.get(self.marks, "im.shop", 4), bookmarks.Bookmark(4, 4))
        self.assertFalse(self.marks.exists())
        self.assertEqual(bookmarks.ensure(self.marks, "im.shop", 8), bookmarks.Bookmark(8, 8))
        with bookmarks.lock(self.marks, "im.shop"):
            bookmarks.advance(self.marks, "im.shop", "messages", seq=11)
            bookmarks.advance(self.marks, "im.shop", "messages", seq=9)
        self.assertEqual(bookmarks.ensure(self.marks, "im.shop", 20), bookmarks.Bookmark(8, 11))
        self.assertEqual(bookmarks.get(self.marks, "manager"), bookmarks.Bookmark())

    def test_held_lists_are_separate_and_clear_under_lock(self):
        bookmarks.ensure(self.marks, "manager", 2)
        with bookmarks.lock(self.marks, "manager"):
            bookmarks.advance(self.marks, "manager", "signals", seq=6, add_held=(5, 3))
            bookmarks.advance(self.marks, "manager", "signals", seq=7, add_held=(5,))
            bookmarks.advance(self.marks, "manager", "messages", seq=8, add_held=(4,))
        self.assertEqual(bookmarks.get(self.marks, "manager"), bookmarks.Bookmark(7, 8, (3, 5), (4,)))
        with bookmarks.lock(self.marks, "manager"):
            bookmarks.advance(self.marks, "manager", "signals", seq=10, clear_held=True)
        self.assertEqual(bookmarks.get(self.marks, "manager"), bookmarks.Bookmark(10, 8, (), (4,)))
        self.assertEqual(
            json.loads((self.marks / "manager.json").read_text(encoding="utf-8")),
            {"signals": 10, "messages": 8, "held_signals": [], "held_messages": [4]},
        )
        self.assertEqual(bookmarks.ensure(self.marks, "owner", 8), bookmarks.Bookmark(8, 8))
        with self.assertRaises(ValueError):
            bookmarks.ensure(self.marks, "../shop", 8)

    def test_heartbeats_need_both_freshness_and_liveness(self):
        for name, pid, ts in (("manager", 1, 70), ("im.shop", 2, 99), ("im.blog", 3, 69)):
            bookmarks.write_heartbeat(self.beats, name, bookmarks.Heartbeat(pid, ts, "t1", "tools"))
        (self.beats / "im.acme.json").write_text("{", encoding="utf-8")
        self.assertEqual(
            json.loads((self.beats / "manager.json").read_text(encoding="utf-8")),
            {"pid": 1, "ts": 70, "terminal": "t1", "hub": "tools"},
        )
        alive = {1, 3}.__contains__
        self.assertEqual(bookmarks.live_listeners(self.beats, 100, alive), {"manager"})
        self.assertEqual(bookmarks.live_listeners(self.beats, 100, alive, max_age=31), {"manager", "im.blog"})
        bookmarks.remove_heartbeat(self.beats, "manager")
        self.assertEqual(bookmarks.live_listeners(self.beats, 100, alive), set())
