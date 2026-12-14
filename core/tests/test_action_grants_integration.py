"""Exercise raise, the panel answer, the hook, and the ordinary relay together."""

from __future__ import annotations

import json
import subprocess
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch

import action_grants
import attention
import hub
from hubtools.relay import grant_reply
from test_action_grants import COMMAND, NOW, TOKEN
from test_attention import cli
from test_attention_mod import HARNESS, NODE
from test_cos_mcp import Base, cos_mcp


class ExactActions(Base):
    def setUp(self):
        super().setUp()
        self.queue = attention.queue_dir(self.home)
        self.session = "shop-session"
        self.env = {"CLAUDE_CODE_SESSION_ID": self.session, "HC_TERMINAL_ID": "t3"}
        self.enter_patch(
            patch.dict(
                "os.environ",
                {
                    **self.env,
                    "MANAGER_HOME": str(self.home),
                    "HERDR_APP_HOME": str(self.home / "herdr"),
                },
            )
        )
        self.herdr.spaces[1]["tabs"][1]["argv"] = ["claude"]
        with (self.home / "manager.toml").open("a", encoding="utf-8") as config:
            config.write('\n[attention]\naction_grants = true\nrelay = ["Bash(echo *)"]\n')
        self.worker = self.hub(self.shop, "t3", agent=True, opened_by="t2")
        self.worker.register()
        self.at = self.worker.place._replace(hub_dir=self.spool.root)
        self.token = self.at.herdr_home / attention.TOKEN
        self.token.parent.mkdir(parents=True, exist_ok=True)
        self.token.write_text(TOKEN, encoding="utf-8")
        self.fields = {
            "key": "ship",
            "title": "Run one command",
            "kind": "approve",
            "about": "Shop",
            "decide": "Run this?",
            "options": ["Yes", "No"],
            "approves": "Yes",
            "action": {"command": COMMAND},
        }

    def raise_action(self):
        self.assertIn("shop.ship", self.worker.call("raise", self.fields))
        status, item = self.cli("show", "shop.ship", "--json")
        self.assertEqual(status, 0)
        self.assertEqual(item["action"]["command"], COMMAND)
        return item["action_revision"]

    def enter_patch(self, patcher):
        value = patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def cli(self, *args):
        out = StringIO()
        with (
            redirect_stdout(out),
            patch.object(cli, "hub_parts", return_value=(self.herdr, self.spool)),
            patch.object(cli, "datetime") as clock,
        ):
            clock.now.return_value = NOW
            status = cli.main(list(args))
        return status, json.loads(out.getvalue())

    def answer(self, revision, *, choice="Yes", token=TOKEN):
        return self.cli(
            "answer",
            "shop.ship",
            "--data",
            json.dumps({"choice": choice}),
            "--action-revision",
            revision,
            "--panel-token",
            token,
        )

    def hook(self, *, command=COMMAND, session="shop-session"):
        payload = {
            "hook_event_name": "PermissionRequest",
            "tool_name": "Bash",
            "session_id": session,
            "tool_input": {"command": command},
        }
        return grant_reply(payload, self.at, self.env, herdr=self.herdr, now=lambda: NOW)

    def test_hub_hook_commands(self):
        out = StringIO()
        with redirect_stdout(out):
            self.assertEqual(hub.main(["action-grants-settings", str(self.home)]), 0)
        self.assertIn("PermissionRequest", json.loads(out.getvalue())["hooks"])
        payload = {
            "hook_event_name": "PermissionRequest",
            "tool_name": "Bash",
            "session_id": self.session,
            "tool_input": {"command": COMMAND},
        }
        status, answer = self.answer(self.raise_action())
        self.assertEqual(status, 0, answer)
        with (
            patch("hubtools.relay.Herdr", return_value=self.herdr),
            patch.object(cli, "datetime") as clock,
            patch("sys.stdin", StringIO(json.dumps(payload))),
            redirect_stdout(StringIO()) as out,
        ):
            clock.now.return_value = NOW
            self.assertEqual(cli.main(["action-grants-hook", str(self.home)]), 0)
        self.assertEqual(json.loads(out.getvalue()), action_grants.allow_reply())

    def test_malformed_hook_leaves_the_prompt_alone(self):
        with patch("sys.stdin", StringIO("not JSON")), redirect_stdout(StringIO()) as out:
            self.assertEqual(cli.main(["action-grants-hook", str(self.home)]), 0)
        self.assertEqual(out.getvalue(), "")

    def test_unverified_session_cannot_raise_or_use_an_action(self):
        status, answer = self.answer(self.raise_action())
        self.assertEqual(status, 0, answer)
        self.herdr.labels["t3"]["cos.session"] = "new-session"
        self.assertEqual(self.hook(), {})
        with self.assertRaisesRegex(cos_mcp.Refused, "verified Claude Code session"):
            self.worker.call("raise", self.fields)

    def test_disabling_grants_preserves_the_usual_relay(self):
        status, answer = self.answer(self.raise_action())
        self.assertEqual(status, 0, answer)
        manager = self.home / "manager.toml"
        manager.write_text(
            manager.read_text(encoding="utf-8").replace("action_grants = true", "action_grants = false"),
            encoding="utf-8",
        )
        self.assertEqual(self.hook(), {})
        with self.assertRaisesRegex(cos_mcp.Refused, "not enabled"):
            self.worker.call("raise", self.fields)

    def test_panel_grants_the_exact_call_once(self):
        revision = self.raise_action()
        status, answer = self.answer(revision)
        self.assertEqual(status, 0, answer)
        self.assertIn("Granted:", answer["ok"])
        self.assertEqual(self.hook(command=COMMAND.strip()), {})
        self.assertEqual(self.hook(session="other-session"), {})
        self.assertEqual(self.hook(), action_grants.allow_reply())
        self.assertEqual(self.hook(), {})
        params = {"request_id": "abcde", "tool_name": "Bash", "input_preview": json.dumps({"command": COMMAND})}
        self.assertEqual(self.worker.permission_request(params), "shop.permission-abcde")

    def test_mismatch_and_untrusted_answers(self):
        stale = self.raise_action()
        current = self.raise_action()
        self.assertNotEqual(stale, current)
        status, answer = self.answer(stale)
        self.assertEqual(status, 1)
        self.assertIn("action changed", answer["error"])
        for token, choice in (("wrong", "Yes"), (TOKEN, "No")):
            status, answer = self.answer(current, token=token, choice=choice)
            self.assertEqual(status, 0, answer)
            self.assertIn("No grant", answer["ok"])
            self.assertEqual(self.hook(), {})
            current = self.raise_action()
        self.worker.call("answer", {"id": "shop.ship", "choice": "Yes"})
        self.assertEqual(self.hook(), {})
        self.raise_action()
        attention.respond(
            self.home,
            self.queue,
            "shop.ship",
            {"choice": "Yes"},
            False,
            "dispatcher",
            self.herdr,
            self.spool,
            decided_by="dispatcher",
            panel_token=TOKEN,
        )
        self.assertEqual(self.hook(), {})

    def test_a_file_edit_between_show_and_click_cannot_change_the_command(self):
        revision = self.raise_action()
        item, body = attention.load(self.queue, "shop.ship")
        item["action"]["command"] = "echo blog"
        attention.write(attention.path_of(self.queue, "shop.ship"), item, body)
        status, answer = self.answer(revision)
        self.assertEqual(status, 1)
        self.assertIn("action changed", answer["error"])
        self.assertEqual(self.hook(command="echo blog"), {})

    def test_re_raise_voids_grant(self):
        status, answer = self.answer(self.raise_action())
        self.assertEqual(status, 0, answer)
        self.fields["action"] = {"command": "echo blog"}
        self.worker.call("raise", self.fields)
        self.assertEqual(self.hook(), {})

    def test_unmatched_action_is_refused(self):
        self.fields["action"] = {"command": "printf shop"}
        with self.assertRaisesRegex(cos_mcp.Refused, "no Attention relay rule matches"):
            self.worker.call("raise", self.fields)
        self.assertEqual(attention.items(self.queue), [])


class Panel(unittest.TestCase):
    """Exercise the real panel using the existing Herdr stand-in."""

    def test_exact_command_and_revision_at_submit(self):
        result = subprocess.run(
            [NODE, str(HARNESS), "exact-action"], capture_output=True, text=True, timeout=60, check=False
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertEqual(out["errors"], [])
        args = out["calls"][0]
        self.assertEqual(json.loads(args[3])["choice"], "Yes")
        self.assertEqual(args[4:], ["--action-revision", "version-two", "--panel-token", "tok"])
