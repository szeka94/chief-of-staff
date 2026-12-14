"""Specialist check and grant paths where the policy engine meets the CLI."""

from __future__ import annotations

import datetime as dt
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_specialists_class_policy import write_json, write_specialist

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import policy
from specialists import class_policy, store
from specialists.manifest import ClassPolicy, McpSlot

CORE = Path(__file__).resolve().parents[1]
NOW = dt.datetime(2030, 1, 2, tzinfo=dt.timezone.utc)
SERVERS = ("cos", "notes", "notes-shop", "notes-blog")


def bash(command):
    return {"tool": "bash", "input": {"command": command}}


class SpecialistTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home, self.user, self.hub, self.herdr = (self.root / name for name in ("home", "user", "hub", "herdr"))
        for path in (self.home, self.user, self.hub, self.herdr):
            path.mkdir()
        self.file = self.home / "policies" / "shop.json"
        write_json(self.file, {"version": 1, "agent": {"allow": ["Bash"]}})
        write_json(self.file.with_name("defaults.json"), {"version": 1, "agent": {"allow": ["Bash"]}})
        write_json(self.home / ".mcp.json", {"mcpServers": {name: {} for name in SERVERS}})
        self.slots = {"notes": McpSlot(False, "all", ())}
        self.bindings = {"notes": "notes-shop"}
        self.rules = ClassPolicy(1, ("Bash(printf *)", "Bash(sudo *)", "mcp__notes__*"), (), (), ("Bash(make *)",))
        self.env = {
            "COS_ROLE": "specialist",
            "COS_SPECIALIST": "card",
            "COS_SPECIALIST_HOME": "shop",
            "COS_INITIATIVE": "shop",
            "HC_TERMINAL_ID": "tab",
            "HOME": str(self.user),
            "HERDR_APP_HOME": str(self.herdr),
        }

    def source(self):
        return class_policy.effective(self.rules, class_policy.Narrowing(), slots=self.slots, bindings=self.bindings)

    def check(self, call, **kw):
        context = {"agent": "tab", "now": NOW, "rule_source": self.source, **kw}
        return policy.check(
            self.home, "shop", "specialist", call, cwd=self.home, user_home=self.user, servers=SERVERS, **context
        )

    def cli(self, *args, call=None):
        spec = importlib.util.spec_from_file_location("policy_cli", CORE / "bin" / "policy.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        stdout, stderr = io.StringIO(), io.StringIO()
        options = ["--home", str(self.home), "--hub", str(self.hub), *args]
        with (
            patch.dict(os.environ, self.env, clear=True),
            patch.object(sys, "stdin", io.StringIO(json.dumps(call))),
            patch.object(Path, "cwd", return_value=self.home),
            redirect_stdout(stdout),
            redirect_stderr(stderr),
        ):
            returncode = module.main(options)
        return SimpleNamespace(returncode=returncode, stdout=stdout.getvalue(), stderr=stderr.getvalue())

    def test_no_default_or_worker_rules_and_no_implicit_mcp(self):
        self.assertEqual(self.check(bash("rm card"))["decision"], "deny")
        self.assertEqual(self.check(bash("sudo printf card"))["rule"], "never-list")
        self.assertEqual(self.check(bash("printf card"), rule_source=None)["decision"], "deny")
        for server, expected in (("notes-shop", "allow"), ("notes-blog", "deny"), ("notes", "deny"), ("cos", "allow")):
            self.assertEqual(self.check({"tool": f"mcp__{server}__list", "input": {}})["decision"], expected)
        self.bindings.clear()
        self.assertEqual(self.check({"tool": "mcp__notes__list", "input": {}})["decision"], "deny")

    def test_grant_ceiling_checked_twice_and_bound_to_terminal(self):
        context = {"why": "make a card", "user_home": self.user, "now": NOW, "rule_source": self.source}
        for rule, agent in (("Bash", "tab"), ("Bash(make *)", "")):
            with self.subTest(rule=rule, agent=agent), self.assertRaisesRegex(ValueError, "within may_grant"):
                policy.grant(self.home, "shop", "specialist", rule, agent=agent, **context)
        good = policy.grant(self.home, "shop", "specialist", "Bash(make card)", agent="tab", **context)
        forged = {**good, "rule": "Bash"}
        unscoped = {**good, "agent": "", "rule": "Bash(make *)"}
        write_json(self.file, {"version": 1, "grants": [good, forged, unscoped]})
        self.assertEqual(self.check(bash("make card"))["decision"], "allow")
        self.assertEqual(self.check(bash("make card"), agent="other")["decision"], "deny")
        self.assertEqual(self.check(bash("make note"))["decision"], "deny")
        self.assertEqual(self.check(bash("rm card"))["decision"], "deny")
        self.rules = ClassPolicy(1, (), (), (), ())
        self.assertEqual(self.check(bash("make card"))["decision"], "deny")

    def test_one_ceiling_rule_must_cover_the_entire_grant(self):
        self.slots["notes"] = McpSlot(False, "read", ("list_cards", "list_notes"))
        self.rules = ClassPolicy(1, (), (), (), ("mcp__notes__list_cards", "mcp__notes__list_notes"))
        context = {"why": "list cards", "user_home": self.user, "now": NOW, "rule_source": self.source, "agent": "tab"}
        broad = "mcp__notes-shop__list_*"
        with self.assertRaisesRegex(ValueError, "within may_grant"):
            policy.grant(self.home, "shop", "specialist", broad, **context)
        exact = "mcp__notes-shop__list_cards"
        grant = policy.grant(self.home, "shop", "specialist", exact, **context)
        call = {"tool": exact, "input": {}}
        self.assertEqual(self.check(call)["decision"], "allow")
        write_json(self.file, {"version": 1, "grants": [{**grant, "rule": broad}]})
        self.assertEqual(self.check(call)["decision"], "deny")

    def test_cli_uses_environment_identity_and_records_narrowing(self):
        write_specialist(self.home, store.HomeRef.for_initiative("shop"))
        write_json(self.hub / "harness" / "tab.mcp.json", {"mcpServers": {"notes-shop": {}}})
        self.assertEqual(json.loads(self.cli("check", "--json", call=bash("printf card")).stdout)["decision"], "allow")
        probe = self.cli("check", "--json", call=bash("printf note"))
        self.assertEqual(probe.returncode, 0, probe.stderr)
        denied = json.loads(probe.stdout)
        self.assertEqual(denied["rule"], "narrowed")
        self.assertEqual(policy.record(self.hub, "denials", denied["denial"])["initiative"], "shop")
        denied = json.loads(self.cli("check", "--json", call={"tool": "mcp__notes-shop__get", "input": {}}).stdout)
        self.assertEqual(denied["decision"], "deny")
        explained = self.cli("explain", "printf card")
        self.assertEqual(json.loads(explained.stdout)["decision"], "allow")
        grant = self.cli(
            "grant",
            "shop",
            "--role",
            "specialist",
            "--allow",
            "Bash(make *)",
            "--why",
            "cards",
            "--agent",
            "tab",
            "--specialist",
            "card",
        )
        self.assertEqual(grant.returncode, 0, grant.stderr)
        self.assertEqual(json.loads(self.cli("check", "--json", call=bash("make card")).stdout)["decision"], "allow")
        self.env["COS_INITIATIVE"] = "blog"
        self.assertIn("does not match", self.cli("check", "--json", call=bash("printf card")).stderr)

    def test_owner_home_and_bad_grant_options(self):
        write_specialist(self.home, store.HomeRef.owner())
        self.env.update(COS_INITIATIVE="", COS_SPECIALIST_HOME="owner")
        probe = self.cli("check", "--json", call=bash("printf note"))
        self.assertEqual(probe.returncode, 0, probe.stderr)
        denied = json.loads(probe.stdout)
        self.assertEqual(policy.record(self.hub, "denials", denied["denial"])["initiative"], "owner")
        command = ("grant", "owner", "--allow", "Bash(make *)", "--why", "cards", "--agent", "tab", "--role")
        self.assertIn("needs --specialist", self.cli(*command, "specialist").stderr)
        self.assertIn(
            "does not support --restart", self.cli(*command, "specialist", "--specialist", "card", "--restart").stderr
        )
        (self.home / "manager.toml").write_text("", encoding="utf-8")
        self.assertIn("needs --role specialist", self.cli(*command, "agent", "--specialist", "card").stderr)
