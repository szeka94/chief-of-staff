from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

CODE = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("agent_read_mcp", CODE / "core/bin/cos-mcp.py")
mcp = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mcp)

from herdr import Snapshot  # noqa: E402

SESSION = "01234567-1111-2222-3333-444444444444"
OTHER = "12345678-1111-2222-3333-444444444444"
DENIAL = "d-0123456789abcdef0123456789abcdef"
CWD = "/work/acme/shop"


class Window:
    def __init__(self):
        self.app, self.status, self.session = "claude-code", "idle", SESSION
        self.reads = []
        self.screen = ""

    def available(self):
        return True

    def labeled(self):
        return {"worker": {"cos.role": "agent", "cos.initiative": "shop", "cos.session": self.session},
                "buyer": {"cos.role": "initiative-manager", "cos.initiative": "shop"},
                "writer": {"cos.role": "initiative-manager", "cos.initiative": "blog"},
                "boss": {"cos.role": "manager"}}

    def snapshot(self):
        live = {id: {"agent": self.app, "cwd": CWD} for id in self.labeled()}
        tabs = [{"id": id, "name": id, "terminals": [
            {"terminal": id, "app": self.app, "status": self.status}]} for id in live]
        return Snapshot([{"name": "shop", "tabs": tabs}], live)

    def read(self, id, lines):
        self.reads.append((id, lines))
        return self.screen


class AgentReadTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.user = Path(tmp.name)
        self.manager = self.user / "manager"
        self.manager.mkdir()
        self.window = Window()
        self.spool = mcp.hub.Spool(self.user / "hub")
        self.hub = mcp.Hub(self.manager, herdr=self.window, role=mcp.MANAGER, spool=self.spool)
        patch_home = patch.object(Path, "home", return_value=self.user)
        patch_home.start()
        self.addCleanup(patch_home.stop)

    def write(self, path, rows):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        return path

    def claude(self, rows):
        return self.write(self.user / ".claude/projects/-work-acme-shop" / (SESSION + ".jsonl"), rows)

    @staticmethod
    def message(role, content, **fields):
        return {"type": role, "sessionId": SESSION, "cwd": CWD,
                "message": {"role": role, "content": content}, **fields}

    def test_claude_clean_turns_transcript_and_raw(self):
        self.claude([
            self.message("user", "Old question"),
            self.message("assistant", [{"type": "text", "text": "Old answer"}]),
            self.message("user", "private setup", isMeta=True),
            self.message("user", "<local-command-stdout>private output</local-command-stdout>"),
            self.message("user", '[cos hub] permission from shop\n{"input":{"command":"private command"}}'),
            self.message("user", '<channel source="cos" kind="permission">private details</channel>'),
            self.message("user", "New question"),
            self.message("assistant", [
                {"type": "thinking", "thinking": "hidden thoughts"},
                {"type": "text", "text": "Checking now"},
                {"type": "tool_use", "id": "tool_1", "name": "Bash", "input": {"command": "private args"}},
            ]),
            self.message("user", [{"type": "tool_result", "tool_use_id": "tool_1", "is_error": True,
                                   "content": "The user rejected this tool use. private details"},
                                  {"type": "tool_result", "content": "raw output"}]),
            self.message("assistant", [{"type": "text", "text": "<system-reminder>private prompt</system-reminder>"
                                      "\x1b[31mFinished.\x1b[0m"}]),
            self.message("assistant", "another agent", isSidechain=True, sessionId=OTHER),
        ])
        out = self.hub.call("read_agent", {"id": "worker", "turns": 1})
        self.assertEqual(out, "worker · Claude Code · idle · session record\n\nUser: New question\n"
                              "Assistant: Checking now\nTool: Bash\nDenied: Bash — permission\nAssistant: Finished.")
        transcript = self.hub.read_agent("worker", mode="transcript")
        self.assertIn("User: Old question", transcript)
        self.assertNotIn("private", transcript)
        self.assertEqual(self.hub.read_agent("worker", lines=1).splitlines()[-1], "Assistant: Finished.")
        self.assertEqual(self.window.reads, [])
        self.window.screen = "   ╰────╯\n  raw output\n"
        self.assertEqual(self.hub.read_agent("worker", mode="raw", lines=5), self.window.screen.rstrip())
        self.assertEqual(self.window.reads, [("worker", 5)])

    def test_claude_shows_hub_messages_as_their_own_turn_or_mid_turn(self):
        def queued(prompt, kind="channel"):
            return {"type": "attachment", "sessionId": SESSION, "cwd": CWD, "attachment": {
                "type": "queued_command", "prompt": prompt, "commandMode": "prompt",
                "origin": {"kind": kind, "server": "cos"}}}

        channel = {"kind": "channel", "server": "cos"}
        self.claude([
            self.message("user", "Load the startup skill"),
            self.message("assistant", [{"type": "tool_use", "id": "t1", "name": "Read", "input": {}}]),
            queued('<channel source="cos" sender="signals" kind="signals">\nINFO [shop] test: marker-1\n</channel>'),
            queued("typed by the owner", kind="human"),
            self.message("assistant", [{"type": "text", "text": "Started; marker-1 seen."}]),
            self.message("user", '<channel source="cos" sender="t7" kind="task">\nCheck the & shop\n</channel>',
                         isMeta=True, origin=channel),
            self.message("user", '<channel source="other" kind="x">\nnot the hub\n</channel>',
                         isMeta=True, origin={"kind": "channel", "server": "other"}),
            self.message("user", '<channel source="cos" sender="hub" kind="permission">\nprivate command\n'
                         '</channel>', isMeta=True, origin=channel),
            self.message("assistant", [{"type": "text", "text": "On it."}]),
        ])
        transcript = self.hub.read_agent("worker", mode="transcript")
        self.assertEqual(transcript.split("\n\n", 1)[1],
                         "User: Load the startup skill\nTool: Read\n"
                         "Hub (mid-turn): signals · signals\n  INFO [shop] test: marker-1\n"
                         "Assistant: Started; marker-1 seen.\n"
                         "Hub: t7 · task\n  Check the & shop\n"
                         "Hub: hub · permission (details withheld)\nAssistant: On it.")
        # Each push of its own is a turn; the one that came in mid-turn is not.
        self.assertEqual(self.hub.read_agent("worker", turns=1).split("\n\n", 1)[1],
                         "Hub: hub · permission (details withheld)\nAssistant: On it.")
        self.assertIn("Hub (mid-turn)", self.hub.read_agent("worker", turns=3))

    def test_pi_latest_recorded_branch_and_policy_denial(self):
        self.window.app, self.window.status = "pi", "working"
        identity = self.spool.root / "sessions/worker"
        identity.parent.mkdir(parents=True)
        identity.write_text(SESSION + "\n", encoding="utf-8")

        def entry(key, parent, role, content, **extra):
            return {"type": "message", "id": key, "parentId": parent,
                    "message": {"role": role, "content": content, **extra}}

        path = self.user / ".pi/agent/sessions/--work-acme-shop--" / ("2030-03-01T00-00-00-000Z_" + SESSION + ".jsonl")
        self.write(path, [
            {"type": "session", "version": 3, "id": SESSION, "cwd": CWD},
            entry("sys", None, "system", "Private system prompt", sections={"preamble": "Private settings"}),
            entry("a", "sys", "user", [{"type": "text", "text": "Check the shop"}]),
            entry("b", "a", "assistant", [{"type": "text", "text": "abandoned branch"}]),
            entry("c", "a", "assistant", [{"type": "thinking", "thinking": "hidden thoughts"},
                                           {"type": "toolCall", "id": "x", "name": "bash",
                                            "arguments": {"command": "private args"}}]),
            entry("d", "c", "toolResult", [{"type": "text", "text":
                  f"Blocked by policy (shop, agent): `private args`. Denial {DENIAL}. Don't retry."}],
                  isError=True, toolName="bash"),
            entry("e", "d", "assistant", [{"type": "text", "text": "Asked for permission."}]),
            {"type": "custom_message", "id": "f", "parentId": "e", "display": False,
             "customType": "cos-channel", "content": "hidden message"},
            {"type": "custom_message", "id": "g", "parentId": "f", "display": True,
             "customType": "cos-channel", "content": '<channel source="cos" kind="permission">\n'
             '{"tool":"bash","input":{"command":"private command"}}\n</channel>'},
        ])
        out = self.hub.read_agent("worker")
        self.assertEqual(out, "worker · Pi · working · session record\n\nUser: Check the shop\nTool: bash\n"
                              f"Denied: bash — policy ({DENIAL})\nAssistant: Asked for permission.\n"
                              "Hub: permission (details withheld)")
        self.assertNotIn("private command", self.hub.read_agent("worker", mode="transcript"))
        self.assertEqual(self.window.reads, [])
        identity.write_text(OTHER + "\n", encoding="utf-8")
        self.assertIn("session record unavailable", self.hub.read_agent("worker"))

    def test_missing_wrong_and_linked_records_fall_back(self):
        self.window.status = "blocked"
        self.window.screen = ("\x1b[31m╭────────╮\x1b[0m\n│ Claude Code v1.0 │\n"
                              "   Useful message  \n@@ -1,2 +1,2 @@\n-old\n+new\n\n────────\n"
                              '<channel source="cos" kind="permission">\nprivate command\n</channel>\n'
                              " Do you want to proceed?\n ? for shortcuts\n")
        expected = ("worker · Claude Code · blocked (permission) · cleaned screen; session record unavailable\n\n"
                    "Useful message\nDo you want to proceed?")
        path = self.claude([self.message("assistant", "wrong session", sessionId=OTHER)])
        self.assertEqual(self.hub.read_agent("worker"), expected)
        path.unlink()
        unrelated = self.write(path.with_name(OTHER + ".jsonl"), [self.message("assistant", "do not read")])
        self.assertEqual(self.hub.read_agent("worker"), expected)
        path.symlink_to(unrelated)
        self.assertEqual(self.hub.read_agent("worker"), expected)
        self.window.session = "../not-a-uuid"
        self.assertEqual(self.hub.read_agent("worker"), expected)

    def test_claude_rejects_a_same_id_record_from_a_colliding_project(self):
        # Both folders encode to -work-acme-shop. The record must still name the exact folder.
        collision = self.message("assistant", "Wrong project", cwd="/work/acme-shop")
        self.claude([self.message("user", "Injected metadata", isMeta=True), collision])
        self.window.screen = "Visible fallback"
        out = self.hub.read_agent("worker")
        self.assertIn("session record unavailable\n\nVisible fallback", out)
        self.assertNotIn("Wrong project", out)

        # A later message may record a different cwd; the earlier user message still binds it.
        self.claude([self.message("user", "Check the shop"),
                     self.message("assistant", "Checked a subfolder", cwd=CWD + "/docs")])
        out = self.hub.read_agent("worker")
        self.assertIn("session record\n\nUser: Check the shop\nAssistant: Checked a subfolder", out)

    def test_permission_prompt_does_not_replace_a_good_record(self):
        self.claude([self.message("assistant", "Valid record")])
        self.window.status = "blocked"
        self.window.screen = "│ Do you want to make this edit? │\n  private diff"
        self.assertIn("blocked (permission) · session record\n\nAssistant: Valid record",
                      self.hub.read_agent("worker"))
        self.assertEqual(self.window.reads, [("worker", 0)])

    def test_authorize_before_reading_from_any_source(self):
        with patch.object(mcp.agent_read, "transcript") as record:
            for me, expected in [("worker", "only a manager"), ("writer", "outside blog"),
                                 ("", "only a manager")]:
                cli_hub = mcp.Hub(self.manager, herdr=self.window, me=me, spool=self.spool)
                for mode in mcp.agent_read.MODES:
                    with self.assertRaisesRegex(mcp.Refused, expected):
                        cli_hub.read_agent("worker", mode=mode)
            with self.assertRaisesRegex(mcp.Refused, "no live agent"):
                self.hub.read_agent("gone")
            record.assert_not_called()
        self.assertEqual(self.window.reads, [])
        cli_hub = mcp.Hub(self.manager, herdr=self.window, me="buyer", spool=self.spool)
        self.assertIn("session record unavailable", cli_hub.read_agent("worker"))

    def test_cli_dispatch(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), patch.object(mcp, "Herdr", return_value=self.window), patch.dict(
                os.environ, {"MANAGER_HOME": str(self.manager), "HC_TERMINAL_ID": "boss"}, clear=True):
            self.assertEqual(mcp.main(["read", "worker", "--mode", "raw", "--lines", "10"]), 0)
        self.assertEqual(out.getvalue(), "(empty screen)\n")
        self.assertEqual(self.window.reads, [("worker", 10)])
