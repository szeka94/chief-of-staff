"""Validate launches and play across two real, in-memory hub servers."""

from __future__ import annotations

import json
import sys
import unittest
from collections import deque
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "lib"))

from demo.manifest import write_json
from demo.model import TerminalPlace, derive_key
from demo.seed import SeedPaths, materialize
from demo.standin import StandinEnv, parse_launch, prepare_bridge, run_session
from herdr import Snapshot
from hub import Spool
from hubtools import Hub, Server

SESSION = "a0000000-0000-4000-8000-000000000001"


class Wire:
    def __init__(self, hub):
        self.lines = deque()
        self.out = Mock(write=self.lines.append)
        self.server = Server(hub, out=self.out)

    def readline(self):
        return self.lines.popleft() if self.lines else ""

    def write(self, line):
        reply = self.server.handle(json.loads(line))
        if reply is not None:
            self.server.write(reply)
        return len(line)

    def flush(self):
        pass


class StandinTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.demo = base / "demo"
        self.demo.mkdir()
        self.root = base / "code"
        self.home = self.demo / "home"
        self.shop = self.home / "initiatives/shop"
        self.work = self.demo / "work/shop"
        self.plays = self.root / "core/demo/plays"
        self.plays.mkdir(parents=True)
        (self.plays / "sample.json").write_bytes((CORE / "demo/plays/sample.json").read_bytes())
        key = derive_key(self.demo)
        self.hub = base / f"cos-hub-{key}"
        self.hub.mkdir()
        self.env = {
            "COS_DEMO_DIR": str(self.demo),
            "HC_SESSION": f"cos-{key}",
            "HERDR_APP_HOME": str(self.demo / ".herdr"),
            "COS_HUB_DIR": str(self.hub),
            "XDG_RUNTIME_DIR": str(base),
            "COS_HARNESS": "pi",
            "CLAUDE_CODE_SESSION_ID": "shop",
        }
        materialize(SeedPaths(CORE.parent, self.demo), key)
        write_json(self.demo / ".cos-demo", {"version": 1, "dir": str(self.demo), "key": key})
        self.manager = TerminalPlace("t1", "👑 manager", "manager", self.home)
        self.im = TerminalPlace("t2", "shop", "manager", self.work)

    def play(self, role, triggers=(), *, bridge="claude"):
        write_json(
            self.plays / f"{role}.json",
            {
                "version": 1,
                "role": role,
                "bridge": bridge,
                "rules": [
                    {"id": f"rule-{index}", "when": when, "do": steps} for index, (when, steps) in enumerate(triggers)
                ],
            },
        )

    def config(self, home, *flags, **server):
        return {
            "mcpServers": {
                "cos": {
                    "command": "python3",
                    "args": [
                        str(self.root / "core/bin/cos-mcp.py"),
                        "--home",
                        str(home),
                        "--channel",
                        *flags,
                    ],
                    **server,
                }
            }
        }

    def launch(self, terminal, config, *args, **env):
        argv = ["--mcp-config=" + json.dumps(config), *args]
        return parse_launch(
            argv, {**self.env, "HC_TERMINAL_ID": terminal.terminal, **env}, self.demo, self.root, place_info=terminal
        )

    def test_roles_and_launch_args(self):
        self.play("manager")
        self.play("agent.shop.review", bridge="pi")
        self.play("agent.shop.gate")
        self.play("specialist.shop.flyer")
        self.assertEqual(self.launch(self.manager, self.config(self.home)).spec.role, "manager")
        self.assertEqual(self.launch(self.im, self.config(self.shop)).spec.role, "im.shop")
        review = TerminalPlace("t3", "other", "review", self.work)
        gate = TerminalPlace("t4", "shop", "gate", self.work)
        plan = self.launch(
            review,
            self.config(self.home, "--agent"),
            f"--session-id={SESSION}",
            "--add-dir",
            str(self.work),
            "--agent=shop",
            "--",
            "Work for shop",
        )
        self.assertEqual(plan.spec.role, "agent.shop.review")
        self.assertEqual(plan.first, "Work for shop")
        self.assertNotIn("CLAUDE_CODE_SESSION_ID", plan.env)
        self.assertEqual(plan.env["COS_HARNESS"], "pi")
        prepare_bridge(plan)
        self.assertEqual((self.hub / "sessions/t3").read_text(), SESSION + "\n")
        config, settings = self.work / "mcp.json", self.work / "settings.json"
        write_json(config, self.config(self.home, "--agent", "--opened-by=t1"))
        write_json(settings, {"env": {"COS_SPECIALIST": "flyer", "COS_HUB_DIR": str(self.home)}})
        worker = self.launch(gate, self.config(self.home, "--agent", "--initiative=shop"))
        self.assertEqual(worker.spec.role, "agent.shop.gate")
        self.assertNotIn("COS_HARNESS", worker.env)
        self.assertEqual(worker.env["CLAUDE_CODE_SESSION_ID"], worker.session)
        specialist = parse_launch(
            ["--mcp-config", "mcp.json", "--settings", "settings.json"],
            {**self.env, "HC_TERMINAL_ID": "t4"},
            self.demo,
            self.root,
            place_info=gate,
        )
        self.assertEqual(specialist.spec.role, "specialist.shop.flyer")
        self.assertEqual(specialist.hub_dir, self.hub)
        self.assertEqual(specialist.env["COS_HUB_DIR"], str(self.hub))

    def test_refuses_foreign_homes_commands_and_places(self):
        for config, complaint in (
            ({"mcpServers": {}}, "cos stdio"),
            (self.config(self.shop, command="other"), "cos stdio"),
            (self.config(self.shop, args=[str(self.demo / "cos-mcp.py")]), "framework's cos-mcp"),
            (self.config(self.demo.parent / "outside"), "leaves the demo"),
            (self.config(self.shop, "--bogus"), "known arguments"),
            (self.config(self.shop, "--initiative"), "invalid cos server arguments"),
            (self.config(self.shop, env={"COS_HUB_DIR": str(self.home)}), "differs from"),
            (self.config(self.home), "no play for manager"),
            (self.config(self.demo / "home/work"), "demo manager home"),
        ):
            with self.subTest(config=config), self.assertRaisesRegex(ValueError, complaint):
                self.launch(self.im, config)
        with self.assertRaisesRegex(ValueError, "does not carry the demo place"):
            self.launch(self.im, self.config(self.shop), HC_SESSION="default")
        with self.assertRaisesRegex(ValueError, "unknown argument"):
            self.launch(self.im, self.config(self.shop), "--unknown")
        with self.assertRaisesRegex(ValueError, "no demo terminal metadata"):
            parse_launch([], self.env, self.demo, self.root)

    def wire(self, plan, herdr):
        address = plan.place_info.terminal
        hub = Hub.session(plan.home, False, channel=True, herdr=herdr, spool=Spool(self.hub), now=lambda: 2000000000)
        hub.me = hub.dispatch.me = address
        hub.claude_session = plan.session
        hub.register()
        return Wire(hub)

    def herdr(self):
        spaces, live, labels = [], {}, {}
        for place in (self.manager, self.im):
            terminal = {"terminal": place.terminal, "app": "claude-code", "status": "idle"}
            spaces.append({"name": place.space, "tabs": [{"name": place.tab, "terminals": [terminal]}]})
            live[place.terminal] = {"cwd": str(place.folder), "agent": "claude-code"}
        herdr = Mock()
        herdr.snapshot.return_value = Snapshot(spaces, live)
        herdr.label.side_effect = labels.__setitem__
        herdr.labeled.return_value = labels
        return herdr

    def test_message_push_reply_and_resume_on_real_wire(self):
        self.play(
            "manager",
            [
                (
                    {"input": "first"},
                    [
                        {"call": {"name": "send", "arguments": {"to": "shop", "body": "Ping shop", "kind": "fyi"}}},
                        {"expect": {"contains": "its hub pushes it in", "is_error": False}},
                    ],
                )
            ],
        )
        self.play(
            "im.shop",
            [
                ({"input": "first"}, [{"say": "Ready for shop."}]),
                (
                    {"input": "push", "sender": "t1", "kind": "fyi", "text": "^Ping"},
                    [
                        {"call": {"name": "send", "arguments": {"to": "manager", "kind": "fyi", "body": "Pong shop"}}},
                    ],
                ),
            ],
        )
        manager = self.launch(self.manager, self.config(self.home), "begin")
        im = self.launch(
            self.im,
            self.config(self.shop),
            f"--session-id={SESSION}",
            "--dangerously-load-development-channels=server:cos",
            "Ready",
        )
        herdr = self.herdr()
        manager_wire, im_wire = self.wire(manager, herdr), self.wire(im, herdr)
        screen, waiting = StringIO(), [True]
        prepare_bridge(im)
        self.assertEqual(len(list((self.demo / "os-home/.claude/projects").glob("*/*.jsonl"))), 1)

        def breathe(_):
            if waiting.pop():
                im_wire.server.hub.dispatch.run_once()

        deps = StandinEnv(lambda: 2, breathe, screen, Mock(), Mock(side_effect=["\n", None]))
        waiting_for_reply = [True]

        def hear_reply():
            if not waiting_for_reply:
                return None
            waiting_for_reply.pop()
            self.assertEqual(run_session(im, (im_wire, im_wire), deps), 0)
            manager_wire.server.hub.dispatch.run_once()
            return ""

        manager_deps = StandinEnv(lambda: 2, Mock(), screen, Mock(), hear_reply)
        self.assertEqual(run_session(manager, (manager_wire, manager_wire), manager_deps), 0)
        self.assertIn("Pong shop", (self.demo / "log/manager.jsonl").read_text())
        self.assertIn("Loading development channels", screen.getvalue())
        self.assertIn("Ready for shop.", screen.getvalue())
        resumed = self.launch(self.im, self.config(self.shop), f"--resume={SESSION}", "-p", "Ready")
        prepare_bridge(resumed)
        self.assertEqual(run_session(resumed, (im_wire, im_wire), deps), 0)
        self.assertEqual(screen.getvalue().count("Ready for shop."), 1)
        self.assertIn(f"resumed {SESSION}", screen.getvalue())
        log = (self.demo / "log/im.shop.jsonl").read_text()
        self.assertIn('"type": "push"', log)
        self.assertIn('"tool": "send"', log)
        self.assertIn("Ping shop", log)

    def test_policy_check_keeps_denial_in_demo_hub(self):
        self.play(
            "agent.shop.review",
            [
                (
                    {"input": "first"},
                    [
                        {"gate_check": {"tool": "bash", "input": {"command": "printf shop"}, "capture_denial": "den"}},
                    ],
                )
            ],
        )
        review = TerminalPlace("t3", "shop", "review", self.work)
        worker = self.launch(review, self.config(self.home, "--agent"), "-p", "begin")
        wire = self.wire(worker, self.herdr())
        deps = StandinEnv(lambda: 2, Mock(), StringIO(), Mock(), Mock())
        run_session(worker, (wire, wire), deps)
        self.assertEqual(len(list((self.hub / "denials").glob("*.json"))), 1)
        self.assertIn('"decision": "deny"', (self.demo / "log/agent.shop.review.jsonl").read_text())
