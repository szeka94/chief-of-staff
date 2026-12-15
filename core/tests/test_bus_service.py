"""Tick the real bus pipeline against injected sources and time."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from zoneinfo import ZoneInfo

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "lib"))

import instance
import watch
from bus import bookmarks, waiting
from bus.proc import ProcResult
from bus.service import EmitRequest, Service, ServiceEnv, rewind_slept
from bus.source_spec import approve_program


class BusServiceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(self.enter_temp()) / "home"
        self.home.mkdir()
        self.root = self.home.parent / "root"
        (self.root / "core" / "sources").mkdir(parents=True)
        self.shop = self.home / "initiatives" / "shop"
        self.shop.mkdir(parents=True)
        (self.shop / "manager.toml").write_text(
            f'[instance]\nkind = "initiative"\ninitiative = "shop"\nparent = "{self.home}"\n', encoding="utf-8"
        )
        self.toml = self.home / "manager.toml"
        self.toml.write_text('[signals]\nengine = "bus"\n', encoding="utf-8")
        self.now = 1_899_900_000.0
        self.stop = Event()
        self.service = Service(
            ServiceEnv(
                self.home,
                self.root,
                lambda: self.now,
                self._sleep,
                ZoneInfo("Europe/London"),
                {"HOME": str(self.home), "COS_HUB_DIR": str(self.home.parent / "hub"), "TZ": "Europe/London"},
                self._poll,
            )
        )
        self.polls = []

    def enter_temp(self) -> str:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        return folder.name

    def _sleep(self, seconds):
        self.now += seconds
        self.stop.set()

    def _poll(self, argv, request, *, env, timeout, cwd):
        self.polls.append(request)
        return ProcResult(0, '{"kind":"order","text":"New order","key":"one"}\n{"bookmark":{"cursor":1}}\n')

    def _source(self, home: Path, *, approve: bool = True) -> None:
        folder = home / "sources"
        folder.mkdir()
        (folder / "orders.py").write_text("# The fake runner supplies the wire output.\n", encoding="utf-8")
        (folder / "orders.toml").write_text('schedule = "every 5m"\n', encoding="utf-8")
        if approve:
            target = "orders" if home == self.home else "shop.orders"
            approve_program(self.home, self.service.folder, target, now=self.now)

    def _tree(self, code: str) -> None:
        folder = self.home / "signals"
        folder.mkdir()
        (folder / "tree.py").write_text(code, encoding="utf-8")

    def test_pipeline_registers_listener_routes_and_expires(self) -> None:
        self._source(self.shop)
        self._tree(
            "from bus.tree import Pick, Route\n"
            'ROOT = Pick("initiative", lambda r: r.facts["initiative"], '
            '{"shop": Route(("im.shop", "manager"), level="urgent")})\n'
        )
        marks = self.service.folder / "bookmarks"
        bookmarks.write_heartbeat(
            self.service.folder / "listeners", "im.shop", bookmarks.Heartbeat(os.getpid(), self.now, "t1", "channel")
        )
        self.assertEqual(self.service.tick()["events"], 1)
        event, delivery = self.service.log.read()
        self.assertEqual(event["id"], "shop.orders:one")
        self.assertEqual(event["facts"], {"initiative": "shop"})
        self.assertEqual(event["labels"], ["shop"])
        self.assertEqual(delivery["to"], "im.shop")
        self.assertEqual(waiting.waiting(self.service.log, marks, "im.shop", now=self.now).pushable_signals, [delivery])
        self.now += 40
        self.service.tick()
        self.assertEqual([e["type"] for e in self.service.log.read()], ["event", "delivery", "resolve", "delivery"])
        status = json.loads((self.service.folder / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(status["open_claims"]["shop.orders:one"]["owner"], "manager")
        self.assertEqual(status["sources"]["shop.orders"]["last_run"], self.now - 40)
        self.assertNotIn("bookmark", status["sources"]["shop.orders"])

    def test_carry_over_scoped_pending_and_due_state_only_once(self) -> None:
        self._source(self.shop)
        self._source(self.home)
        for home in (self.home, self.shop):
            state = home / ".signals" / "state.json"
            state.parent.mkdir(exist_ok=True)
            state.write_text(
                json.dumps(
                    {
                        "sources": {"orders": {"memory": {"cursor": 7}, "last_poll": self.now - 10}},
                        "pending": [
                            {"source": "orders", "kind": "order", "text": "Already queued", "id": "orders:queued:one"}
                        ],
                        "seen_ids": {"orders": ["orders:queued:one"]},
                    }
                ),
                encoding="utf-8",
            )
        self.service.tick()
        self.assertEqual(self.polls, [])
        marker = self.service.folder / "carried_over.json"
        self.assertEqual(json.loads(marker.read_text(encoding="utf-8")), {"ts": self.now, "sources": 2, "pending": 2})
        self.now += 301
        self.service.tick()
        self.assertEqual([p["bookmark"] for p in self.polls], [{"cursor": 7}, {"cursor": 7}])
        events = [e for e in self.service.log.read() if e["type"] == "event"]
        self.assertEqual(
            [e["id"] for e in events], ["orders:queued:one", "shop.orders:queued:one", "orders:one", "shop.orders:one"]
        )
        self.assertEqual(self.service.tick(pretend_slept=301)["duplicates"], 2)

    def test_locks_hold_for_run_and_emit_still_works(self) -> None:
        def during_sleep(seconds):
            with self.assertRaisesRegex(RuntimeError, "already running"):
                self.service.tick()
            for home in (self.home, self.shop):
                with watch.watch_lock(home / ".signals") as held:
                    self.assertFalse(held)
                child = subprocess.run(
                    [sys.executable, str(CORE / "bin" / "signals.py"), "--wait"],
                    env={**self.service.ctx.env, "MANAGER_HOME": str(home)},
                    capture_output=True,
                    check=False,
                    timeout=10,
                )
                self.assertEqual(child.returncode, 3, child.stderr)
            self.assertEqual(self.service.emit(EmitRequest("order", "Order received", key="one")).id, "emit:one")
            self.assertIsNone(self.service.emit(EmitRequest("order", "Order received", key="one")))
            self._sleep(seconds)

        service = Service(replace(self.service.ctx, sleep=during_sleep))
        self.assertEqual(service.run(self.stop), 0)
        self.assertEqual(self.service.tick()["events"], 0)

    def test_classic_watch_prevents_carry_and_poll(self) -> None:
        with watch.watch_lock(self.shop / ".signals") as held:
            self.assertTrue(held)
            with self.assertRaisesRegex(RuntimeError, "a watch is already running"):
                self.service.tick()
        self.assertFalse((self.service.folder / "carried_over.json").exists())
        self.assertEqual(self.polls, [])

    def test_settings_are_inherited_and_an_initiative_cannot_run_a_bus(self) -> None:
        with (self.shop / "manager.toml").open("a", encoding="utf-8") as cfg:
            cfg.write('[signals]\nengine = "watch"\n')
        self.assertEqual(instance.load(self.shop).signals, instance.load(self.home).signals)
        with self.assertRaisesRegex(ValueError, "manager home"):
            Service(replace(self.service.ctx, home=self.shop)).tick()

    def test_disabled_creates_no_bus_state(self) -> None:
        self.toml.unlink()
        with self.assertRaisesRegex(ValueError, 'engine is "watch"'):
            self.service.tick()
        self.assertFalse(self.service.folder.exists())

    def test_inbox_and_unapproved_source(self) -> None:
        self._source(self.home, approve=False)
        inbox = self.shop / ".signals" / "inbox"
        inbox.mkdir(parents=True)
        (inbox / "order.json").write_text('{"kind":"order","text":"New order"}', encoding="utf-8")
        self.assertEqual(self.service.tick(), {"events": 2, "duplicates": 0, "invalid": 0, "notices": 1})
        self.assertEqual(self.polls, [])
        self.assertEqual(list(inbox.iterdir()), [])
        notice, blocked, _, drop, _ = self.service.log.read()
        self.assertEqual(notice["event"], "unapproved")
        self.assertEqual(blocked["kind"], "source_unapproved")
        self.assertEqual(drop["source"], "shop.inbox")
        self.assertEqual(drop["facts"], {"initiative": "shop"})

    def test_bad_drop_is_quarantined_and_broken_tree_falls_back(self) -> None:
        self._tree("ROOT = 1\n")
        inbox = self.home / ".signals" / "inbox"
        inbox.mkdir(parents=True)
        (inbox / "bad.json").write_text("[]", encoding="utf-8")
        (inbox / "good.json").write_text('{"kind":"order","text":"New order"}', encoding="utf-8")
        from contextlib import redirect_stderr
        from io import StringIO

        with redirect_stderr(StringIO()) as err:
            self.assertEqual(self.service.tick()["invalid"], 1)
            self.assertEqual(self.service.tick()["invalid"], 0)
        self.assertIn("invalid inbox drop bad.json", err.getvalue())
        self.assertEqual(err.getvalue().count("using the manager route"), 1)
        self.assertEqual(self.service.log.read()[-1]["to"], "manager")
        self.assertEqual([path.name for path in inbox.iterdir()], ["bad.json.bad"])

    def test_poll_receives_keyed_place_env_and_invalid_event_is_counted(self) -> None:
        self._source(self.home)
        with self.toml.open("a", encoding="utf-8") as cfg:
            cfg.write('[machine]\nkey = "shop"\nherdr_home = ".herdr"\n')

        def poll(argv, request, *, env, timeout, cwd):
            self.assertEqual(env["HC_SESSION"], "cos-shop")
            self.assertEqual(env["HERDR_APP_HOME"], str(self.home / ".herdr"))
            self.assertEqual(Path(env["COS_HUB_DIR"]).name, "cos-hub-shop")
            self.assertNotIn("HERDR_HOME", env)
            return ProcResult(0, '{"kind":"order","text":"Order failed","level":"invalid"}\n')

        ctx = self.service.ctx
        service = Service(replace(ctx, run_proc=poll, env={**ctx.env, "HERDR_HOME": str(self.home.parent / "herdr")}))
        self.assertEqual(service.tick()["invalid"], 1)
        self.assertEqual(service.log.read(), [])

    def test_source_label_selects_leaf_but_cannot_drop_urgent(self) -> None:
        self._source(self.shop)
        self._tree(
            'from bus.tree import Drop, Pick\nROOT = Pick("initiative", lambda r: "blog", {"shop": Drop("routine")})\n'
        )
        bookmarks.write_heartbeat(
            self.service.folder / "listeners", "im.shop", bookmarks.Heartbeat(os.getpid(), self.now, "t1", "channel")
        )

        def labeled(argv, request, *, env, timeout, cwd):
            return ProcResult(0, '{"kind":"order","text":"Order failed","label":"shop","level":"urgent"}\n')

        service = Service(replace(self.service.ctx, run_proc=labeled))
        service.tick()
        event, delivery = service.log.read()
        self.assertEqual(event["classified_by"], "source")
        self.assertEqual(event["labels"], ["shop"])
        self.assertTrue(event["drop_refused"])
        self.assertEqual(delivery["to"], "im.shop")

    def test_rewind_preserves_health_and_bookmark(self) -> None:
        folder = self.service.folder / "sources"
        folder.mkdir(parents=True)
        path = folder / "orders.json"
        path.write_text('{"last_run":100,"next_run":150,"bookmark":{"cursor":7}}', encoding="utf-8")
        self.assertEqual(rewind_slept(folder, 20), 1)
        self.assertEqual(
            json.loads(path.read_text(encoding="utf-8")), {"last_run": 80, "next_run": 130, "bookmark": {"cursor": 7}}
        )
