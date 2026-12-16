"""Tests for core/sources/recommend.py. Run: python3 -m unittest discover -s core/tests"""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core" / "lib"))

import asks  # noqa: E402
from watch import load_sources  # noqa: E402

DAY = "2030-03-10"


class RecommendTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        patcher = mock.patch.object(asks, "today", lambda: DAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        sources = load_sources(ROOT / "core" / "sources")
        self.source = next(s for s in sources if s.name == "recommend")
        self.source.home = self.home
        self.source.releases = Path(self.tmp.name) / "recommendations"
        self.source.releases.mkdir()
        self.source.root = Path(self.tmp.name)   # no core/migrations: only what a test writes is asked
        self.ask_owner = next(s for s in sources if s.name == "ask_owner")
        self.ask_owner.home = self.home

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def notes(self, name: str) -> Path:
        return self.home / "initiatives" / name

    def initiative(self, name: str, own_folder: bool = True, charter: str = "# Shop\n") -> Path:
        notes = self.notes(name)
        notes.mkdir(parents=True)
        folder = Path(self.tmp.name) / "src" / name
        folder.mkdir(parents=True)
        (notes / "initiative.toml").write_text(f'folder = "{folder}"\n' if own_folder else "")
        (notes / "charter.md").write_text(charter)
        (notes / "state.md").write_text("# State\n")
        return notes

    def give_manager(self, name: str, days: int = 0) -> Path:
        notes = self.notes(name)
        notes.mkdir(parents=True, exist_ok=True)
        (notes / "manager.toml").write_text(
            f'[instance]\nkind = "initiative"\ninitiative = "{name}"\nparent = "{self.home}"\n')
        archive = notes / "archive" / "journal"
        archive.mkdir(parents=True)
        for n in range(days):
            (archive / f"2030-03-0{n + 1}.md").write_text("## day\n09:00 [x] worked\n")
        (notes / "journal.md").write_text("# Journal\n")   # the header alone is not a day worked
        return notes

    def open_ids(self) -> list:
        return [a["id"] for a in asks.open_asks(self.home)]

    def test_recommends_a_manager_for_an_active_initiative(self) -> None:
        self.initiative("shop")
        self.assertEqual(self.source.poll({}), [])          # it sends no line of its own
        ask = asks.find(self.home, "initiative-manager-shop")
        self.assertEqual(ask["origin"], "recommend")
        self.assertIn("new-initiative-manager.py shop", ask["recommended"])
        self.assertFalse(asks.done_passes(self.home, ask))
        (self.notes("shop") / "manager.toml").write_text("")
        self.assertTrue(asks.done_passes(self.home, ask))   # closes once the manager exists

    def test_a_recorded_no_closes_it_and_stops_it(self) -> None:
        self.initiative("shop")
        self.source.poll({})
        ask = asks.find(self.home, "initiative-manager-shop")
        charter = self.notes("shop") / "charter.md"
        charter.write_text("## Who decides\n- **Initiative manager:** none (Ann, 2030-03-10)\n")
        self.assertTrue(asks.done_passes(self.home, ask))
        asks.close(self.home, ask, "done", on=DAY)
        self.source.poll({})
        self.assertEqual(self.open_ids(), [])

    def test_leaves_alone_what_does_not_need_one(self) -> None:
        self.initiative("blog", own_folder=False)                       # no folder of its own
        self.initiative("acme", charter="- **Initiative manager:** none (Ann, 2030-01-01)\n")
        old = self.initiative("shop")
        then = time.time() - 30 * 86400
        os.utime(old / "state.md", (then, then))                         # dormant
        self.initiative("tools")
        self.give_manager("tools")                                       # has one already
        self.source.poll({})
        self.assertEqual(self.open_ids(), [])

    def test_one_at_a_time_and_never_twice(self) -> None:
        self.initiative("acme")
        self.initiative("shop")
        self.source.poll({})
        self.assertEqual(self.open_ids(), ["initiative-manager-acme"])
        self.source.poll({})
        self.assertEqual(self.open_ids(), ["initiative-manager-acme"])   # still one
        asks.close(self.home, asks.find(self.home, "initiative-manager-acme"), "dropped", on=DAY)
        self.source.poll({})
        self.assertEqual(self.open_ids(), ["initiative-manager-shop"])   # dropped: not again
        asks.close(self.home, asks.find(self.home, "initiative-manager-shop"), "dropped", on=DAY)
        self.source.poll({})
        self.assertEqual(self.open_ids(), [])

    def test_other_asks_do_not_hold_it_back(self) -> None:
        asks.save(self.home, asks.new("Which board?", "none", "charter", ask_id="board", on=DAY))
        self.initiative("shop")
        self.source.poll({})
        self.assertEqual(self.open_ids(), ["board", "initiative-manager-shop"])

    def test_start_rules_after_three_days_without_them(self) -> None:
        self.give_manager("shop", days=2)
        self.source.poll({})
        self.assertEqual(self.open_ids(), [])                            # too early
        (self.notes("shop") / "journal.md").write_text("# Journal\n## 2030-03-10\n10:00 [shop] hi\n")
        self.source.poll({})
        self.assertEqual(self.open_ids(), ["initiative-start-shop"])
        ask = asks.find(self.home, "initiative-start-shop")
        self.assertIn("3 days", ask["question"])
        overrides = self.notes("shop") / "overrides"
        overrides.mkdir()
        (overrides / "initiative-manager.md").write_text("# Shop's additions\n")
        self.assertTrue(asks.done_passes(self.home, ask))

    def test_none_with_rules_already(self) -> None:
        notes = self.give_manager("shop", days=5)
        (notes / "overrides").mkdir()
        (notes / "overrides" / "initiative-manager.md").write_text("")
        self.source.poll({})
        self.assertEqual(self.open_ids(), [])

    def test_quiet_in_an_initiative_managers_home(self) -> None:
        notes = self.give_manager("shop", days=5)
        self.source.home = notes
        self.assertEqual(self.source.poll({}), [])
        self.assertFalse((notes / "asks").exists())

    def test_dry_run_writes_nothing(self) -> None:
        self.initiative("shop")
        self.source.dry_run = True
        self.source.poll({})
        self.assertFalse((self.home / "asks").exists())

    def test_reaches_the_briefing_through_ask_owner(self) -> None:
        self.initiative("shop")
        self.source.poll({})
        lines = self.ask_owner.poll({})
        self.assertEqual([s.kind for s in lines], ["ask_owner"])
        self.assertTrue(lines[0].text.startswith("initiative-manager-shop: Should shop get"))

    def release(self, name: str, ask_id: str, done_when: str = "test -f sources/x.py") -> None:
        (self.source.releases / name).write_text(
            f'id = "{ask_id}"\nquestion = "Turn on {ask_id}?"\nwhy = "It helps."\n'
            f'recommended = "Yes: do it."\nrecord_to = "sources/x.py"\ndone_when = "{done_when}"\n')

    def test_release_recommendations_one_by_one_in_file_order(self) -> None:
        self.release("2030-03-02-later.toml", "later", done_when="false")
        self.release("2030-03-01-first.toml", "first", done_when="false")
        self.source.poll({})
        self.assertEqual(self.open_ids(), ["first"])
        self.assertEqual(asks.find(self.home, "first")["origin"], "recommend")
        asks.close(self.home, asks.find(self.home, "first"), "dropped", on=DAY)
        self.source.poll({})
        self.assertEqual(self.open_ids(), ["later"])

    def test_release_recommendations_wait_for_the_initiative_ones(self) -> None:
        self.release("2030-03-01-first.toml", "first", done_when="false")
        self.initiative("shop")
        self.source.poll({})
        self.assertEqual(self.open_ids(), ["initiative-manager-shop"])

    def test_a_release_recommendation_already_in_use_is_never_asked(self) -> None:
        (self.home / "sources").mkdir()
        (self.home / "sources" / "x.py").write_text("")
        self.release("2030-03-01-x.toml", "x")
        self.source.poll({})
        self.assertEqual(self.open_ids(), [])
        self.assertFalse(asks.exists(self.home, "x"))

    def test_a_release_recommendation_needs_done_when(self) -> None:
        self.release("2030-03-01-x.toml", "x", done_when="")
        with self.assertRaises(ValueError):
            self.source.poll({})

    def test_shipped_recommendations_are_valid(self) -> None:
        folder = self.source.releases = ROOT / "core" / "recommendations"
        ids = [ask["id"] for ask in self.source.candidates(self.home)]   # each parses and validates
        self.assertEqual(len(ids), len(set(ids)))
        for path in folder.glob("*.toml"):
            self.assertRegex(path.name, r"^\d{4}-\d{2}-\d{2}-[a-z0-9-]+\.toml$")


if __name__ == "__main__":
    unittest.main()
