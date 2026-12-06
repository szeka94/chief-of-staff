"""Tests for core/sources/news.py and the notes in core/news/. Run: python3 -m unittest discover -s core/tests"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core" / "lib"))

from watch import INFO, Watch, load_sources  # noqa: E402


def note(id: str, for_: str = "both", title: str = "", restart: str = "", body: str = "Do the thing.") -> str:
    extra = f"restart: {restart}\n" if restart else ""
    return f"---\nid: {id}\nfor: {for_}\n{extra}title: {title or id.title() + ' is new'}\n---\n{body}\n"


def news_module() -> dict:
    """The loaded source's module namespace (load_sources doesn't register it in sys.modules)."""
    source = next(s for s in load_sources(ROOT / "core" / "sources") if s.name == "news")
    return type(source).poll.__globals__


class NewsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        self.source = next(s for s in load_sources(ROOT / "core" / "sources") if s.name == "news")
        self.source.home = self.home
        self.source.folder = Path(self.tmp.name) / "news"
        self.source.folder.mkdir()
        (self.source.folder / "README.md").write_text("# not a note\n")
        self.made = "2030-03-01"
        patcher = mock.patch.dict(type(self.source).poll.__globals__, {"made_on": lambda home: self.made})
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def add(self, name: str, text: str) -> Path:
        path = self.source.folder / name
        path.write_text(text, encoding="utf-8")
        return path

    def initiative_home(self) -> None:
        (self.home / "manager.toml").write_text(
            f'[instance]\nkind = "initiative"\ninitiative = "shop"\nparent = "{self.tmp.name}"\n')

    def test_a_note_newer_than_the_home_is_sent_once(self) -> None:
        path = self.add("2030-03-10-attention.md", note("attention"))
        memory: dict = {}
        signals = self.source.poll(memory)
        self.assertEqual(len(signals), 1)
        s = signals[0]
        self.assertEqual((s.kind, s.level, s.tag), ("news", INFO, ""))
        self.assertEqual(s.text, "Attention is new")
        self.assertEqual(s.action, f"read {path} and follow it")
        self.assertEqual(self.source.poll(memory), [])
        self.assertEqual(memory["had"], ["attention"])

    def test_a_fresh_home_gets_no_old_note_but_every_later_one(self) -> None:
        self.made = "2030-03-10"
        self.add("2030-03-01-old.md", note("old"))
        self.add("2030-03-10-same-day.md", note("same-day"))
        memory: dict = {}
        self.assertEqual(self.source.poll(memory), [])                      # the baseline
        self.assertEqual(memory["had"], ["old", "same-day"])
        self.add("2030-03-05-merged-late.md", note("merged-late"))          # dated before, pulled after
        self.add("2030-03-20-later.md", note("later"))
        self.assertEqual([s.text for s in self.source.poll(memory)], ["Merged-Late is new", "Later is new"])

    def test_several_releases_at_once_arrive_one_line_each_in_order(self) -> None:
        self.add("2030-03-12-b.md", note("b"))
        self.add("2030-03-11-a.md", note("a"))
        self.add("2030-03-12-c.md", note("c"))
        self.assertEqual([s.text for s in self.source.poll({})], ["A is new", "B is new", "C is new"])

    def test_for_decides_which_homes_get_it(self) -> None:
        self.add("2030-03-10-mgr.md", note("mgr", "manager"))
        self.add("2030-03-10-im.md", note("im", "initiative-manager"))
        self.add("2030-03-10-all.md", note("all", "both"))
        self.assertEqual([s.text for s in self.source.poll({})], ["All is new", "Mgr is new"])
        self.initiative_home()
        self.assertEqual([s.text for s in self.source.poll({})], ["All is new", "Im is new"])

    def test_scoped_watch_keeps_the_line(self) -> None:
        self.initiative_home()
        self.add("2030-03-10-a.md", note("a"))
        watch = Watch([self.source], self.home / ".signals", log=lambda line: None, scope="shop")
        watch.poll()
        self.assertEqual(watch.flush(), [f"INFO news: A is new → read {self.source.folder}/2030-03-10-a.md and follow it"])

    def test_restart_is_said_in_the_line(self) -> None:
        self.add("2030-03-10-tool.md", note("tool", restart="true"))
        self.assertIn("after a restart", self.source.poll({})[0].text)

    def test_memory_keeps_only_notes_still_there(self) -> None:
        memory = {"had": ["gone", "a"]}
        self.add("2030-03-10-a.md", note("a"))
        self.source.poll(memory)
        self.assertEqual(memory["had"], ["a"])

    def test_comments_after_values_and_a_hash_in_the_title(self) -> None:
        self.add("2030-03-10-a.md", "---\nid: a   # never changes\nfor: both  # who\ntitle: Fix #22 lands\n---\nBody.\n")
        self.assertEqual(self.source.poll({})[0].text, "Fix #22 lands")

    def test_a_broken_note_fails_loudly(self) -> None:
        bad = {
            "2030-03-10-a.md": note("b"),                                   # id doesn't match the name
            "2030-03-10-A.md": note("A"),                                   # not lowercase
            "2030-03-10-c.md": note("c", "owner"),                          # bad for
            "2030-03-10-d.md": note("d", restart="yes"),
            "2030-03-10-e.md": note("e", body=""),
            "2030-03-10-f.md": "no front matter\n",
            "attention.md": note("attention"),                              # no date
        }
        for name, text in bad.items():
            with self.subTest(name=name):
                path = self.add(name, text)
                with self.assertRaises(ValueError):
                    self.source.poll({})
                path.unlink()


class MadeOn(unittest.TestCase):
    def test_the_day_mission_md_was_first_committed_else_today(self) -> None:
        import datetime
        module = news_module()
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            self.assertEqual(module["made_on"](home), datetime.date.today().isoformat())   # not a repo
            env = {**os.environ, "GIT_AUTHOR_DATE": "2030-01-02T10:00:00", "GIT_COMMITTER_DATE": "2030-01-02T10:00:00",
                   "GIT_AUTHOR_NAME": "Ann", "GIT_AUTHOR_EMAIL": "ann@example.com",
                   "GIT_COMMITTER_NAME": "Ann", "GIT_COMMITTER_EMAIL": "ann@example.com"}
            run = lambda *a, **kw: subprocess.run(["git", "-C", tmp, *a], env={**env, **kw}, check=True,
                                                  capture_output=True)
            run("init", "-q")
            (home / "mission.md").write_text("v1\n")
            run("add", "mission.md")
            run("commit", "-qm", "install")
            (home / "mission.md").write_text("v2\n")
            run("commit", "-qam", "edit", GIT_AUTHOR_DATE="2030-02-03T10:00:00")
            self.assertEqual(module["made_on"](home), "2030-01-02")


class ShippedNotes(unittest.TestCase):
    def test_every_note_in_core_news_reads(self) -> None:
        module = news_module()
        notes = [p for p in sorted((ROOT / "core" / "news").glob("*.md")) if p.name != "README.md"]
        self.assertTrue(notes)
        ids = [module["read_note"](p)["id"] for p in notes]
        self.assertEqual(len(ids), len(set(ids)), "two notes share an id")


if __name__ == "__main__":
    unittest.main()
