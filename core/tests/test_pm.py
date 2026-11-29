"""Tests for scoped instances (initiative PMs): core/lib/instance.py, the sources pm_reports,
pm_watchdog and pm_inbox, the watch's scope, and core/bin/new-pm.py.
Run: python3 -m unittest discover -s core/tests"""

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

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core" / "lib"))

import instance  # noqa: E402
from watch import IMPORTANT, INFO, Signal, Source, Watch, load_sources  # noqa: E402

SOURCES = {s.name: type(s) for s in load_sources(ROOT / "core" / "sources")}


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
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.manager = self.root / "manager"
        self.pm = self.root / "pms" / "shop"
        (self.pm / "outbox").mkdir(parents=True)
        (self.pm / "inbox").mkdir()
        toml(self.manager, f'[instance]\nkind = "manager"\npm_silent_after = 3600\n\n[pms]\nshop = "{self.pm}"\n')
        toml(self.pm, f'[instance]\nkind = "pm"\ninitiative = "shop"\nparent = "{self.manager}"\n'
                      f'repo = "{self.root}/shop"\n')

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def source(self, name: str, home: Path) -> Source:
        src = SOURCES[name]()
        src.name, src.home = name, home
        return src


class InstanceTest(Base):
    def test_no_toml_is_a_manager_without_pms(self) -> None:
        inst = instance.load(self.root / "nowhere")
        self.assertEqual((inst.kind, inst.scope, inst.pms, inst.pm_silent_after), ("manager", "", {}, 7200))
        self.assertTrue(inst.in_scope("anything"))

    def test_a_secrets_only_toml_is_a_manager(self) -> None:
        toml(self.root / "old", '[secrets]\nprovider = "none"\n')
        self.assertEqual(instance.load(self.root / "old").kind, "manager")

    def test_manager_and_pm(self) -> None:
        manager = instance.load(self.manager)
        self.assertEqual((manager.pms, manager.pm_silent_after), ({"shop": self.pm}, 3600))
        pm = instance.load(self.pm)
        self.assertEqual((pm.kind, pm.scope, pm.parent, pm.repo), ("pm", "shop", self.manager, self.root / "shop"))
        self.assertTrue(pm.in_scope("shop"))
        self.assertTrue(pm.in_scope(""))
        self.assertFalse(pm.in_scope("other"))

    def test_the_template_reads_as_a_manager(self) -> None:
        text = (ROOT / "core" / "templates" / "manager.toml").read_text()
        (self.root / "manager.toml").write_text(text)
        inst = instance.load(self.root)
        self.assertEqual((inst.kind, inst.initiative, inst.pms), ("manager", "", {}))

    def test_bad_configs_are_refused(self) -> None:
        for bad in ('[instance]\nkind = "boss"\n',
                    '[instance]\nkind = "pm"\ninitiative = "shop"\n',            # no parent
                    '[instance]\nkind = "pm"\ninitiative = "x"\nparent = "/m"\n[pms]\ny = "/p"\n',
                    '[instance]\npm_silent_after = 0\n',
                    '[pms]\nshop = 3\n'):
            toml(self.root / "bad", bad)
            with self.assertRaises(ValueError, msg=bad):
                instance.load(self.root / "bad")

    def test_read_entry(self) -> None:
        path = entry(self.pm / "outbox", "a.md", "decision", title='"Pick a price"')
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
        box = self.pm / "outbox"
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


class PmReportsTest(Base):
    def test_each_entry_once_with_its_level(self) -> None:
        src = self.source("pm_reports", self.manager)
        box = self.pm / "outbox"
        entry(box, "1.md", "report", title="Release ready")
        entry(box, "2.md", "escalation", title="CI red for a day")
        entry(box, "3.md", "decision", initiative="other", title="Pick one")
        memory: dict = {}
        signals = src.poll(memory)
        self.assertEqual([(s.kind, s.tag, s.level) for s in signals],
                         [("pm_report", "shop", INFO), ("pm_report", "shop", IMPORTANT), ("pm_report", "shop", IMPORTANT)])
        self.assertEqual(signals[0].text, f"report: Release ready · {box / '1.md'}")
        self.assertIn("(says initiative other)", signals[2].text)
        self.assertIn("briefing", signals[2].action)
        self.assertEqual(src.poll(memory), [])
        entry(box, "4.md", "nonsense")
        bad = src.poll(memory)
        self.assertEqual([(s.kind, s.level) for s in bad], [("pm_report", IMPORTANT)])
        self.assertIn("unreadable outbox entry", bad[0].text)

    def test_nothing_in_a_pm_or_without_pms(self) -> None:
        entry(self.pm / "outbox", "1.md", "report")
        self.assertEqual(self.source("pm_reports", self.pm).poll({}), [])
        toml(self.root / "plain", '[secrets]\nprovider = "none"\n')
        self.assertEqual(self.source("pm_reports", self.root / "plain").poll({}), [])

    def test_a_missing_outbox_fails_loudly(self) -> None:
        shutil.rmtree(self.pm / "outbox")
        src = self.source("pm_reports", self.manager)
        src.every = 1
        clock = [1000.0]
        watch = Watch([src], self.root / ".signals", clock=lambda: clock[0], log=lambda _l: None)
        kinds = []
        for _ in range(3):
            kinds += [r["kind"] for r in watch.poll()]
            clock[0] += 1
        self.assertEqual(kinds, ["source_down"])


class PmWatchdogTest(Base):
    def watchdog(self, sessions):
        src = self.source("pm_watchdog", self.manager)
        src.sessions = lambda: sessions
        return src

    def quiet_for(self, seconds: float) -> None:
        then = time.time() - seconds
        for path in [self.pm / "outbox", *(self.pm / "outbox").iterdir()]:
            os.utime(path, (then, then))
        journal = self.pm / "journal.md"
        journal.write_text("# Journal\n")
        os.utime(journal, (then, then))

    def terminal(self, status: str) -> dict:
        return {os.path.realpath(self.pm): {"address": "t4", "status": status}}

    def test_quiet_and_idle_is_silent_once_then_back(self) -> None:
        self.quiet_for(2 * 3600)
        src = self.watchdog(self.terminal("idle"))
        memory: dict = {}
        signals = src.poll(memory)
        self.assertEqual([(s.kind, s.tag, s.level) for s in signals], [("pm_silent", "shop", IMPORTANT)])
        self.assertIn("nothing written for 2 h 00 min; session idle (t4)", signals[0].text)
        self.assertIn("hc read t4", signals[0].action)
        self.assertEqual(src.poll(memory), [])                     # once per silent spell
        entry(self.pm / "outbox", "day.md", "report", age=0)       # it writes again
        self.assertEqual([(s.kind, s.level) for s in src.poll(memory)], [("pm_back", INFO)])
        self.assertEqual(src.poll(memory), [])

    def test_working_or_recent_is_not_silent(self) -> None:
        self.quiet_for(2 * 3600)
        self.assertEqual(self.watchdog(self.terminal("working")).poll({}), [])
        self.quiet_for(600)
        self.assertEqual(self.watchdog(self.terminal("idle")).poll({}), [])
        self.assertEqual(self.watchdog({}).poll({}), [])           # gone, but not quiet for long yet

    def test_no_session_and_no_herdr(self) -> None:
        self.quiet_for(5 * 3600)
        gone = self.watchdog({}).poll({})
        self.assertIn("no live session", gone[0].text)
        unknown = self.watchdog(None).poll({})
        self.assertIn("session unknown", unknown[0].text)
        self.assertIn("nothing written for 5 h 00 min", unknown[0].text)

    def test_a_pm_that_never_wrote(self) -> None:
        signals = self.watchdog({}).poll({})
        self.assertIn("nothing written yet", signals[0].text)

    def test_nothing_without_pms_and_a_missing_home_raises(self) -> None:
        self.assertEqual(self.source("pm_watchdog", self.pm).poll({}), [])
        shutil.rmtree(self.pm / "outbox")
        with self.assertRaises(FileNotFoundError):
            self.watchdog({}).poll({})


class PmInboxTest(Base):
    def test_new_inbox_files_wake_the_pm(self) -> None:
        src = self.source("pm_inbox", self.pm)
        memory: dict = {}
        self.assertEqual(src.poll(memory), [])
        entry(self.pm / "inbox", "2030-03-10-1405-faq.md", "ticket", title="FAQ page")
        signals = src.poll(memory)
        self.assertEqual([(s.kind, s.tag, s.level) for s in signals], [("pm_inbox", "shop", IMPORTANT)])
        self.assertEqual(signals[0].text, "ticket: FAQ page · inbox/2030-03-10-1405-faq.md")
        self.assertIn("file it on the board", signals[0].action)
        self.assertEqual(src.poll(memory), [])
        entry(self.pm / "inbox", "bad.md", "report")
        self.assertIn("unreadable inbox entry inbox/bad.md", src.poll(memory)[0].text)

    def test_a_manager_inbox_is_left_alone(self) -> None:
        entry(self.manager / "inbox", "x.md", "task")
        self.assertEqual(self.source("pm_inbox", self.manager).poll({}), [])

    def test_a_missing_inbox_raises(self) -> None:
        shutil.rmtree(self.pm / "inbox")
        with self.assertRaises(FileNotFoundError):
            self.source("pm_inbox", self.pm).poll({})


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


class NewPmTest(unittest.TestCase):
    """core/bin/new-pm.py, run in a copy of the manager's home, then the PM's own watch in it."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.manager, self.repo, self.home = root / "manager", root / "shop", root / "pms" / "shop"
        shutil.copytree(ROOT / "core", self.manager / "core",
                        ignore=shutil.ignore_patterns("__pycache__", "tests"))
        shutil.copytree(ROOT / ".claude" / "skills", self.manager / ".claude" / "skills")
        (self.manager / "initiatives" / "shop").mkdir(parents=True)
        self.repo.mkdir()
        (self.manager / "manager.toml").write_text(
            '[secrets]\nprovider = "infisical"\nhost = "https://secrets.example.com"\nproject_dir = ""\n'
            'env = "dev"\naccess = "owner-session"\nlogin = "infisical login"\n')
        self.env = dict(os.environ, MANAGER_HOME=str(self.manager), GIT_AUTHOR_NAME="T",
                        GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="T",
                        GIT_COMMITTER_EMAIL="t@example.invalid")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def new_pm(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(self.manager / "core/bin/new-pm.py"), *args],
                              capture_output=True, text=True, timeout=60, env=self.env)

    def make(self) -> subprocess.CompletedProcess:
        return self.new_pm("shop", "--repo", str(self.repo), "--home", str(self.home), "--owner", "Sam")

    def test_makes_the_home(self) -> None:
        r = self.make()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f'shop = "{self.home}"', r.stdout)
        self.assertIn('"argv": ["claude", "--add-dir", "%s"]' % self.repo, r.stdout)
        self.assertIn("first commit made", r.stdout)
        for rel in ("inbox", "outbox", "archive/journal", "archive/todos", "overrides"):
            self.assertTrue((self.home / rel).is_dir(), rel)
        mission = (self.home / "mission.md").read_text()
        self.assertTrue(mission.startswith("---\nname: pm\n"))
        self.assertNotIn("{{", mission)
        self.assertNotIn("<!--", mission)
        self.assertIn("You are Sam's PM for shop", mission)
        self.assertEqual((self.home / ".claude/agents/pm.md").read_text(), mission)
        settings = json.loads((self.home / ".claude/settings.json").read_text())
        self.assertEqual(settings["agent"], "pm")
        self.assertEqual(settings["env"]["MANAGER_HOME"], str(self.home))
        self.assertEqual(settings["permissions"]["additionalDirectories"],
                         [str(self.repo), str(self.manager / "initiatives" / "shop")])
        for skill in ("signals", "records", "open-agent", "command-for-owner", "ask-owner"):
            self.assertTrue((self.home / ".claude/skills" / skill / "SKILL.md").exists(), skill)
        self.assertEqual(os.readlink(self.home / "core"), str(self.manager / "core"))
        inst = instance.load(self.home)
        self.assertEqual((inst.kind, inst.initiative, inst.parent, inst.repo),
                         ("pm", "shop", self.manager, self.repo))
        sys.path.insert(0, str(ROOT / "core" / "lib"))
        import secret
        cfg = secret.config(self.home)
        self.assertEqual((cfg["provider"], cfg["host"], cfg["env"]), ("infisical", "https://secrets.example.com", "dev"))
        for rel in ("journal.md", "TODO.md", "sources/PLAYBOOK.md"):
            self.assertNotIn("{{", (self.home / rel).read_text(), rel)
        tracked = subprocess.run(["git", "-C", str(self.home), "ls-files"], capture_output=True, text=True).stdout
        self.assertIn("mission.md", tracked)
        self.assertNotIn(".signals", tracked)

    def test_the_pm_watch_runs_in_its_home(self) -> None:
        self.assertEqual(self.make().returncode, 0)
        entry(self.home / "inbox", "2030-03-10-1405-faq.md", "task", title="Write the FAQ")
        env = dict(self.env, MANAGER_HOME=str(self.home))
        r = subprocess.run([sys.executable, "core/bin/signals.py", "--try", "pm_inbox"], cwd=self.home,
                           capture_output=True, text=True, timeout=30, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("IMPORTANT [shop] pm_inbox: task: Write the FAQ", r.stdout)

    def test_a_manager_without_secrets_gives_a_pm_without_secrets(self) -> None:
        (self.manager / "manager.toml").unlink()
        self.assertEqual(self.make().returncode, 0)
        self.assertNotIn("[secrets]", (self.home / "manager.toml").read_text())
        self.assertEqual(instance.load(self.home).kind, "pm")

    def test_refusals_change_nothing(self) -> None:
        r = self.new_pm("nope", "--repo", str(self.repo), "--home", str(self.home), "--owner", "Sam")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no " + str(self.manager / "initiatives" / "nope"), r.stderr)
        r = self.new_pm("shop", "--repo", str(self.repo), "--home", str(self.repo / "pm"), "--owner", "Sam")
        self.assertIn("inside the initiative's folder", r.stderr)
        r = self.new_pm("shop", "--repo", str(self.repo), "--home", str(self.manager / "pm"), "--owner", "Sam")
        self.assertIn("inside the manager's home", r.stderr)
        self.assertFalse(self.home.exists())
        self.home.mkdir(parents=True)
        (self.home / "keep.txt").write_text("someone's")
        r = self.make()
        self.assertEqual(r.returncode, 1)
        self.assertIn("isn't empty", r.stderr)
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), ["keep.txt"])


if __name__ == "__main__":
    unittest.main()
