"""Tests for scoped instances (initiative managers): core/lib/instance.py, the sources
initiative_reports, initiative_watchdog and initiative_inbox, the watch's scope, and
core/bin/new-initiative-manager.py. Run: python3 -m unittest discover -s core/tests"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core" / "lib"))

import instance  # noqa: E402
import kept_messages
import secret  # noqa: E402
import toml_lite  # noqa: E402
from watch import IMPORTANT, INFO, Signal, Source, Watch, load_sources  # noqa: E402

SOURCES = {s.name: type(s) for s in load_sources(ROOT / "core" / "sources")}
SCRIPT = "core/bin/new-initiative-manager.py"


def entry(folder: Path, name: str, kind: str, initiative: str = "shop", title: str = "A title",
          age: float = 60) -> Path:
    """A mailbox file, `age` seconds old (old enough to be read)."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(f"---\nkind: {kind}\ninitiative: {initiative}\ncreated: 2030-03-10T14:05\n"
                    f"title: {title}\n---\nThe body.\n", encoding="utf-8")
    then = time.time() - age
    os.utime(path, (then, then))
    return path


def toml(home: Path, text: str) -> None:
    home.mkdir(parents=True, exist_ok=True)
    (home / "manager.toml").write_text(textwrap.dedent(text), encoding="utf-8")


class Base(unittest.TestCase):
    """A manager with initiatives shop (with an initiative manager) and plain (without)."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.manager = self.root / "manager"
        self.shop = self.manager / "initiatives" / "shop"
        (self.shop / "outbox").mkdir(parents=True)
        (self.shop / "inbox").mkdir()
        (self.manager / "initiatives" / "plain").mkdir()
        (self.manager / "initiatives" / "plain" / "charter.md").write_text("# plain\n")
        toml(self.manager, '[instance]\nkind = "manager"\ninitiative_silent_after = 3600\n')
        toml(self.shop, f'[instance]\nkind = "initiative"\ninitiative = "shop"\nparent = "{self.manager}"\n'
                        f'repo = "{self.root}/shop"\n')

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def source(self, name: str, home: Path) -> Source:
        src = SOURCES[name]()
        src.name, src.home = name, home
        return src


class InstanceTest(Base):
    def test_no_toml_is_a_manager(self) -> None:
        inst = instance.load(self.root / "nowhere")
        self.assertEqual((inst.kind, inst.scope, inst.silent_after), ("manager", "", 7200))
        self.assertTrue(inst.in_scope("anything"))

    def test_a_secrets_only_toml_is_a_manager(self) -> None:
        toml(self.root / "old", '[secrets]\nprovider = "none"\n')
        self.assertEqual(instance.load(self.root / "old").kind, "manager")

    def test_manager_and_initiative_manager(self) -> None:
        self.assertEqual(instance.load(self.manager).silent_after, 3600)
        self.assertEqual(instance.initiative_managers(self.manager), {"shop": self.shop})
        shop = instance.load(self.shop)
        self.assertEqual((shop.kind, shop.scope, shop.parent, shop.repo),
                         ("initiative", "shop", self.manager, self.root / "shop"))
        self.assertTrue(shop.in_scope("shop"))
        self.assertTrue(shop.in_scope(""))
        self.assertFalse(shop.in_scope("other"))

    def test_a_folder_scoped_to_another_initiative_is_refused(self) -> None:
        toml(self.manager / "initiatives" / "plain", f'[instance]\nkind = "initiative"\ninitiative = "shop"\n'
                                                     f'parent = "{self.manager}"\n')
        with self.assertRaisesRegex(ValueError, "but the folder is 'plain'"):
            instance.initiative_managers(self.manager)

    def test_the_template_reads_as_a_manager(self) -> None:
        (self.root / "manager.toml").write_text((ROOT / "core" / "templates" / "manager.toml").read_text())
        inst = instance.load(self.root)
        self.assertEqual((inst.kind, inst.initiative), ("manager", ""))

    def test_bad_configs_are_refused(self) -> None:
        for bad in ('[instance]\nkind = "boss"\n',
                    '[instance]\nkind = "initiative"\ninitiative = "shop"\n',      # no parent
                    '[instance]\ninitiative_silent_after = 0\n',
                    'instance = "flat"\n'):
            toml(self.root / "bad", bad)
            with self.assertRaises(ValueError, msg=bad):
                instance.load(self.root / "bad")

    def test_read_entry(self) -> None:
        path = entry(self.shop / "outbox", "a.md", "decision", title='"Pick a price"')
        self.assertEqual(instance.read_entry(path, "outbox"),
                         {"kind": "decision", "initiative": "shop", "created": "2030-03-10T14:05",
                          "title": "Pick a price"})
        with self.assertRaisesRegex(ValueError, "kind must be one of task, ticket"):
            instance.read_entry(path, "inbox")
        for text, error in (("no frontmatter\n", "no frontmatter"), ("---\nkind: report\n", "closing"),
                            ("---\nkind: report\n---\n", "missing initiative, created, title"),
                            ("---\nkind: report\ninitiative: s\ncreated: today\ntitle: t\n---\n", "ISO 8601"),
                            ("---\njust words\n---\n", "key: value")):
            path.write_text(text)
            with self.assertRaisesRegex(ValueError, error):
                instance.read_entry(path, "outbox")

    def test_unseen_passes_each_entry_on_once(self) -> None:
        box = self.shop / "outbox"
        entry(box, "old.md", "report", age=8 * 86400)
        entry(box, "a.md", "report")
        entry(box, "fresh.md", "report", age=0)        # may still be being written
        (box / ".b.md.tmp").write_text("half")
        (box / "notes.txt").write_text("not an entry")
        memory: dict = {}
        now = time.time()
        self.assertEqual([p.name for p in instance.unseen(box, memory, now)], ["a.md"])  # old: taken as read
        self.assertEqual(instance.unseen(box, memory, now), [])
        self.assertEqual([p.name for p in instance.unseen(box, memory, now + 10)], ["fresh.md"])
        (box / "a.md").unlink()
        instance.unseen(box, memory, now + 10)
        self.assertEqual(memory["seen"], ["fresh.md", "old.md"])     # never more than the folder holds
        entry(box, "late.md", "report", age=8 * 86400)               # old, but not on a first read
        self.assertEqual([p.name for p in instance.unseen(box, memory, now)], ["late.md"])
        with self.assertRaises(FileNotFoundError):
            instance.unseen(self.root / "missing", {}, now)


class InitiativeReportsTest(Base):
    def test_each_entry_once_with_its_level(self) -> None:
        src = self.source("initiative_reports", self.manager)
        box = self.shop / "outbox"
        entry(box, "1.md", "report", title="Release ready")
        entry(box, "2.md", "escalation", title="CI red for a day")
        entry(box, "3.md", "decision", initiative="other", title="Pick one")
        memory: dict = {}
        signals = src.poll(memory)
        self.assertEqual([(s.kind, s.tag, s.level) for s in signals],
                         [("initiative_report", "shop", INFO), ("initiative_report", "shop", IMPORTANT),
                          ("initiative_report", "shop", IMPORTANT)])
        self.assertEqual(signals[0].text, f"report: Release ready · {box / '1.md'}")
        self.assertEqual([s.wait for s in signals[:2]], [8 * 3600, 600])   # a report rides along
        self.assertIn("(says initiative other)", signals[2].text)
        self.assertIn("briefing", signals[2].action)
        self.assertEqual(src.poll(memory), [])
        entry(box, "4.md", "nonsense")
        bad = src.poll(memory)
        self.assertEqual([(s.kind, s.level) for s in bad], [("initiative_report", IMPORTANT)])
        self.assertIn("unreadable outbox entry", bad[0].text)

    def test_nothing_in_an_initiative_manager_or_without_one(self) -> None:
        entry(self.shop / "outbox", "1.md", "report")
        self.assertEqual(self.source("initiative_reports", self.shop).poll({}), [])
        toml(self.root / "plain", '[secrets]\nprovider = "none"\n')
        self.assertEqual(self.source("initiative_reports", self.root / "plain").poll({}), [])

    def test_a_missing_outbox_fails_loudly(self) -> None:
        shutil.rmtree(self.shop / "outbox")
        src = self.source("initiative_reports", self.manager)
        src.every = 1
        clock = [1000.0]
        watch = Watch([src], self.root / ".signals", clock=lambda: clock[0], log=lambda _l: None)
        kinds = []
        for _ in range(3):
            kinds += [r["kind"] for r in watch.poll()]
            clock[0] += 1
        self.assertEqual(kinds, ["source_down"])


class InitiativeWatchdogTest(Base):
    def watchdog(self, sessions):
        src = self.source("initiative_watchdog", self.manager)
        src.sessions = lambda: sessions
        return src

    def quiet_for(self, seconds: float) -> None:
        then = time.time() - seconds
        for path in [self.shop / "outbox", *(self.shop / "outbox").iterdir()]:
            os.utime(path, (then, then))
        journal = self.shop / "journal.md"
        journal.write_text("# Journal\n\n## 2030-03-10\n14:05 [shop] started; read the charter\n")
        os.utime(journal, (then, then))

    def terminal(self, status: str) -> dict:
        return {os.path.realpath(self.shop): {"address": "t4", "status": status}}

    def overdue(self) -> None:
        """A signal its session should have had long ago."""
        state = self.shop / ".signals" / "state.json"
        state.parent.mkdir(exist_ok=True)
        state.write_text(json.dumps({"pending": [{"due": 0}]}))

    def test_quiet_and_idle_is_silent_once_then_back(self) -> None:
        self.quiet_for(2 * 3600)
        self.overdue()
        src = self.watchdog(self.terminal("idle"))
        memory: dict = {}
        signals = src.poll(memory)
        self.assertEqual([(s.kind, s.tag, s.level) for s in signals], [("initiative_silent", "shop", IMPORTANT)])
        self.assertIn("nothing written for 2 h 00 min; session idle (t4)", signals[0].text)
        self.assertIn("hc read t4", signals[0].action)
        self.assertEqual(src.poll(memory), [])                     # once per silent spell
        entry(self.shop / "outbox", "day.md", "report", age=0)     # it writes again
        self.assertEqual([(s.kind, s.level) for s in src.poll(memory)], [("initiative_back", INFO)])
        self.assertEqual(src.poll(memory), [])

    def test_working_or_recent_is_not_silent(self) -> None:
        self.quiet_for(2 * 3600)
        self.assertEqual(self.watchdog(self.terminal("working")).poll({}), [])
        self.quiet_for(600)
        self.assertEqual(self.watchdog(self.terminal("idle")).poll({}), [])
        self.assertEqual(self.watchdog({}).poll({}), [])           # gone, but not quiet for long yet

    def test_waiting_at_a_prompt_is_told_after_a_quarter_of_an_hour(self) -> None:
        self.quiet_for(60)
        src = self.watchdog(self.terminal("blocked"))
        memory: dict = {}
        self.assertEqual(src.poll(memory), [])
        now = time.time()
        with mock.patch("time.time", return_value=now + 600):
            self.assertEqual(src.poll(memory), [])
        with mock.patch("time.time", return_value=now + 960):
            (signal,) = src.poll(memory)
        self.assertEqual((signal.kind, signal.tag, signal.level), ("initiative_blocked", "shop", IMPORTANT))
        self.assertIn("at a prompt for 16 min (t4)", signal.text)
        self.assertEqual(signal.wait, 0)                           # it has waited long enough already
        with mock.patch("time.time", return_value=now + 9000):
            self.assertEqual(src.poll(memory), [])                 # once, and not as silent too
        entry(self.shop / "outbox", "day.md", "report", age=0)
        src.sessions = lambda: self.terminal("working")
        self.assertEqual([s.kind for s in src.poll(memory)], ["initiative_back"])
        src.sessions = lambda: self.terminal("blocked")            # another prompt counts from its own start
        self.assertEqual(src.poll(memory), [])

    def test_one_at_rest_is_silent_only_when_something_waits_for_it(self) -> None:
        self.quiet_for(3 * 3600)
        hub = self.manager.parent / "hub"
        self.enterContext(mock.patch.object(instance, "hub_dir", lambda _place=None: hub))
        signals = self.shop / ".signals"
        due = json.dumps({"pending": [{"due": time.time()}]})
        wait = json.dumps([{"ident": "w1", "when": "agent_idle", "target": "t5", "note": "", "until": time.time(),
                            "next_check": 0}])
        message = json.dumps(dict.fromkeys(kept_messages.FIELDS, "x"))
        for path, text, said in (
            (self.manager / ".signals/undelivered/im.shop/1-1.json", message, "message"),
            (hub / "mail/t4/1-1.json", "{}", "message"),
            (self.shop / "inbox/2030-03-10-1405-colour.md", "Blue?", "inbox"),
            (signals / "state.json", due, "overdue"),
            (signals / "inbox/one.json", "{}", "overdue"),
            (hub / "waits/t4", wait, "notify_when"),
        ):
            path.parent.mkdir(parents=True, exist_ok=True)
            for status in ("idle", "done"):
                with self.subTest(path.name, status=status):
                    src = self.watchdog(self.terminal(status))
                    self.assertEqual(src.poll({}), [])             # nothing to do
                    path.write_text(text)
                    self.assertEqual(src.poll({}), [])             # only just arrived
                    with mock.patch("time.time", return_value=time.time() + 960):
                        (signal,) = src.poll({})
                        self.assertEqual(signal.kind, "initiative_silent")
                        self.assertRegex(signal.text, rf"session {status} \(t4\), but .*{said}")
                        for gone in ({}, None):                    # told whatever waits
                            self.assertEqual(len(self.watchdog(gone).poll({})), 1)
                    path.unlink()
        self.assertEqual(self.watchdog(self.terminal("idle")).poll({}), [])

    def test_an_inbox_entry_the_hub_took_is_not_waiting(self) -> None:
        self.quiet_for(3 * 3600)
        hub = self.manager.parent / "hub"
        self.enterContext(mock.patch.object(instance, "hub_dir", lambda _place=None: hub))
        path = self.shop / "inbox" / "2030-03-10-1405-colour.md"
        path.parent.mkdir(exist_ok=True)
        path.write_text("Blue?")
        self.enterContext(mock.patch("time.time", return_value=time.time() + 960))
        src = self.watchdog(self.terminal("idle"))
        self.assertEqual(len(src.poll({})), 1)
        for mark in (str(path), f"delivered:{path.resolve()}"):
            seen = hub / "seen" / instance.ledger_name(mark)
            seen.parent.mkdir(parents=True, exist_ok=True)
            seen.touch()
            self.assertEqual(src.poll({}), [])
            seen.unlink()

    def test_a_prompt_after_a_time_without_a_session_counts_from_its_own_start(self) -> None:
        self.quiet_for(60)
        src = self.watchdog(self.terminal("blocked"))
        memory: dict = {}
        now = time.time()
        for minutes, sessions, told in (
            (0, self.terminal("blocked"), []),
            (5, None, []),                                         # Herdr didn't answer: still the same wait
            (16, self.terminal("blocked"), ["initiative_blocked"]),
            (20, {}, []),                                          # its session ended
            (80, self.terminal("blocked"), []),
            (96, self.terminal("blocked"), ["initiative_blocked"]),
        ):
            src.sessions = lambda found=sessions: found
            with self.subTest(minutes), mock.patch("time.time", return_value=now + minutes * 60):
                self.assertEqual([s.kind for s in src.poll(memory)], told)

    def test_one_already_silent_is_told_when_a_prompt_stops_it(self) -> None:
        self.quiet_for(3 * 3600)
        self.overdue()
        src = self.watchdog(self.terminal("idle"))
        memory: dict = {}
        self.assertEqual([s.kind for s in src.poll(memory)], ["initiative_silent"])
        src.sessions = lambda: self.terminal("blocked")
        self.assertEqual(src.poll(memory), [])
        with mock.patch("time.time", return_value=time.time() + 960):
            self.assertEqual([s.kind for s in src.poll(memory)], ["initiative_blocked"])

    def test_no_session_and_no_herdr(self) -> None:
        self.quiet_for(5 * 3600)
        gone = self.watchdog({}).poll({})
        self.assertIn("no live session", gone[0].text)
        self.assertIn("first tab of shop's space", gone[0].action)
        unknown = self.watchdog(None).poll({})
        self.assertIn("session unknown", unknown[0].text)
        self.assertIn("nothing written for 5 h 00 min", unknown[0].text)

    def created(self, age: float) -> None:
        """The home as core/bin/new-initiative-manager.py leaves it, `age` seconds ago."""
        journal = (ROOT / "core/templates/journal.md").read_text().replace("{{i}}", "shop")
        (self.shop / "journal.md").write_text(journal.replace("{{today}}", "2030-03-10"))
        (self.shop / "outbox" / ".gitkeep").touch()
        then = time.time() - age
        for path in (self.shop / "journal.md", self.shop / "outbox" / ".gitkeep", self.shop / "outbox"):
            os.utime(path, (then, then))

    def test_one_made_but_never_started_is_not_silent(self) -> None:
        self.created(3 * 3600)
        memory: dict = {}
        for sessions in ({}, None):                                # no session; Herdr not answering
            self.assertEqual(self.watchdog(sessions).poll(memory), [])
        self.assertFalse(memory["shop"].get("started"))

    def test_one_that_ran_once_and_died_is_silent(self) -> None:
        self.created(3 * 3600)
        memory: dict = {}
        self.assertEqual(self.watchdog({}).poll(memory), [])
        self.assertEqual(self.watchdog(self.terminal("working")).poll(memory), [])   # started: seen live
        signals = self.watchdog({}).poll(memory)                   # gone again, nothing ever written
        self.assertEqual([(s.kind, s.tag) for s in signals], [("initiative_silent", "shop")])
        self.assertIn("nothing written for 3 h 00 min; no live session", signals[0].text)
        self.assertIn("first tab of shop's space", signals[0].action)

    def test_its_own_writing_shows_it_ran_whatever_the_watchdog_saw(self) -> None:
        self.created(3 * 3600)
        then = time.time() - 3 * 3600
        with (self.shop / "journal.md").open("a") as fh:           # it journalled, then died unseen
            fh.write("09:12 [shop] session started\n")
        os.utime(self.shop / "journal.md", (then, then))
        self.assertIn("no live session", self.watchdog({}).poll({})[0].text)
        self.created(3 * 3600)                                     # a new day: the line is in the archive
        (self.shop / "archive" / "journal").mkdir(parents=True)
        (self.shop / "archive/journal/2030-03-09.md").write_text("## 2030-03-09\n- 09:12 [shop] started\n")
        self.assertIn("session unknown", self.watchdog(None).poll({})[0].text)
        shutil.rmtree(self.shop / "archive")
        self.created(3 * 3600)
        report = entry(self.shop / "outbox", "day.md", "report", age=3 * 3600)       # or an outbox entry
        os.utime(self.shop / "outbox", (then, then))
        self.assertEqual(len(self.watchdog({}).poll({})), 1, report)

    def test_its_session_is_the_terminal_that_names_its_home(self) -> None:
        """It runs in the initiative's own folder, like its workers: `--add-dir <home>` tells it, or
        `--add-dir=<home>`."""
        repo = self.root / "shop"
        repo.mkdir()
        blog = self.root / "blog-home"
        blog.mkdir()
        fake = self.root / "bin" / "hc"
        fake.parent.mkdir()
        terminals = [
            {"address": "t1", "agent": "claude-code", "state": "live", "status": "working", "cwd": str(repo)},
            {"address": "t2", "agent": "claude-code", "state": "live", "status": "idle", "cwd": str(repo)},
            {"address": "t3", "agent": "zsh", "state": "live", "cwd": str(self.shop)},
            {"address": "t4", "agent": "pi", "state": "live", "status": "idle", "cwd": str(repo)},
            {"address": "t5", "agent": "pi", "state": "dead", "cwd": str(self.shop)},
        ]
        argv = {"t1": ["claude", "Read .manager/briefs/x.md and follow it."],
                "t2": ["claude", "--add-dir", str(self.shop), "--settings", str(self.shop / "s.json")],
                "t4": ["pi", f"--skill={blog}"]}
        fake.write_text("#!%s\nimport json, sys\n"
                        "if sys.argv[1] == 'ls':\n    print(json.dumps({'terminals': %r}))\n"
                        "else:\n    print(json.dumps({'foreground': {'argv': %r[sys.argv[2]]}}))\n"
                        % (sys.executable, terminals, argv))
        fake.chmod(0o755)
        path = os.environ["PATH"]
        os.environ["PATH"] = f"{fake.parent}{os.pathsep}{path}"
        try:
            sessions = self.source("initiative_watchdog", self.manager).sessions()
        finally:
            os.environ["PATH"] = path
        self.assertEqual(sessions[os.path.realpath(self.shop)]["address"], "t2")
        self.assertEqual(sessions[os.path.realpath(repo)]["address"], "t1")
        self.assertEqual(sessions[os.path.realpath(blog)]["address"], "t4")
        self.quiet_for(2 * 3600)
        self.overdue()
        self.assertIn("session idle (t2)", self.watchdog(sessions).poll({})[0].text)

    def test_nothing_in_an_initiative_manager(self) -> None:
        self.assertEqual(self.source("initiative_watchdog", self.shop).poll({}), [])

    def blog(self) -> Path:
        """A second initiative manager, checked before shop; it wrote long ago and has no session."""
        home = self.manager / "initiatives" / "blog"
        toml(home, f'[instance]\nkind = "initiative"\ninitiative = "blog"\nparent = "{self.manager}"\n'
                   f'repo = "{self.root}/blog"\n')
        (home / "outbox").mkdir()
        entry(home / "outbox", "day.md", "report", age=9000)
        return home

    def test_a_file_that_cannot_be_read_is_a_line_of_its_own(self) -> None:
        self.blog()
        self.quiet_for(3 * 3600)
        state = self.shop / ".signals" / "state.json"
        marks = self.manager / ".signals" / "bus" / "bookmarks"
        state.parent.mkdir()
        for path, text in ((state, "[]"), (state, '{"pending": [{"due": "soon"}]}'), (state, "{"),
                           (state, "[" * 20000),
                           (marks / "im.shop.json", "[]"), (marks / "im.shop.json", "{}")):
            with self.subTest(text=text, path=path.name):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
                memory: dict = {}
                src = self.watchdog(self.terminal("idle"))
                lines = src.poll(memory)
                self.assertEqual([(s.kind, s.tag) for s in lines],
                                 [("initiative_silent", "blog"), ("initiative_unreadable", "shop")])
                self.assertIn(str(path.parent if path == state else marks.parent), lines[1].text)
                self.assertEqual(src.poll(memory), [])             # each told once
                src.sessions = dict                                # a dead one is noticed all the same
                self.assertEqual([(s.kind, s.tag) for s in src.poll(memory)], [("initiative_silent", "shop")])
                path.unlink()
        shutil.rmtree(self.shop / "outbox")
        self.assertEqual([s.kind for s in self.watchdog({}).poll({})], ["initiative_silent", "initiative_unreadable"])

    def test_a_round_that_fails_notes_nothing(self) -> None:
        self.quiet_for(3 * 3600)
        src, memory = self.watchdog({}), {}
        with mock.patch.object(src, "_specialists", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            src.poll(memory)
        self.assertEqual(memory, {})
        self.assertEqual([s.kind for s in src.poll(memory)], ["initiative_silent"])

    def test_a_kept_message_that_cannot_be_read_is_named(self) -> None:
        self.quiet_for(3 * 3600)
        path = self.manager / ".signals" / "undelivered" / "im.shop" / "1-1.json"
        path.parent.mkdir(parents=True)
        path.write_text("[]")
        with mock.patch("time.time", return_value=time.time() + 960):
            (signal,) = self.watchdog(self.terminal("idle")).poll({})
        self.assertIn("a kept message to it can't be read (1-1.json)", signal.text)

    def test_told_once_it_is_news_again_when_its_session_ends_or_is_stopped(self) -> None:
        self.quiet_for(3 * 3600)
        self.overdue()
        now, memory = time.time(), {}
        silent, back, blocked = ["initiative_silent"], ["initiative_back"], ["initiative_blocked"]
        delivered = (self.shop / ".signals" / "state.json").unlink
        for minutes, sessions, before, told in (
            (0, self.terminal("idle"), None, silent),
            (5, {}, None, silent),                                 # it ended
            (10, {}, None, []),
            (15, None, None, []),                                  # Herdr doesn't answer: nothing new
            (20, self.terminal("idle"), None, []),                 # it runs again, and something still waits
            (25, self.terminal("idle"), delivered, back),
            (30, self.terminal("idle"), None, []),
            (35, {}, None, silent),                                # it ended after that
            (40, self.terminal("idle"), None, back),
            (45, self.terminal("blocked"), None, []),
            (65, self.terminal("blocked"), None, blocked),
            (70, {}, None, silent),
            (75, self.terminal("idle"), None, back),
        ):
            with self.subTest(minutes), mock.patch("time.time", return_value=now + minutes * 60):
                if before:
                    before()
                self.assertEqual([s.kind for s in self.watchdog(sessions).poll(memory)], told)

    def test_what_an_older_release_noted_ends_too(self) -> None:
        self.quiet_for(3 * 3600)
        memory = {"shop": {"started": True, "silent": True, "last": time.time()}}
        self.assertEqual([s.kind for s in self.watchdog(self.terminal("idle")).poll(memory)], ["initiative_back"])


class InitiativeInboxTest(Base):
    def test_new_inbox_files_wake_it(self) -> None:
        src = self.source("initiative_inbox", self.shop)
        memory: dict = {}
        self.assertEqual(src.poll(memory), [])
        entry(self.shop / "inbox", "2030-03-10-1405-faq.md", "ticket", title="FAQ page")
        signals = src.poll(memory)
        self.assertEqual([(s.kind, s.tag, s.level) for s in signals], [("initiative_inbox", "shop", IMPORTANT)])
        self.assertEqual(signals[0].text, "ticket: FAQ page · inbox/2030-03-10-1405-faq.md")
        self.assertIn("file it on the board", signals[0].action)
        self.assertEqual(src.poll(memory), [])
        entry(self.shop / "inbox", "bad.md", "report")
        self.assertIn("unreadable inbox entry inbox/bad.md", src.poll(memory)[0].text)

    def test_a_manager_inbox_is_left_alone(self) -> None:
        entry(self.manager / "inbox", "x.md", "task")
        self.assertEqual(self.source("initiative_inbox", self.manager).poll({}), [])

    def test_a_missing_inbox_raises(self) -> None:
        shutil.rmtree(self.shop / "inbox")
        with self.assertRaises(FileNotFoundError):
            self.source("initiative_inbox", self.shop).poll({})


class ScopeTest(unittest.TestCase):
    class Mixed(Source):
        name, every = "mixed", 60

        def poll(self, memory):
            return [Signal("ci_red", "ours", tag="shop"), Signal("ci_red", "theirs", tag="other"),
                    Signal("fyi", "global", level=INFO)]

    def test_a_scoped_watch_drops_other_initiatives(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            logged = []
            w = Watch([self.Mixed()], Path(d), log=logged.append, scope="shop")
            self.assertEqual([r["text"] for r in w.poll()], ["ours", "global"])
            self.assertIn("dropped a [other] ci_red line", logged[0])
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(len(Watch([self.Mixed()], Path(d), log=lambda _l: None).poll()), 3)


class NewInitiativeManagerTest(unittest.TestCase):
    """core/bin/new-initiative-manager.py, run in a copy of the manager's home, then its watch."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name).resolve()  # macOS: /var/folders is /private/var/folders, as the script prints it
        self.manager, self.repo = root / "manager", root / "shop"
        self.home = self.manager / "initiatives" / "shop"
        shutil.copytree(ROOT / "core", self.manager / "core",
                        ignore=shutil.ignore_patterns("__pycache__", "tests"))
        shutil.copytree(ROOT / ".claude" / "skills", self.manager / ".claude" / "skills")
        self.home.mkdir(parents=True)
        (self.home / "charter.md").write_text("# shop: the owner's charter\n")
        (self.home / "state.md").write_text("# shop: state\n")
        self.repo.mkdir()
        (self.manager / "manager.toml").write_text(
            '[secrets]\nprovider = "infisical"\nhost = "https://secrets.example.com"\nproject_dir = ""\n'
            'env = "dev"\naccess = "owner-session"\nlogin = "infisical login"\n')
        self.env = dict(os.environ, MANAGER_HOME=str(self.manager))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_script(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(self.manager / SCRIPT), *args],
                              capture_output=True, text=True, timeout=60, env=self.env)

    def make(self, initiative: str = "shop") -> subprocess.CompletedProcess:
        return self.run_script(initiative, "--repo", str(self.repo), "--owner", "Sam")

    def test_adds_its_files_to_the_initiative_folder(self) -> None:
        r = self.make()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.home / "charter.md").read_text(), "# shop: the owner's charter\n")
        self.assertEqual((self.home / "state.md").read_text(), "# shop: state\n")
        for rel in ("inbox/.gitkeep", "outbox/.gitkeep", "journal.md", "sources/PLAYBOOK.md"):
            self.assertTrue((self.home / rel).exists(), rel)
        self.assertFalse((self.home / "TODO.md").exists())          # the manager's TODO is the one list
        mission = (self.home / "mission.md").read_text()
        self.assertTrue(mission.startswith("---\nname: initiative-manager\n"))
        self.assertNotIn("{{", mission)
        self.assertNotIn("<!--", mission)
        self.assertIn("You are Sam's initiative manager for shop", mission)
        self.assertIn("**`initiative-manager`: load it at the start of every session and after every "
                      "compaction", mission)
        body = mission.split("---\n", 2)[2].strip().splitlines()
        self.assertLessEqual(len(body), 58, "the mission stays about half its first length: procedures go in the skill")
        self.assertEqual((self.home / ".claude/agents/initiative-manager.md").read_text(), mission)
        settings = json.loads((self.home / ".claude/settings.json").read_text())
        self.assertEqual(settings["agent"], "initiative-manager")
        self.assertEqual(settings["env"]["MANAGER_HOME"], str(self.home))
        self.assertEqual(settings["permissions"]["ask"], [f"Edit(/{self.home}/mission.md)"])
        for skill in ("initiative-manager", "signals", "records", "open-agent", "command-for-owner", "ask-owner",
                      "attention-answer"):
            link = self.home / ".claude" / "skills" / skill
            self.assertEqual(os.readlink(link), f"../../../../.claude/skills/{skill}")
            self.assertTrue((link / "SKILL.md").is_file(), skill)
        self.assertFalse((self.home / ".claude" / "skills" / "session-start").exists())   # the manager's own
        self.assertEqual(os.readlink(self.home / "core"), "../../core")
        inst = instance.load(self.home)
        self.assertEqual((inst.kind, inst.initiative, inst.parent, inst.repo),
                         ("initiative", "shop", self.manager, self.repo))
        self.assertEqual(instance.initiative_managers(self.manager), {"shop": self.home})
        cfg = secret.config(self.home)
        self.assertEqual((cfg["provider"], cfg["host"], cfg["env"]), ("infisical", "https://secrets.example.com", "dev"))
        for rel in ("journal.md", "sources/PLAYBOOK.md"):
            self.assertNotIn("{{", (self.home / rel).read_text(), rel)
        self.assertIn("add -- initiatives/shop/inbox/.gitkeep", r.stdout)
        self.assertIn('"folder": "%s"' % self.repo, r.stdout)
        self.assertIn('"argv": ["claude", "--add-dir", "%s", "--settings", "%s/.claude/settings.json", "--mcp-config='
                      % (self.home, self.home), r.stdout)
        self.assertIn('\\"--home\\",\\"%s\\"' % self.home, r.stdout)          # the hub, as this home
        self.assertIn('"--dangerously-load-development-channels=server:cos"]', r.stdout)
        self.assertIn("first tab of shop's space", r.stdout)

    def test_links_the_repo_to_its_home_and_keeps_the_link_out_of_git(self) -> None:
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        for _ in range(2):                                         # the second run adds nothing
            r = self.make()
            self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(os.readlink(self.repo / ".manager"), str(self.home))
        exclude = (self.repo / ".git/info/exclude").read_text().splitlines()
        self.assertEqual(exclude.count("/.manager"), 1)
        status = subprocess.run(["git", "-C", str(self.repo), "status", "--short"], capture_output=True, text=True)
        self.assertNotIn(".manager", status.stdout)

    def test_a_link_of_its_own_is_left_alone(self) -> None:
        (self.repo / ".manager").mkdir()
        r = self.make()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((self.repo / ".manager").is_dir() and not (self.repo / ".manager").is_symlink())
        self.assertIn("isn't a link to", r.stdout)

    def test_prints_the_manager_part_until_initiative_toml_has_one(self) -> None:
        r = self.make()
        self.assertIn(f"cos.py new shop --folder {self.repo}", r.stdout)
        block = r.stdout.split("[parts.manager]\n", 1)[1].split("\n\n", 1)[0]
        part = toml_lite.loads("[parts.manager]\n" + textwrap.dedent(block))["parts"]["manager"]
        self.assertEqual(part["task"], "Load the initiative-manager skill and follow its Starting part.")
        self.assertEqual(part["launcher"], "claude")
        (self.home / "initiative.toml").write_text('launcher = "claude"\n[parts]\nworker = "x"\n')
        r = self.make()
        self.assertIn(f"Add these lines at the end of {self.home / 'initiative.toml'}", r.stdout)
        self.assertNotIn("cos.py new", r.stdout)
        (self.home / "initiative.toml").write_text('[parts]\nmanager = { launcher = "claude" }\n')
        r = self.make()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("[parts.manager]", r.stdout)

    def test_a_second_run_adds_only_what_is_missing(self) -> None:
        self.assertEqual(self.make().returncode, 0)
        (self.home / "mission.md").write_text("edited by the owner\n")
        (self.home / "journal.md").unlink()
        r = self.make()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("added: initiatives/shop/journal.md\n", r.stdout)
        self.assertIn("kept as they were:", r.stdout)
        self.assertEqual((self.home / "mission.md").read_text(), "edited by the owner\n")

    def test_a_second_run_links_a_skill_a_release_added(self) -> None:
        self.assertEqual(self.make().returncode, 0)
        (self.home / ".claude" / "skills" / "attention-answer").unlink()     # a home made before it existed
        r = self.make()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("added: initiatives/shop/.claude/skills/attention-answer\n", r.stdout)
        self.assertTrue((self.home / ".claude" / "skills" / "attention-answer" / "SKILL.md").is_file())

    def test_its_watch_runs_in_its_folder(self) -> None:
        self.assertEqual(self.make().returncode, 0)
        entry(self.home / "inbox", "2030-03-10-1405-faq.md", "task", title="Write the FAQ")
        env = dict(self.env, MANAGER_HOME=str(self.home))
        r = subprocess.run([sys.executable, "core/bin/signals.py", "--try", "initiative_inbox"], cwd=self.home,
                           capture_output=True, text=True, timeout=30, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("IMPORTANT [shop] initiative_inbox: task: Write the FAQ", r.stdout)

    def test_a_fresh_process_called_through_its_core_link_works_on_its_home(self) -> None:
        """No MANAGER_HOME (a new pane, a scheduled job): the home is the one the script was called
        through, never the manager's that the `core` link points into."""
        self.assertEqual(self.make().returncode, 0)
        entry(self.home / "inbox", "2030-03-10-1405-faq.md", "task", title="Write the FAQ")
        (self.home / "journal.md").write_text("# Journal\n\n## 2020-01-01\n- 10:00 an old day\n")
        text = (self.manager / "manager.toml").read_text()
        (self.manager / "manager.toml").write_text(text.replace('"infisical"', '"doppler"'))
        env = {k: v for k, v in os.environ.items() if k != "MANAGER_HOME"}

        def run(script: str, *args: str) -> subprocess.CompletedProcess:
            r = subprocess.run([sys.executable, str(self.home / "core/bin" / script), *args], cwd=self.repo,
                               capture_output=True, text=True, timeout=30, env=env)
            self.assertEqual(r.returncode, 0, r.stderr)
            return r

        self.assertIn("IMPORTANT [shop] initiative_inbox: task: Write the FAQ",
                      run("signals.py", "--try", "initiative_inbox").stdout)
        run("ask.py", "add", "--question", "Which board?", "--recommended", "none yet",
            "--record-to", "charter.md", "--id", "board")
        self.assertTrue((self.home / "asks" / "board.toml").is_file())
        self.assertFalse((self.manager / "asks").exists())
        self.assertEqual(run("secret.py", "provider").stdout.strip(), "infisical")
        run("archive.py")
        self.assertTrue((self.home / "archive/journal/2020-01-01.md").is_file())
        self.assertFalse((self.manager / "archive").exists())
        self.assertFalse((self.manager / ".signals").exists())

    def test_a_manager_without_secrets_gives_one_without_secrets(self) -> None:
        (self.manager / "manager.toml").unlink()
        self.assertEqual(self.make().returncode, 0)
        self.assertNotIn("[secrets]", (self.home / "manager.toml").read_text())
        self.assertEqual(instance.load(self.home).kind, "initiative")

    def test_refusals_change_nothing(self) -> None:
        r = self.make("nope")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no " + str(self.manager / "initiatives" / "nope"), r.stderr)
        (self.home / "manager.toml").write_text('[secrets]\nprovider = "none"\n')
        r = self.make()
        self.assertEqual(r.returncode, 1)
        self.assertIn("isn't shop's initiative manager's", r.stderr)
        (self.home / "manager.toml").unlink()
        (self.home / ".claude").mkdir()
        (self.home / ".claude" / "settings.json").write_text('{"agent": "someone-else"}')
        r = self.make()
        self.assertEqual(r.returncode, 1)
        self.assertIn("doesn't start the initiative-manager agent", r.stderr)
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), [".claude", "charter.md", "state.md"])
        (self.home / ".claude" / "settings.json").unlink()
        shutil.rmtree(self.manager / ".claude" / "skills" / "records")
        r = self.make()
        self.assertEqual(r.returncode, 1)
        self.assertIn(".claude/skills has no records", r.stderr)
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), [".claude", "charter.md", "state.md"])


if __name__ == "__main__":
    unittest.main()
