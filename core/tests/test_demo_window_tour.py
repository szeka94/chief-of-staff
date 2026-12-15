"""Drive window cues with a recording window and controllable agent progress."""

from __future__ import annotations

import json
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from demo.beats import load_beats
from demo.manifest import read_record, write_json
from demo.model import Beat, parse_beat
from demo.window import active_window
from demo.window_tour import SETTLE_QUIET, _advance, _check, _play, cue_one
from test_demo_window import Setup

SETTLE_LOOK = ["herdr-app", "ls"]  # each beat first waits for the agents to settle


class TourTests(Setup, unittest.TestCase):
    def setUp(self):
        self.setup()
        self.drop = self.directory / "cues"
        self.log = self.directory / "log"
        self.state = self.directory / "tour.json"
        self.acknowledge = True
        self.seen = set()

    def sleep(self, delay):
        super().sleep(delay)
        if not self.acknowledge:
            return
        for path in self.drop.glob("*/*.json"):
            cue = read_record(path)
            if cue["id"] in self.seen:
                continue
            self.assertEqual(path.name, f"{cue['id']}.json")
            self.seen.add(cue["id"])
            path.unlink()
            self.log.mkdir(exist_ok=True)
            with (self.log / f"{cue['role']}.jsonl").open("a") as out:
                out.write(json.dumps({"type": "cue_done", "cue": cue["id"]}) + "\n")
                self.observations(cue["name"], out)

    def observations(self, name, out):
        if name == "status":
            row = {
                "type": "result",
                "tool": "status",
                "is_error": False,
                "text": "acme · 0/1 running · ok\nblog · 1/2 running · ok\nshop · 1/2 running · ok",
            }
            out.write(json.dumps(row) + "\n")
        elif name == "read-status":
            row = {
                "type": "result",
                "tool": "status",
                "is_error": False,
                "text": "shop · 1/2 running · ok\n"
                "  notes: stopped (command, no tab notes)\n"
                "  manager: running (agent, tab manager, idle)",
            }
            out.write(json.dumps(row) + "\n")
        elif name == "ping-shop":
            push = {"type": "push", "params": {"meta": {"kind": "fyi"}, "content": "Checkout note"}}
            with (self.log / "im.shop.jsonl").open("a") as listener:
                listener.write(json.dumps(push) + "\n")

    def test_real_beats_and_interactive_dispatch(self):
        self.assertEqual(self.cli("init"), 0)
        self.assertEqual(self.cli("cue", "next"), 1)
        self.assertIn("run demo up", self.err.getvalue())
        self.assertEqual(self.cli("up"), 0)
        self.assertEqual(self.cli("cue", "010-status"), 0, self.err.getvalue())
        self.assertEqual(read_record(self.state)["last_beat"], "010-status")
        self.stdin.write("\n")
        self.stdin.seek(0)
        self.assertEqual(self.cli("tour", before=True), 0, self.err.getvalue())
        self.assertEqual(read_record(self.state)["last_beat"], "020-message")
        self.assertIn("Press Enter", self.out.getvalue())
        self.assertEqual(self.seen, {"0001-status", "0002-read-status", "0003-ping-shop"})
        self.assertEqual(self.cli("cue", "not-a-beat"), 1)
        self.assertIn("unknown beat", self.err.getvalue())
        write_json(self.state, {"version": 1, "last_beat": "not-a-beat"})
        self.assertEqual(self.cli("cue", "next"), 1)
        self.assertIn("saved tour beat is unknown", self.err.getvalue())
        write_json(self.state, {"version": 1, "last_beat": "990-nothing-leaked"})
        self.assertEqual(self.cli("cue", "next"), 0)
        self.assertIn("Tour complete", self.out.getvalue())

    def test_missing_cue_ack_and_failing_observation(self):
        self.assertEqual(self.cli("up"), 0)
        self.acknowledge = False
        self.log.mkdir()
        (self.log / "manager.jsonl").write_text('{"type":"cue_done","cue":"earlier"}\n{"type"')
        self.assertEqual(self.cli("cue", "next"), 1)
        self.assertIn("did not complete status", self.err.getvalue())
        self.assertNotIn("last_beat", read_record(self.state))
        self.assertEqual(list(self.drop.glob("*/*.json")), [])
        beat = load_beats(self.ctx.root / "core/demo/tour/beats")[0]
        window = active_window(self.resolved(), self.deps)
        with self.assertRaisesRegex(ValueError, "observation log"):
            _check(window, beat)
        (self.log / "manager.jsonl").write_text("")
        with self.assertRaisesRegex(ValueError, "unmet check"):
            _check(window, beat)

    def test_auto_draws_before_the_demo_panel_command(self):
        self.assertEqual(self.cli("up"), 0)
        beat = Beat(
            "030-raise-answer-relay",
            "D3",
            "Ann decides",
            ({"op": "owner_answer", "title_contains": "Shop banner", "choice": "Keep"},),
            ({"check": "attention_item", "state": "answered", "contains": "Shop banner"},),
            "Choose Keep.",
        )
        item = {"title": "Shop banner", "id": "shop-banner"}
        with (
            patch("demo.window_tour._items", return_value=[item]),
            patch("demo.window_tour._load", return_value=[beat]),
        ):
            self.fake.calls.clear()
            self.assertEqual(self.cli("tour", "--auto"), 0, self.err.getvalue())
            calls = [argv for argv, *_ in self.fake.calls if argv != SETTLE_LOOK]
            self.assertEqual(calls[1], ["herdr-app", "shot"])
            self.assertEqual(
                calls[2][2:], ["answer", "shop-banner", "--data", '{"choice": "Keep"}', "--panel-token", "ann"]
            )
            self.assertEqual(read_record(self.state)["see"], "Choose Keep.")
            self.fake.calls.clear()
            self.assertEqual(cue_one(self.resolved(), beat.id, self.deps), 0)
            self.assertEqual([argv for argv, *_ in self.fake.calls if argv != SETTLE_LOOK], [["herdr-app", "status"]])
            self.assertIn("choose Keep for Shop banner", self.out.getvalue())
        with (
            patch("demo.window_tour._items", return_value=[item, item]),
            self.assertRaisesRegex(ValueError, "exactly one"),
        ):
            _play(active_window(self.resolved(), self.deps), beat, auto=True)
        token = self.fake.herdr / "cos-panel-token"
        token.write_text("")
        with (
            patch("demo.window_tour._items", return_value=[item]),
            self.assertRaisesRegex(ValueError, "token is empty"),
        ):
            _play(active_window(self.resolved(), self.deps), beat, auto=True)
        token.unlink()
        token.symlink_to(self.live / "outside")
        with patch("demo.window_tour._items", return_value=[item]), self.assertRaisesRegex(ValueError, "follow a link"):
            _play(active_window(self.resolved(), self.deps), beat, auto=True)

    def test_clock_cue_cycles_foreground_bus(self):
        self.assertEqual(self.cli("up"), 0)
        beat = parse_beat(
            {
                "version": 1,
                "id": "110-clock",
                "phase": "D4",
                "title": "Clock",
                "see": "Time passes",
                "cue": [{"op": "advance_clock", "seconds": 2}],
                "after": [{"check": "guard_clean"}],
            },
            "110-clock",
        )
        window = active_window(self.resolved(), self.deps)
        _play(window, beat, auto=True)
        self.assertEqual(self.now, SETTLE_QUIET + 2)
        home, hub = self.resolved().place.home, self.resolved().place.hub_dir
        state = home / ".signals/bus/sources/shop.json"
        request = hub / "requests/r-shop.json"
        for path in (state, request):
            path.parent.mkdir(parents=True)
        write_json(state, {"last_run": 300, "next_run": 400, "enabled": True})
        write_json(request, {"when": 200.5, "reviewer_since": ""})
        bus_id = next(tab["id"] for tab in self.fake.spaces[0]["tabs"] if tab["name"] == "bus")
        root = self.base / "code"
        script = root / "core/bin/cos-bus.py"
        script.parent.mkdir(parents=True)
        script.touch()  # the runner records argv, it never executes this path
        window.deps = replace(self.deps, ctx=replace(self.ctx, root=root))
        _advance(window, 60)
        self.assertEqual(read_record(state), {"last_run": 240, "next_run": 340, "enabled": True})
        self.assertEqual(read_record(request), {"when": 140.5, "reviewer_since": ""})
        calls = [(argv[2], json.loads(argv[3])) for argv, *_ in self.fake.calls if argv[:2] == ["herdr-app", "do"]]
        self.assertEqual(calls[-2], ("tab.close", {"confirmed": True, "id": bus_id}))
        self.assertEqual(calls[-1][0], "tab.new")
        self.assertEqual(calls[-1][1]["argv"][1:], [str(script), "run", "--home", str(home)])
        self.assertEqual(self.now, SETTLE_QUIET + 2)
