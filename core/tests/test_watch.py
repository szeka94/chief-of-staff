"""Tests for core/lib/watch.py and core/bin/signals.py. Run: python3 -m unittest discover -s core/tests"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core" / "lib"))

from watch import (IMPORTANT, INFO, URGENT, Signal, Source, Watch, drop, load_sources,  # noqa: E402
                   render)


class Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


class Scripted(Source):
    """Returns the next scripted batch on each poll (an Exception in the script is raised)."""

    every = 60

    def __init__(self, name: str, batches: list) -> None:
        self.name, self.batches = name, list(batches)

    def poll(self, memory: dict):
        memory["polls"] = memory.get("polls", 0) + 1
        batch = self.batches.pop(0) if self.batches else []
        if isinstance(batch, Exception):
            raise batch
        return batch


class WatchTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name) / ".signals"
        self.clock = Clock()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def watch(self, *sources: Source) -> Watch:
        return Watch(list(sources), self.state, clock=self.clock, log=lambda _line: None)

    def test_line_format(self) -> None:
        r = Signal("ci_red", "repo#12 tests failed", "rerun once", tag="shop", level=URGENT).record(0, "x")
        self.assertEqual(render(r), "URGENT [shop] ci_red: repo#12 tests failed → rerun once")
        self.assertEqual(render(Signal("ping", "hello", level=INFO).record(0, "x")), "INFO ping: hello")

    def test_signal_validates(self) -> None:
        for bad in ({"kind": "Bad Kind"}, {"kind": "ok", "level": "loud"}, {"kind": "ok", "within": -1}):
            with self.assertRaises(ValueError):
                Signal(bad.get("kind"), "t", level=bad.get("level", IMPORTANT), within=bad.get("within"))
        self.assertEqual(Signal("a", "x\n  y").text, "x y")
        self.assertEqual(len(Signal("a", "z" * 1000).text), 300)

    def test_urgent_wakes_at_once(self) -> None:
        w = self.watch(Scripted("s", [[Signal("outage", "down", level=URGENT)]]))
        w.poll()
        self.assertTrue(w.due())

    def test_important_waits_ten_minutes_then_everything_flushes(self) -> None:
        w = self.watch(Scripted("s", [[Signal("decision", "pick one")], [Signal("fyi", "done", level=INFO)]]))
        w.poll()
        self.assertFalse(w.due())
        self.clock.now += 60
        w.poll()                                   # the info line arrives later...
        self.clock.now += 540
        self.assertTrue(w.due())                   # ...the important one is due at 10 min
        lines = w.flush()                          # and both go out together, important first
        self.assertEqual(lines, ["IMPORTANT decision: pick one", "INFO fyi: done"])
        self.assertFalse(w.due())
        self.assertEqual(w.flush(), [])

    def test_within_overrides_the_level(self) -> None:
        w = self.watch(Scripted("s", [[Signal("new_email", "from a client", within=3600)]]))
        w.poll()
        self.clock.now += 600
        self.assertFalse(w.due())                  # important by level, but may wait an hour
        self.clock.now += 3000
        self.assertTrue(w.due())

    def test_info_waits_an_hour(self) -> None:
        w = self.watch(Scripted("s", [[Signal("fyi", "x", level=INFO)]]))
        w.poll()
        self.clock.now += 3599
        self.assertFalse(w.due())
        self.clock.now += 1
        self.assertTrue(w.due())

    def test_urgent_flushes_waiting_lines_with_it(self) -> None:
        w = self.watch(Scripted("s", [[Signal("fyi", "earlier", level=INFO)], [Signal("outage", "now", level=URGENT)]]))
        w.poll()
        self.clock.now += 60
        w.poll()
        self.assertEqual(w.flush(), ["URGENT outage: now", "INFO fyi: earlier"])

    def test_sources_poll_on_their_own_schedule(self) -> None:
        s = Scripted("s", [])
        w = self.watch(s)
        w.poll()
        w.poll()
        self.clock.now += 59
        w.poll()
        self.assertEqual(w.data["sources"]["s"]["memory"]["polls"], 1)
        self.clock.now += 1
        w.poll()
        self.assertEqual(w.data["sources"]["s"]["memory"]["polls"], 2)

    def test_memory_and_pending_survive_a_restart(self) -> None:
        w = self.watch(Scripted("s", [[Signal("decision", "pick")]]))
        w.poll()
        w2 = self.watch(Scripted("s", []))
        self.assertEqual(w2.data["sources"]["s"]["memory"]["polls"], 1)
        self.clock.now += 600
        self.assertEqual(w2.flush(), ["IMPORTANT decision: pick"])

    def test_failing_source_down_once_then_up(self) -> None:
        boom = RuntimeError("no network")
        w = self.watch(Scripted("s", [boom, boom, boom, boom, [Signal("fyi", "back", level=INFO)]]))
        kinds = []
        for _ in range(5):
            kinds += [r["kind"] for r in w.poll()]
            self.clock.now += 60
        self.assertEqual(kinds, ["source_down", "source_up", "fyi"])

    def test_bad_return_counts_as_a_failure(self) -> None:
        w = self.watch(Scripted("s", ["not a signal"] * 3))
        for _ in range(3):
            new = w.poll()
            self.clock.now += 60
        self.assertEqual([r["kind"] for r in new], ["source_down"])

    def test_one_failing_source_never_stops_the_others(self) -> None:
        w = self.watch(Scripted("bad", [RuntimeError("x")]), Scripted("good", [[Signal("fyi", "ok", level=INFO)]]))
        self.assertEqual([r["kind"] for r in w.poll()], ["fyi"])

    def test_two_watches_never_lose_lines(self) -> None:
        a = self.watch(Scripted("s", [[Signal("one", "1", level=URGENT)]]))
        b = self.watch(Scripted("t", [[Signal("two", "2", level=URGENT)]]))
        a.poll()
        b.poll()                                   # b reloads, so a's line is kept
        self.assertEqual(sorted(a.flush()), ["URGENT one: 1", "URGENT two: 2"])
        self.assertEqual(b.flush(), [])            # a's flush is seen by b: nothing repeats

    def test_a_dropped_signal_is_taken_on_the_next_poll(self) -> None:
        w = self.watch()
        path = drop(self.state, Signal("owner_command", "ran `x`: exit 0", "check it", within=0))
        self.assertTrue(path.exists())
        self.assertEqual([r["source"] for r in w.poll()], ["inbox"])
        self.assertFalse(path.exists())            # taken once, never twice
        self.assertTrue(w.due())                   # within=0: wakes the watch at once
        self.assertEqual(w.flush(), ["IMPORTANT owner_command: ran `x`: exit 0 → check it"])
        self.assertEqual(w.poll(), [])

    def test_a_bad_drop_becomes_a_line_and_is_kept(self) -> None:
        inbox = self.state / "inbox"
        inbox.mkdir(parents=True)
        (inbox / "1.json").write_text("{not json")
        (inbox / "2.json").write_text('{"kind": "Bad Kind", "text": "x"}')
        (inbox / ".3.tmp").write_text("half written")   # not yet renamed: left alone
        w = self.watch()
        self.assertEqual([r["kind"] for r in w.poll()], ["inbox_bad", "inbox_bad"])
        self.assertEqual(sorted(p.name for p in inbox.iterdir()), [".3.tmp", "1.json.bad", "2.json.bad"])
        self.assertEqual(w.poll(), [])


class LoaderAndCliTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        (self.home / "sources").mkdir()
        (self.home / "core" / "lib").mkdir(parents=True)
        (self.home / "core" / "bin").mkdir(parents=True)
        for rel in ("core/lib/watch.py", "core/lib/instance.py", "core/lib/flat_toml.py", "core/bin/signals.py",
                    "core/lib/paths.py"):
            (self.home / rel).write_text((ROOT / rel).read_text())
        (self.home / "sources" / "pinger.py").write_text(textwrap.dedent('''
            from watch import URGENT, Signal, Source
            from watch import Source as Imported   # imported names are not sources

            class Pinger(Source):
                every = 1
                def poll(self, memory):
                    memory["n"] = memory.get("n", 0) + 1
                    return [Signal("ping", f"ping {memory['n']}", level=URGENT)]
        '''))
        (self.home / "sources" / "_draft.py").write_text("raise SystemExit('skipped')\n")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def cli(self, *args: str, timeout: float = 20) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(self.home / "core/bin/signals.py"), *args],
                              capture_output=True, text=True, timeout=timeout,
                              env=dict(os.environ, MANAGER_HOME=str(self.home)))

    def test_loader_finds_own_classes_only(self) -> None:
        sources = load_sources(self.home / "sources")
        self.assertEqual([s.name for s in sources], ["pinger"])

    def write_source(self, rel: str, cls: str, name: str = "") -> None:
        path = self.home / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(f'''
            from watch import INFO, Signal, Source

            class {cls}(Source):
                name = {name!r}
                every = 1
                def poll(self, memory):
                    return [Signal("ping", "{cls}", level=INFO)]
        '''))

    def test_core_defaults_load_first_and_a_fork_file_replaces_one(self) -> None:
        core, fork = self.home / "core" / "sources", self.home / "sources"
        self.write_source("core/sources/pinger.py", "CorePinger")
        self.write_source("core/sources/zeta.py", "CoreZeta")
        self.write_source("core/sources/quiet.py", "CoreQuiet")
        (fork / "quiet.py").write_text("# turned off in this fork\n")   # an empty file: no source
        sources = load_sources(core, fork, self.home / "missing")
        self.assertEqual([(s.name, type(s).__name__) for s in sources],
                         [("zeta", "CoreZeta"), ("pinger", "Pinger")])   # the fork's pinger won
        self.assertEqual([s.name for s in load_sources(core)], ["pinger", "quiet", "zeta"])

    def test_two_sources_with_one_name_still_raise(self) -> None:
        self.write_source("sources/other.py", "Other", name="pinger")     # same folder
        with self.assertRaisesRegex(ValueError, "share a name"):
            load_sources(self.home / "sources")
        (self.home / "sources" / "other.py").unlink()
        self.write_source("core/sources/renamed.py", "Renamed", name="pinger")  # another file name
        with self.assertRaisesRegex(ValueError, "share a name"):
            load_sources(self.home / "core" / "sources", self.home / "sources")

    def test_cli_loads_core_sources(self) -> None:
        self.write_source("core/sources/default_one.py", "DefaultOne")
        listed = self.cli("--list").stdout
        self.assertIn("default_one", listed)
        self.assertIn("pinger", listed)
        self.assertIn("INFO ping: DefaultOne", self.cli("--try", "default_one").stdout)

    def test_try_saves_nothing(self) -> None:
        r = self.cli("--try", "pinger")
        self.assertIn("URGENT ping: ping 1", r.stdout)
        r = self.cli("--try", "pinger")
        self.assertIn("ping 1", r.stdout)          # memory wasn't saved by the first --try
        self.assertFalse((self.home / ".signals" / "state.json").exists())

    def test_installed_home_leaves_the_queue_to_the_hub(self) -> None:
        """A stale startup instruction cannot acquire the queue lock."""
        (self.home / "manager.toml").touch()
        result = self.cli("--wait")
        self.assertEqual(result.returncode, 3)
        self.assertIn("hub owns signal delivery", result.stderr)
        self.assertFalse((self.home / ".signals/watch.lock").exists())

    def test_wait_prints_and_exits(self) -> None:
        start = time.time()
        r = self.cli("--wait")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "URGENT ping: ping 1")
        self.assertLess(time.time() - start, 10)

    def test_second_wait_exits_3(self) -> None:
        (self.home / "sources" / "pinger.py").unlink()
        first = subprocess.Popen([sys.executable, str(self.home / "core/bin/signals.py"), "--wait"],
                                 env=dict(os.environ, MANAGER_HOME=str(self.home)),
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            time.sleep(1.5)
            r = self.cli("--wait")
            self.assertEqual(r.returncode, 3)
            self.assertIn("already running", r.stderr)
            self.assertEqual(self.cli("--flush").returncode, 0)   # flush never blocks on the watch
        finally:
            first.kill()
            first.communicate()

    def test_wait_wakes_on_a_drop_without_any_source(self) -> None:
        (self.home / "sources" / "pinger.py").unlink()
        drop(self.home / ".signals", Signal("owner_command", "ran `x`: exit 0", within=0))
        r = self.cli("--wait")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "IMPORTANT owner_command: ran `x`: exit 0")

    def test_list(self) -> None:
        self.assertIn("pinger", self.cli("--list").stdout)


class ExamplesTest(unittest.TestCase):
    def test_folder_drop_baseline_then_new(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            os.environ["FOLDER_DROP_DIR"] = d
            try:
                (Path(d) / "old.txt").write_text("x")
                src = load_sources(ROOT / "core" / "examples" / "sources")
                drop = next(s for s in src if s.name == "folder_drop")
                memory: dict = {}
                self.assertEqual(drop.poll(memory), [])             # baseline: nothing sent
                (Path(d) / "new.txt").write_text("y")
                sig = drop.poll(memory)
                self.assertEqual([s.text for s in sig], [f"new.txt dropped in {Path(d).name}/"])
                self.assertEqual(sig[0].wait, 3600)
                self.assertEqual(drop.poll(memory), [])             # never twice
            finally:
                del os.environ["FOLDER_DROP_DIR"]

    def test_http_health_transitions(self) -> None:
        src = load_sources(ROOT / "core" / "examples" / "sources")
        health = next(s for s in src if s.name == "http_health")
        type(health).poll.__globals__["URL"] = "http://example.invalid/health"
        results = iter(["timeout", "timeout", "timeout", "timeout", None, None])
        health.check = lambda: next(results)
        memory: dict = {}
        kinds = [[s.kind for s in health.poll(memory)] for _ in range(6)]
        self.assertEqual(kinds, [[], [], ["outage"], [], ["recovered"], []])

    def test_template_is_complete_python_once_filled(self) -> None:
        text = (ROOT / "core" / "templates" / "source.py").read_text()
        self.assertIn("class <Name>(Source):", text)
        filled = text.replace("<Name>", "Example")
        compile(filled, "source.py", "exec")


if __name__ == "__main__":
    unittest.main()
