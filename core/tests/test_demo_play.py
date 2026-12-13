"""Exercise rules and durable cursors without a terminal or a model."""

from __future__ import annotations

import json
import sys
import unittest
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from demo.mcp_client import McpClient, ToolReply
from demo.model import CueFile, parse_play
from demo.play import PlayDeps, PlayRunner, load_or_create_cursor, write_cue

SESSION = "a0000000-0000-4000-8000-000000000001"


def rule(id_, input_, steps, **match):
    return {"id": id_, "when": {"input": input_, **match}, "do": steps}


class PlayTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.demo = Path(temp.name) / "demo"
        self.demo.mkdir()
        self.log = self.demo / "log.jsonl"
        self.reader, self.writer = StringIO(), StringIO()
        self.client = McpClient(self.reader, self.writer, self.log, lambda: 5.0)
        self.screen, self.waits, self.commands, self.gate = [], [], [], []
        self.deps = PlayDeps(self.demo, self.screen.append, self.waits.append, self.run_command, self.check_gate)

    def check_gate(self, call):
        self.gate.append(call)
        return {"decision": "deny", "denial": "d-shop"}

    def run_command(self, argv, directory):
        self.commands.append((argv, directory))
        return ToolReply("ref: r-81ab02")

    def make(self, rules):
        self.spec = parse_play({"version": 1, "role": "im.shop", "bridge": "claude", "rules": rules})
        return PlayRunner(self.spec, load_or_create_cursor(self.demo, SESSION, self.spec), self.client, self.deps)

    def wire(self, *rows):
        self.reader.seek(0)
        self.reader.truncate()
        for row in rows:
            self.reader.write(json.dumps(row) + "\n")
        self.reader.seek(0)

    def test_first_call_capture_and_resume(self):
        play = self.make(
            [
                rule(
                    "first",
                    "first",
                    [
                        {"think": 1.5},
                        {"call": {"name": "status", "capture": {"req": "(r-[0-9a-f]+)"}}},
                        {"expect": {"contains": "r-81ab02", "is_error": False}},
                        {"write": {"path": "work/shop/result", "text": {"$ref": "req"}}},
                        {"say": {"$ref": "req"}},
                    ],
                    text="^Check",
                ),
                rule("notify", "typed", [{"notify": {"method": "notice", "params": {"reqs": [{"$ref": "req"}]}}}]),
            ]
        )
        self.wire({"id": 1, "result": {"content": [{"type": "text", "text": "ref: r-81ab02"}]}})
        self.assertTrue(play.step_first("Check shop"))
        self.assertEqual((self.demo / "work/shop/result").read_text(), "r-81ab02")
        self.assertEqual(self.waits, [1.5])
        self.assertIn("r-81ab02\n", self.screen)
        self.assertIn("state=working", self.screen[0])
        self.assertIn("state=idle", self.screen[-1])
        cursor = load_or_create_cursor(self.demo, SESSION, self.spec, resume=True)
        resumed = PlayRunner(self.spec, cursor, self.client, self.deps)
        self.assertFalse(resumed.step_first("Check shop"))
        self.assertFalse(resumed.step_input(typed="\n"))
        self.assertTrue(resumed.step_input(typed="ready"))
        self.assertIn('"reqs": ["r-81ab02"]', self.writer.getvalue())
        with self.assertRaisesRegex(ValueError, "already exists"):
            load_or_create_cursor(self.demo, SESSION, self.spec)

    def test_cues_push_timer_and_gate(self):
        play = self.make(
            [
                rule("ping", "push", [{"say": "Ping shop"}], kind="fyi", sender="t1", label="shop", text="^Ping"),
                rule(
                    "gate",
                    "cue",
                    [
                        {"gate_check": {"tool": "bash", "input": {"command": "printf shop"}, "capture_denial": "den"}},
                        {"expect": {"contains": "d-shop", "is_error": True}},
                        {"run": {"argv": ["cos", "status"], "capture": {"status": "(r-[0-9a-f]+)"}}},
                    ],
                    name="check",
                ),
                rule("timer", "timer", [{"ignore": True}], name="wait"),
            ]
        )
        push = {
            "method": "notifications/claude/channel",
            "params": {
                "content": "Ping shop",
                "meta": {"kind": "fyi", "sender": "t1", "label": "shop"},
            },
        }
        self.wire(push, {**push, "params": {"content": "Ping shop"}}, {"method": "notifications/tools/list_changed"})
        self.assertEqual(play.step_pushes(), 1)
        self.assertIn("Ping shop\n", self.screen)
        cue = CueFile("0001-check", "im.shop", "check", "020-message", 4)
        path = write_cue(self.demo, cue)
        self.assertEqual(play.step_cues(), 1)
        self.assertFalse(path.exists())
        self.assertTrue(play.step_input(timer="wait"))
        cursor = load_or_create_cursor(self.demo, SESSION, self.spec, resume=True)
        self.assertEqual(cursor.vars, {"den": "d-shop", "status": "r-81ab02"})
        self.assertEqual(self.gate, [{"tool": "bash", "input": {"command": "printf shop"}}])
        self.assertEqual(self.commands, [(["cos", "status"], self.demo)])
        write_cue(self.demo, cue)
        self.assertEqual(PlayRunner(self.spec, cursor, self.client, self.deps).step_cues(), 0)
        self.assertFalse(path.exists())
        self.assertIn('"type": "cue_done"', self.log.read_text())

    def test_failed_cue_refuses_resume_and_outside_writes(self):
        elsewhere = self.demo.parent / "outside"
        elsewhere.mkdir()
        (self.demo / "linked").symlink_to(elsewhere)
        play = self.make([rule("write", "cue", [{"write": {"path": "linked/shop", "text": "leave"}}])])
        write_cue(self.demo, CueFile("0001-write", "im.shop", "write", "020-message", 4))
        with self.assertRaisesRegex(ValueError, "leaves the demo"):
            play.step_cues()
        self.assertFalse((elsewhere / "shop").exists())
        with self.assertRaisesRegex(ValueError, "interrupted cue"):
            load_or_create_cursor(self.demo, SESSION, self.spec, resume=True)
        self.assertIn("state=error", self.screen[-1])

    def test_rejected_steps(self):
        play = self.make(
            [
                rule("command", "typed", [{"run": {"argv": ["other"]}}], text="^command$"),
                rule("expect", "typed", [{"expect": {"contains": "shop"}}], text="^expect$"),
                rule("reference", "typed", [{"write": {"path": "shop", "text": {"$ref": "missing"}}}], text="^ref$"),
            ]
        )
        for typed, error in [
            ("command", "not allowed"),
            ("expect", "expected result"),
            ("ref", "missing play variable"),
        ]:
            with self.subTest(typed=typed), self.assertRaisesRegex(ValueError, error):
                play.step_input(typed=typed)

    def test_rejects_malformed_plays(self):
        for bad in (
            rule("shop", "other", [{"ignore": True}]),
            rule("shop", "first", [], text="["),
            rule("shop", "push", []),
            rule("shop", "push", [{"ignore": False}]),
            rule("shop", "push", [{"ignore": True, "say": "shop"}]),
            rule("shop", "first", [{"think": -1}]),
            rule("shop", "first", [{"say": {"$ref": "req", "other": "shop"}}]),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_play({"version": 1, "role": "im.shop", "bridge": "claude", "rules": [bad]})
