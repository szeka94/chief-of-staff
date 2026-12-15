"""Tests for core/lib/flat_toml.py, core/lib/asks.py, core/bin/ask.py and core/sources/ask_owner.py.
Run: python3 -m unittest discover -s core/tests"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core" / "lib"))

import asks  # noqa: E402
import flat_toml  # noqa: E402
from watch import INFO, Watch, load_sources  # noqa: E402

try:
    import tomllib  # 3.11+: the reference the small reader is checked against
except ImportError:  # pragma: no cover
    tomllib = None

DAY = "2030-03-10"


class FlatTomlTest(unittest.TestCase):
    TEXT = '''# a comment
id = "x-1"   # trailing comment
quote = "say \\"hi\\" \\\\ tab\\there\\nnext \\u00e9"
literal = 'C:\\path # not a comment'
count = 3
neg = -12
on = true
off = false
empty = ""
list = ["Bash(gh pr merge *)", 'Write', ]   # one line
none = []

[secrets]
provider = "infisical"
host = "https://secrets.example.com"
'''

    def test_reads_the_subset(self) -> None:
        data = flat_toml.loads(self.TEXT)
        self.assertEqual(data["id"], "x-1")
        self.assertEqual(data["quote"], 'say "hi" \\ tab\there\nnext é')
        self.assertEqual(data["literal"], "C:\\path # not a comment")
        self.assertEqual((data["count"], data["neg"], data["on"], data["off"], data["empty"]),
                         (3, -12, True, False, ""))
        self.assertEqual((data["list"], data["none"]), (["Bash(gh pr merge *)", "Write"], []))
        self.assertEqual(data["secrets"], {"provider": "infisical", "host": "https://secrets.example.com"})
        if tomllib:
            self.assertEqual(data, tomllib.loads(self.TEXT))

    def test_reads_manager_mcp_servers(self) -> None:
        text = '[mcp.notes-owner] # bound slot\ncommand = "notes"\nargs = ["list"]\n[mcp.other]\ncommand = "other"\n'
        data = flat_toml.loads(text)
        self.assertEqual(data, {"mcp.notes-owner": {"command": "notes", "args": ["list"]},
                                "mcp.other": {"command": "other"}})
        for invalid in (text + "[mcp.other]\n", text + "[mcp.other.env]\n", "[mcp]\n" + text):
            with self.assertRaises(ValueError):
                flat_toml.loads(invalid)

    def test_round_trip(self) -> None:
        data = {"a": 'quotes " and \\ and\nnewline and \x01 and é', "n": 0, "b": True, "l": ['a "b"', ""],
                "s": {"k": "v", "m": 7}}
        text = flat_toml.dumps(data)
        self.assertEqual(flat_toml.loads(text), data)
        if tomllib:
            self.assertEqual(tomllib.loads(text), data)

    def test_refuses_what_it_does_not_read(self) -> None:
        for bad in ("a = [1, 2]", 'a = ["x"', 'a = ["x" "y"]', 'a = [["x"]]', "a = {b = 1}", "a.b = 1", 'a = """x"""', "a = 1979-05-27",
                    "a = 1.5", "a = bare", "a = 1\na = 2", "[s]\n[s]", "[a.b]", "a = \"open",
                    'a = "x" junk', "just text"):
            with self.assertRaises(ValueError, msg=bad):
                flat_toml.loads(bad)
        with self.assertRaisesRegex(ValueError, "line 2"):
            flat_toml.loads("ok = 1\nbad")


class AsksTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def add(self, question: str = "Which board do you use?", **kw) -> dict:
        ask = asks.new(question, kw.pop("recommended", "none yet"), kw.pop("record_to", "charter"),
                       on=kw.pop("on", DAY), **kw)
        asks.save(self.home, ask)
        return ask

    def test_new_and_read_back(self) -> None:
        ask = self.add(why="to file tickets", done_when="true", origin="install")
        self.assertEqual(ask["id"], "which-board-do-you-use")
        path = self.home / "asks" / "which-board-do-you-use.toml"
        self.assertEqual(asks.read(path), ask)
        self.assertEqual(asks.open_asks(self.home), [ask])

    def test_validation(self) -> None:
        with self.assertRaises(ValueError):
            asks.new("", "r", "t")
        with self.assertRaises(ValueError):
            asks.new("q", "r", "t", ask_id="Bad Id")
        path = self.home / "asks" / "other.toml"
        path.parent.mkdir()
        path.write_text('id = "not-other"\nquestion = "q"\nrecommended = "r"\nrecord_to = "t"\n')
        with self.assertRaisesRegex(ValueError, "does not match"):
            asks.open_asks(self.home)

    def test_surfacing_states(self) -> None:
        ask = asks.new("q", "r", "t", on=DAY)
        self.assertEqual(asks.to_surface(ask, DAY), "new")
        ask["surfaced"] = DAY
        self.assertEqual(asks.to_surface(ask, DAY), "")
        self.assertIn("waiting for an answer", asks.describe(ask, DAY))
        asks.snooze(ask, "2030-03-13")
        self.assertEqual((ask["snoozes"], asks.to_surface(ask, "2030-03-12")), (1, ""))
        self.assertIn("snoozed until 2030-03-13", asks.describe(ask, "2030-03-12"))
        self.assertEqual(asks.to_surface(ask, "2030-03-13"), "due")
        ask["surfaced"] = "2030-03-13"
        self.assertEqual(asks.to_surface(ask, "2030-03-14"), "")
        fresh = asks.snooze(asks.new("p", "r", "t", on=DAY), "2030-03-12")   # snoozed before asked
        self.assertEqual((asks.to_surface(fresh, DAY), asks.to_surface(fresh, "2030-03-12")), ("", "new"))

    def test_done_when(self) -> None:
        ask = asks.new("q", "r", "t", done_when="test -f answered")
        self.assertFalse(asks.done_passes(self.home, ask))
        (self.home / "answered").write_text("")
        self.assertTrue(asks.done_passes(self.home, ask))      # run from the repo root
        self.assertFalse(asks.done_passes(self.home, asks.new("q", "r", "t")))

    def test_seed_skips_what_is_answered_or_closed(self) -> None:
        defaults = self.home / "defaults"
        defaults.mkdir()
        (defaults / "one.toml").write_text('id = "one"\nquestion = "q1"\nrecommended = "r"\nrecord_to = "t"\n')
        (defaults / "two.toml").write_text('question = "q2"\nrecommended = "r"\nrecord_to = "t"\n'
                                           'done_when = "true"\n')
        self.assertEqual(asks.seed(self.home, defaults, on=DAY), ["one"])   # two: already answered
        self.assertEqual(asks.read(self.home / "asks" / "one.toml")["origin"], "core")
        self.assertEqual(asks.seed(self.home, defaults, on=DAY), [])
        asks.close(self.home, asks.find(self.home, "one"), "dropped", on=DAY)
        self.assertEqual(asks.seed(self.home, defaults, on=DAY), [])        # dropped stays dropped

    def test_the_core_default_ask_is_valid(self) -> None:
        created = asks.seed(self.home, ROOT / "core" / "asks", on=DAY)
        self.assertEqual(created, ["backup", "secrets-manager"])                     # no manager.toml here
        ask = asks.find(self.home, "secrets-manager")
        self.assertIn("manager.toml [secrets]", ask["record_to"])
        self.assertIn("secret.py provider", ask["done_when"])


class AskCliTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        for rel in ("core/bin/ask.py", "core/bin/secret.py", "core/lib/asks.py", "core/lib/flat_toml.py",
                    "core/lib/secret.py", "core/lib/watch.py", "core/asks/secrets-manager.toml",
                    "core/lib/instance.py", "core/lib/paths.py"):
            (self.home / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / rel, self.home / rel)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def cli(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(self.home / "core/bin/ask.py"), *args],
                              capture_output=True, text=True, timeout=30,
                              env=dict(os.environ, MANAGER_HOME=str(self.home)))

    def test_the_whole_life_of_an_ask(self) -> None:
        r = self.cli("add", "--question", "Which board?", "--recommended", "none yet",
                     "--record-to", "initiatives/x/charter.md", "--done-when", "test -f recorded",
                     "--id", "board", "--origin", "install")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.cli("add", "--question", "again", "--recommended", "r", "--record-to", "t",
                                  "--id", "board").returncode, 1)               # ids are unique
        self.assertIn("board: Which board? (recommended: none yet) · not asked yet", self.cli("list").stdout)

        r = self.cli("snooze", "board")
        self.assertEqual(r.returncode, 0, r.stderr)
        until = asks.days_from(asks.today(), 3)
        self.assertIn(f"until {until}", r.stdout)
        self.assertEqual(self.cli("snooze", "board", "--until", "2000-01-01").returncode, 2)
        self.assertEqual(self.cli("snooze", "board", "soon").returncode, 2)
        self.cli("snooze", "board", "5d")
        r = self.cli("snooze", "board", "1d")
        self.assertIn("snoozed 3 times", r.stdout)

        r = self.cli("done", "board", "--answer", "Linear")
        self.assertEqual(r.returncode, 1)                                       # not recorded yet
        self.assertIn("initiatives/x/charter.md", r.stderr)
        (self.home / "recorded").write_text("")
        r = self.cli("done", "board", "--answer", "Linear")
        self.assertEqual(r.returncode, 0, r.stderr)
        closed = asks.read(self.home / "asks" / "closed" / "board.toml")
        self.assertEqual((closed["outcome"], closed["answer"], closed["snoozes"]), ("done", "Linear", 3))
        self.assertFalse((self.home / "asks" / "board.toml").exists())
        self.assertEqual(self.cli("done", "board").returncode, 1)               # no longer open
        self.assertIn("no open asks", self.cli("list").stdout)

    def test_drop(self) -> None:
        self.cli("add", "--question", "Where are the invoices?", "--recommended", "r", "--record-to", "t")
        r = self.cli("drop", "where-are-the-invoices")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(asks.read(self.home / "asks/closed/where-are-the-invoices.toml")["outcome"], "dropped")

    def test_seed_adds_the_secrets_ask_until_it_is_answered(self) -> None:
        self.assertIn("seeded: secrets-manager", self.cli("seed").stdout)
        self.assertIn("nothing new", self.cli("seed").stdout)
        self.assertEqual(self.cli("done", "secrets-manager").returncode, 1)   # manager.toml missing
        (self.home / "manager.toml").write_text('[secrets]\nprovider = "none"\n')
        self.assertEqual(self.cli("done", "secrets-manager").returncode, 0)
        shutil.rmtree(self.home / "asks")
        self.assertIn("nothing new", self.cli("seed").stdout)                   # already answered


class AskOwnerSourceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.day = DAY
        patcher = mock.patch.object(asks, "today", lambda: self.day)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.source = next(s for s in load_sources(ROOT / "core" / "sources") if s.name == "ask_owner")
        self.source.home = self.home

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def add(self, ask_id: str, created: str = DAY, **kw) -> None:
        asks.save(self.home, asks.new(f"question {ask_id}?", f"answer {ask_id}", "somewhere",
                                      ask_id=ask_id, on=created, **kw))

    def poll(self) -> list:
        return self.source.poll({})

    def test_no_asks_folder_is_quiet(self) -> None:
        self.assertEqual(self.poll(), [])

    def test_first_sighting_is_info_once_and_two_a_day(self) -> None:
        for i, created in enumerate(("2030-03-01", "2030-03-02", "2030-03-03")):
            self.add(f"q{i}", created)
        first = self.poll()
        self.assertEqual([(s.kind, s.level) for s in first], [("ask_owner", INFO)] * 2)
        self.assertEqual(first[0].text, "q0: question q0? · recommended: answer q0")   # oldest first
        self.assertIn("ask.py done|snooze|drop q0", first[0].action)
        self.assertEqual(asks.find(self.home, "q0")["surfaced"], DAY)
        self.assertEqual(self.poll(), [])                      # never twice; the third waits a day
        self.day = "2030-03-11"
        self.assertEqual([s.text.split(":")[0] for s in self.poll()], ["q2"])

    def test_a_closed_ask_still_counts_towards_the_day(self) -> None:
        self.add("a")
        self.add("b")
        self.add("c")
        self.poll()
        asks.close(self.home, asks.find(self.home, "a"), "done", on=DAY)
        self.assertEqual(self.poll(), [])

    def test_snooze_ends_then_due_and_after_three_asks_to_drop(self) -> None:
        self.add("s")
        self.poll()
        for n, until in enumerate(("2030-03-13", "2030-03-16", "2030-03-19"), 1):
            ask = asks.find(self.home, "s")
            asks.save(self.home, asks.snooze(ask, until))
            self.day = asks.days_from(until, -1)
            self.assertEqual(self.poll(), [])
            self.day = until
            due = self.poll()
            self.assertEqual([s.kind for s in due], ["ask_owner_due"])
            self.assertEqual("ask whether to drop it" in due[0].text, n >= 3)
            self.assertEqual(self.poll(), [])

    def test_closes_itself_once_done_when_passes(self) -> None:
        self.add("rec", done_when="test -f recorded")
        self.poll()
        (self.home / "recorded").write_text("")
        lines = self.poll()
        self.assertEqual([s.kind for s in lines], ["ask_owner_closed"])
        self.assertEqual(asks.read(self.home / "asks/closed/rec.toml")["outcome"], "done")
        self.assertEqual(self.poll(), [])

    def test_a_broken_ask_file_fails_loudly(self) -> None:
        (self.home / "asks").mkdir()
        (self.home / "asks" / "bad.toml").write_text("not toml")
        with self.assertRaises(ValueError):
            self.poll()

    def test_dry_run_writes_nothing(self) -> None:
        self.add("d", done_when="false")
        self.add("e", done_when="true")
        before = sorted(p.read_text() for p in (self.home / "asks").glob("*.toml"))
        self.source.dry_run = True
        self.assertEqual(sorted(s.kind for s in self.poll()), ["ask_owner", "ask_owner_closed"])
        self.assertEqual(sorted(p.read_text() for p in (self.home / "asks").glob("*.toml")), before)

    def test_runs_in_the_watch(self) -> None:
        self.add("w")
        clock = [1_000_000.0]
        watch = Watch([self.source], self.home / ".signals", clock=lambda: clock[0], log=lambda _l: None)
        watch.poll()
        self.assertFalse(watch.due())                          # info: rides into the next briefing
        clock[0] += 3600
        self.assertTrue(watch.due())
        self.assertEqual([line.split(":")[0] for line in watch.flush()], ["INFO ask_owner"])


if __name__ == "__main__":
    unittest.main()
