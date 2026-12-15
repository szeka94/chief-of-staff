"""One runner tick across schedules, approvals, child output and ingest."""

from __future__ import annotations

import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from zoneinfo import ZoneInfo

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "lib"))

from bus.ingest import Ingest, Seen
from bus.proc import ProcResult, run
from bus.runner import Runner, RunnerConfig, RunnerTick
from bus.source_spec import approve_program, load_all

PAYOUT = '{"kind":"payout", "text":"Shop payout ready", "key":"payout-1"}\n'
BOOKMARK = '{"bookmark":{"cursor":1}}\n'


class RunnerTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "home"
        self.home.mkdir()
        self.bus = self.home / ".signals/bus"
        self.root = Path(temp.name) / "root"
        self.now = 0
        self.calls = []
        self.result = ProcResult(0, PAYOUT + BOOKMARK)
        self.program = self.home / "sources/orders.py"
        self.program.parent.mkdir()
        self.program.write_text("# shop\n", encoding="utf-8")
        self.declaration = self.program.with_suffix(".toml")
        self.declaration.write_text('schedule = "every 5s"\nsecrets = ["SHOP_KEY"]\n', encoding="utf-8")
        self.approve()
        self.cfg = RunnerConfig(
            self.bus / "sources",
            self.root,
            self.home,
            lambda: self.now,
            ZoneInfo("UTC"),
            {"HOME": str(self.home), "SHOP_KEY": "shop", "ACME_KEY": "acme"},
            self.run_proc,
        )

    def approve(self):
        return approve_program(self.home, self.bus, "orders", now=self.now)

    def run_proc(self, argv, stdin_obj, *, env, timeout, cwd):
        self.calls.append((argv, stdin_obj, env, timeout, cwd))
        if isinstance(self.result, OSError):
            raise self.result
        return self.result

    def runner(self):
        return Runner(load_all(self.home, self.root, self.bus), self.cfg)

    def test_due_bookmark_and_ingest(self):
        runner = self.runner()
        first = runner.tick().events[0]
        self.assertEqual(first.source, "orders")
        _, payload, env, timeout, cwd = self.calls[0]
        self.assertEqual(
            payload,
            {
                "bookmark": None,
                "now": 0,
                "config": {
                    "name": "orders",
                    "home": str(self.home),
                    "manager_home": str(self.home),
                    "root": str(self.root),
                    "scope": "",
                },
            },
        )
        self.assertEqual(
            env,
            {"HOME": str(self.home), "SHOP_KEY": "shop", "MANAGER_HOME": str(self.home), "COS_ROOT": str(self.root)},
        )
        self.assertEqual((timeout, cwd), (30, self.home))
        self.assertEqual(
            runner.states()["orders"],
            {"bookmark": {"cursor": 1}, "failures": 0, "down": False, "last_run": 0, "next_run": 5},
        )
        self.now = 4
        self.assertEqual(self.runner().tick(), RunnerTick((), ()))
        self.now = 5
        second = self.runner().tick().events[0]
        self.assertEqual(self.calls[-1][1]["bookmark"], {"cursor": 1})
        ingest = Ingest(Seen(self.bus / "seen"), lambda: self.now)
        self.assertEqual(ingest.take(first.raw, first.source)[0].id, "orders:payout-1")
        self.assertEqual(ingest.take(second.raw, second.source), (None, True))

    def test_failure_and_recovery(self):
        runner = self.runner()
        runner.tick()
        for index, result in enumerate(
            (
                ProcResult(-9, BOOKMARK, timed_out=True),
                ProcResult(2, BOOKMARK),
                ProcResult(0, PAYOUT + "bad line"),
                OSError(),
                ProcResult(0, BOOKMARK + PAYOUT),
                ProcResult(0, '{"bookmark":NaN}\n'),
            ),
            1,
        ):
            self.now = index * 5
            self.result = result
            tick = runner.tick()
            if index == 3:
                self.assertEqual((tick.notices[0].event, tick.events[0].raw["kind"]), ("down", "source_down"))
            else:
                self.assertEqual(tick, RunnerTick((), ()))
            self.assertEqual(runner.states()["orders"]["bookmark"], {"cursor": 1})
        self.now += 5
        self.result = ProcResult(0, PAYOUT)
        tick = runner.tick()
        self.assertEqual(tick.notices[0].event, "up")
        self.assertEqual([row.raw["kind"] for row in tick.events], ["source_up", "payout"])
        self.assertEqual(runner.states()["orders"]["failures"], 0)

    def test_unapproved_hash_is_never_run_and_noticed_once_per_hash(self):
        runner = self.runner()
        for changed in (self.program, self.declaration):
            changed.write_text(changed.read_text(encoding="utf-8") + "# changed\n", encoding="utf-8")
            tick = runner.tick()
            self.assertEqual(tick.notices[0].event, "unapproved")
            self.assertEqual(tick.events[0].raw["kind"], "source_unapproved")
            self.assertEqual(self.runner().tick(), RunnerTick((), ()))
            self.assertEqual(self.calls, [])
        self.approve()
        self.assertEqual(self.runner().tick().notices, ())
        self.assertEqual(len(self.calls), 1)
        self.program.unlink()
        self.assertEqual(runner.tick().notices[0].event, "unapproved")

    def test_calendar_skip_and_on_time(self):
        self.declaration.write_text('schedule = "daily 00:05"\non_missed = "skip"\n', encoding="utf-8")
        self.approve()
        runner = self.runner()
        self.assertEqual(runner.tick(), RunnerTick((), ()))
        self.now = 361
        self.assertEqual(runner.tick(), RunnerTick((), ()))
        self.assertEqual(runner.states()["orders"]["next_run"], 86700)
        self.now = 86700
        self.assertEqual(len(runner.tick().events), 1)

    def test_real_native_template_round_trip(self):
        self.program.write_bytes((CORE / "templates/bus-source.py").read_bytes())
        self.declaration.write_bytes((CORE / "templates/bus-source.toml").read_bytes())
        self.approve()
        runner = Runner(load_all(self.home, self.root, self.bus), replace(self.cfg, run_proc=run))
        self.assertEqual(runner.tick(), RunnerTick((), ()))
        self.assertEqual(runner.states()["orders"]["failures"], 0)
