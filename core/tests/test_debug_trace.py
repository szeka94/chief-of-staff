"""The debug trace: what a hook writes, what it never writes, the switch, the wiring and `cos logs`."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
import unittest
from argparse import ArgumentParser
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "lib"))

import debug_trace
from commands import logs

_spec = importlib.util.spec_from_file_location("cos_trace_cli", CORE / "bin" / "cos-trace.py")
assert _spec and _spec.loader
cli = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cli)


class Titles(unittest.TestCase):
    def test_spinner_is_quiet_but_identity_and_progress_survive(self):
        titles = debug_trace._Titles()
        event = {"term": "t1", "ev": "hc.title", "title": "⠋ build"}
        self.assertTrue(titles.keep(event))
        self.assertFalse(titles.keep(dict(event, title="⠙ build")))
        self.assertTrue(titles.keep(dict(event, term="t2")))
        self.assertTrue(titles.keep(dict(event, title="⠙ test")))
        self.assertTrue(titles.keep(dict(event, ev="hc.removed")))
        self.assertTrue(titles.keep(dict(event, title="⠹ test")))
        self.assertEqual(titles.skipped, 1)


class TraceCase(unittest.TestCase):
    def setUp(self) -> None:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)
        self.home = self.tmp / "home"
        self.home.mkdir()
        env = {"COS_TRACE_DIR": str(self.tmp / "trace"), "COS_TRACE": "1", "HC_TERMINAL_ID": ""}
        patcher = patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        labels = patch.object(debug_trace, "_labels", return_value={"cos.role": "agent", "cos.initiative": "shop"})
        labels.start()
        self.addCleanup(labels.stop)
        follower = patch.object(debug_trace, "start_follower")
        follower.start()
        self.addCleanup(follower.stop)
        os.environ["HC_TERMINAL_ID"] = "t7"

    def hook(self, payload: dict, role: str = "manager") -> None:
        debug_trace.run_hook(json.dumps(payload), role, None)

    def lines(self, kind: str = "agents") -> list[dict]:
        path = debug_trace.day_file(kind)
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


@unittest.skipUnless(shutil.which("node"), "needs node")
class PiExtensionTests(TraceCase):
    """core/pi/cos-trace.ts: a pi session's events reach the trace, short and redacted."""

    def test_calls_results_and_refusals(self) -> None:
        (self.tmp / "bin").mkdir()
        hc = self.tmp / "bin" / "hc"
        labels = json.dumps({"labels": {"cos.role": "agent", "cos.initiative": "shop"}})
        hc.write_text(f"#!/bin/sh\necho '{labels}'\n", encoding="utf-8")
        hc.chmod(0o755)
        script = """
            const { default: load } = await import(process.argv[1]);
            const on = {};
            load({ on: (name, run) => { on[name] = run; } });
            const ctx = { cwd: "/srv/shop", model: { id: "acme/coder" },
              sessionManager: { getSessionId: () => "s-shop", getSessionFile: () => "/srv/s-shop.jsonl" } };
            const call = (id, toolName, args) => on.tool_execution_start({ toolCallId: id, toolName, args }, ctx);
            const end = (id, toolName, text, isError) => on.tool_execution_end(
              { toolCallId: id, toolName, isError, result: { content: [{ type: "text", text }] } }, ctx);
            call("c1", "bash", { command: "API_TOKEN=s3cr3t npm test" });
            end("c1", "bash", "the private output", false);
            call("c2", "edit", { path: "a.py", oldText: "private before", newText: "private after" });
            end("c2", "edit", "Blocked by policy (shop, agent)", true);
            on.session_shutdown({ reason: "quit" }, ctx);
        """
        # The shell's background children are ours to wait for: node exits only once they have.
        env = {**os.environ, "PATH": f"{self.tmp / 'bin'}{os.pathsep}{os.environ['PATH']}", "COS_ROLE": "agent"}
        subprocess.run(
            ["node", "--input-type=module", "-e", script, str(CORE / "pi" / "cos-trace.ts")],
            check=True, capture_output=True, env=env, timeout=30,
        )  # fmt: skip
        until = time.monotonic() + 20
        while len(self.lines()) < 5 and time.monotonic() < until:
            time.sleep(0.05)
        rows = {(row["ev"], row.get("id", "")): row for row in self.lines()}
        self.assertEqual(
            set(rows),
            {("tool.pre", "c1"), ("tool.ok", "c1"), ("tool.pre", "c2"), ("tool.fail", "c2"), ("session.end", "")},
        )
        ran, refused = rows["tool.pre", "c1"], rows["tool.fail", "c2"]
        self.assertEqual((ran["tool"], ran["who"], ran["sid"], ran["term"]), ("Bash", "agent:shop", "s-shop", "t7"))
        self.assertIn("npm test", ran["in"]["command"])
        self.assertEqual(rows["tool.ok", "c1"]["out"], {"stdout": len("the private output")})
        self.assertIn("Blocked by policy", refused["err"])
        whole = debug_trace.day_file("agents").read_text(encoding="utf-8")
        for private in ("s3cr3t", "private"):
            self.assertNotIn(private, whole)


class RedactTests(unittest.TestCase):
    def test_credentials_and_env_values_go(self) -> None:
        text = (
            "API_TOKEN=s3cr3t curl -H 'Authorization: Bearer abcdefgh12345678' https://ann:pw@shop.example/x?key=1 "
            "--password hunter2 ghp_" + "a" * 30 + " sk-" + "b" * 20
        )
        out = debug_trace.redact(text, 1000)
        for secret in ("s3cr3t", "abcdefgh12345678", "ann:pw", "hunter2", "a" * 30, "b" * 20, "key=1"):
            self.assertNotIn(secret, out)
        self.assertIn("API_TOKEN=<v>", out)

    def test_ordinary_words_stay(self) -> None:
        for text in (
            "git log 0123456789abcdef0123456789abcdef01234567",
            "feature/a-very-long-branch-name-for-the-shop",
            "/home/ann/projects/shop/core/lib/very/deep/path/file.py",
        ):
            self.assertEqual(debug_trace.redact(text, 1000), text)

    def test_long_values_are_cut(self) -> None:
        self.assertLessEqual(len(debug_trace.redact("x " * 500, 50)), 50)


class HookTests(TraceCase):
    def test_tool_call_keeps_shape_not_content(self) -> None:
        self.hook(
            {
                "hook_event_name": "PreToolUse",
                "session_id": "s1",
                "tool_name": "Write",
                "tool_use_id": "u1",
                "tool_input": {"file_path": "/shop/a.md", "content": "private text", "password": "pw"},
            }
        )
        self.hook(
            {
                "hook_event_name": "PostToolUse",
                "session_id": "s1",
                "tool_name": "Write",
                "tool_use_id": "u1",
                "tool_response": {"stdout": "x" * 10, "stderr": ""},
            }
        )
        pre, post = self.lines()
        self.assertEqual((pre["ev"], pre["tool"], pre["id"], pre["term"]), ("tool.pre", "Write", "u1", "t7"))
        self.assertEqual(pre["in"], {"file_path": "/shop/a.md", "content": {"len": 12}, "password": "<redacted>"})
        self.assertEqual(post["out"], {"stdout": 10, "stderr": 0})
        self.assertNotIn("private", json.dumps(self.lines()))

    def test_owner_prompt_is_a_length_and_hub_message_a_head(self) -> None:
        self.hook({"hook_event_name": "UserPromptSubmit", "session_id": "s1", "prompt": "my own words"})
        self.hook(
            {
                "hook_event_name": "UserPromptSubmit",
                "session_id": "s1",
                "prompt": "[cos hub] from im:shop (report)\nthe body",
            }
        )
        own, hub = self.lines()
        self.assertEqual(own["len"], 12)
        self.assertNotIn("hub", own)
        self.assertEqual(hub["hub"], "[cos hub] from im:shop (report)")

    def test_identity_comes_from_the_terminal_labels(self) -> None:
        self.hook({"hook_event_name": "SessionStart", "session_id": "s2", "source": "startup"}, role="")
        self.assertEqual(self.lines()[0]["who"], "agent:shop")

    def test_switch_off_writes_nothing(self) -> None:
        os.environ["COS_TRACE"] = "0"
        self.hook({"hook_event_name": "Stop", "session_id": "s1"})
        self.assertEqual(self.lines(), [])

    def test_manager_toml_is_the_switch(self) -> None:
        del os.environ["COS_TRACE"]
        (self.home / "manager.toml").write_text("[debug]\ntrace = true  # on\n")
        self.assertTrue(debug_trace.enabled(self.home))
        (self.home / "manager.toml").write_text("[hub]\ntrace = true\n")
        self.assertFalse(debug_trace.enabled(self.home))

    def test_the_switch_is_the_homes_not_the_checkouts(self) -> None:
        # A home beside its code (core/ a link to the checkout): the checkout's manager.toml is
        # not the one the owner turned the trace on in.
        del os.environ["COS_TRACE"]
        os.environ.pop("MANAGER_HOME", None)
        (self.home / "manager.toml").write_text("[debug]\ntrace = true\n")
        with patch.object(debug_trace, "ROOT", self.tmp / "checkout"):
            self.hook({"hook_event_name": "Stop", "session_id": "s1"})
            self.assertEqual(self.lines(), [])
            debug_trace.run_hook(json.dumps({"hook_event_name": "Stop", "session_id": "s1"}), "manager", None,
                                 switch=self.home)
            self.assertEqual(len(self.lines()), 1)
            with patch.dict(os.environ, {"MANAGER_HOME": str(self.home)}):
                self.hook({"hook_event_name": "Stop", "session_id": "s1"})
            self.assertEqual(len(self.lines()), 2)

    def test_an_initiative_manager_reads_its_parents_switch(self) -> None:
        del os.environ["COS_TRACE"]
        (self.home / "manager.toml").write_text("[debug]\ntrace = true\n")
        shop = self.home / "initiatives" / "shop"
        shop.mkdir(parents=True)
        (shop / "manager.toml").write_text(f'[instance]\nkind = "initiative"\nparent = "{self.home}"\n')
        self.assertEqual(debug_trace.switch_home(shop), self.home)
        debug_trace.run_hook(json.dumps({"hook_event_name": "Stop", "session_id": "s1"}), "initiative-manager", shop)
        self.assertEqual(len(self.lines()), 1)

    def test_the_script_called_through_a_homes_core_link_reads_that_home(self) -> None:
        home = self.tmp / "split"
        home.mkdir()
        (home / "core").symlink_to(CORE)
        (home / "manager.toml").write_text("[debug]\ntrace = true\n")
        env = {k: v for k, v in os.environ.items() if k not in ("COS_TRACE", "MANAGER_HOME")}
        script = home / "core" / "bin" / "cos-trace.py"
        said = subprocess.run([sys.executable, str(script), "status"], env=env, capture_output=True, text=True,
                              check=True).stdout
        self.assertTrue(said.startswith(f"trace: on (COS_TRACE, else {home}/manager.toml"), said)
        (home / "manager.toml").write_text("[debug]\ntrace = false\n")
        said = subprocess.run([sys.executable, str(script), "status"], env=env, capture_output=True, text=True,
                              check=True).stdout
        self.assertTrue(said.startswith("trace: off"), said)

    def test_a_broken_payload_is_noted_not_raised(self) -> None:
        debug_trace.run_hook("not json", "manager", None)
        self.assertIn("JSONDecodeError", (self.tmp / "trace" / "trace-errors.log").read_text())


class HerdrTests(TraceCase):
    def test_events_are_short_and_noise_dropped(self) -> None:
        created = {
            "method": "event",
            "params": {
                "type": "created",
                "terminal": "t9",
                "seq": 1,
                "data": {
                    "argv": ["sh", "-c", "TOKEN=x run"],
                    "state": "live",
                    "cwd": "/shop",
                    "labels": {"cos.role": "agent", "k": "v"},
                },
            },
        }
        rec = debug_trace.herdr_record(created)
        assert rec is not None
        self.assertEqual((rec["cmd"], rec["labels"]), ("sh -c", {"cos.role": "agent"}))
        self.assertNotIn("TOKEN", json.dumps(rec))
        self.assertIsNone(debug_trace.herdr_record({"method": "heartbeat", "params": 1}))
        self.assertIsNone(debug_trace.herdr_record({"method": "event", "params": {"type": "size", "data": {}}}))


class WireTests(TraceCase):
    def test_wire_is_idempotent_keeps_the_rest_and_backs_up(self) -> None:
        settings = self.home / ".claude" / "settings.json"
        settings.parent.mkdir()
        before = {
            "agent": "manager",
            "permissions": {"allow": ["Read"]},
            "hooks": {"SessionStart": [{"matcher": "compact", "hooks": [{"type": "command", "command": "echo"}]}]},
        }
        settings.write_text(json.dumps(before))
        with patch("sys.stdout", StringIO()):
            self.assertEqual(cli.wire(self.home, check=True, remove=False, user=False), 1)
            cli.wire(self.home, check=False, remove=False, user=False)
            self.assertEqual(cli.wire(self.home, check=True, remove=False, user=False), 0)
        after = json.loads(settings.read_text())
        self.assertEqual(after["permissions"], before["permissions"])
        self.assertEqual(len(after["hooks"]["SessionStart"]), 2)
        self.assertEqual(set(after["hooks"]), set(cli.EVENTS))
        self.assertEqual(json.loads((settings.parent / "settings.json.bak-debug").read_text()), before)
        with patch("sys.stdout", StringIO()):
            cli.wire(self.home, check=False, remove=True, user=False)
        self.assertEqual(json.loads(settings.read_text()), before)

    def test_templates_carry_the_hooks(self) -> None:
        for name in ("settings.json", "initiative-settings.json"):
            data = json.loads((CORE / "templates" / name).read_text())
            self.assertFalse(cli._merge(data, "x", remove=False), name)


class LogsCommandTests(TraceCase):
    def test_filters_and_durations(self) -> None:
        self.hook(
            {
                "hook_event_name": "PreToolUse",
                "session_id": "s1",
                "tool_name": "Bash",
                "tool_use_id": "u1",
                "tool_input": {"command": "ls"},
            }
        )
        self.hook(
            {
                "hook_event_name": "PostToolUseFailure",
                "session_id": "s1",
                "tool_name": "Bash",
                "tool_use_id": "u1",
                "error": "exit 2",
            }
        )
        self.hook(
            {
                "hook_event_name": "PreToolUse",
                "session_id": "s1",
                "tool_name": "Read",
                "tool_use_id": "u2",
                "tool_input": {"file_path": "/shop/a"},
            }
        )
        parser = ArgumentParser()
        logs.arguments(parser)
        out = StringIO()
        logs.run(parser.parse_args(["--errors"]), CORE.parent, self.home, out, err=StringIO())
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertRegex(lines[0], r"agent:shop t7 tool.fail Bash \d+ms exit 2")
        out = StringIO()
        logs.run(parser.parse_args(["--tool", "Read"]), CORE.parent, self.home, out, err=StringIO())
        self.assertIn("/shop/a", out.getvalue())


if __name__ == "__main__":
    unittest.main()
