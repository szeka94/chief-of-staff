"""A pi denial and its review, without a real hub home or a model call."""

from __future__ import annotations

import datetime as dt
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import textwrap
import time
from pathlib import Path
from unittest import mock

from test_cos_mcp import Base, ROOT, cos_mcp, hub
from watch import load_sources

attention, policy = cos_mcp.attention, cos_mcp.policy

POLICY = ROOT / "core/bin/policy.py"
SESSION = "a0000000-0000-4000-8000-000000000001"
NEXT = "a0000000-0000-4000-8000-000000000002"
CALL = {"tool": "bash", "input": {"command": "printf shop"}}


class Permissions(Base):
    def setUp(self):
        super().setUp()
        self.user = Path(self.tmp.name) / "user"
        self.user.mkdir()
        env = mock.patch.dict(os.environ, {"HOME": str(self.user)})
        env.start()
        self.addCleanup(env.stop)
        self.defaults = self.home / "policies" / "defaults.json"
        self.defaults.parent.mkdir()
        self.defaults.write_text('{"version": 1}', encoding="utf-8")
        self.manager = self.hub(self.home, "t1")
        self.im = self.hub(self.shop, "t2")
        self.manager.register()
        self.im.register()
        self.agent = self.pi_hub("t3", SESSION)

    def pi_hub(self, terminal, session):
        path = self.spool.root / "sessions" / terminal
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(session, encoding="utf-8")
        with mock.patch.dict(os.environ, {"COS_HARNESS": "pi"}):
            os.environ.pop("CLAUDE_CODE_SESSION_ID", None)
            agent = self.hub(self.home, terminal, agent=True)
            agent.register()
        return agent

    def check(self, call=CALL, terminal="t3", cwd=None, user_home=None):
        env = {"HOME": str(user_home or self.user), "PATH": os.environ["PATH"], "MANAGER_HOME": str(self.home),
               "HC_TERMINAL_ID": terminal, "COS_INITIATIVE": "shop", "COS_ROLE": "agent",
               "HERDR_APP_HOME": str(self.user)}
        proc = subprocess.run([sys.executable, str(POLICY), "--hub", str(self.spool.root), "check", "--json"],
                              cwd=cwd or self.folder, env=env, input=json.dumps(call), text=True,
                              capture_output=True, timeout=5, check=True)
        return json.loads(proc.stdout)

    def rpc(self, caller, name, ok=True, **args):
        server = cos_mcp.Server(caller, out=io.StringIO())
        reply = server.handle({"method": "tools/call", "id": 1, "params": {"name": name, "arguments": args}})
        self.assertEqual(reply["result"]["isError"], not ok, reply)
        return reply["result"]["content"][0]["text"]

    def request(self, denial=None, scope="always", reviewer="t2"):
        denial = denial or self.check()["denial"]
        text = self.rpc(self.agent, "request_permission", denial=denial, why="See the shop result.", scope=scope)
        self.assertIn(reviewer, text)
        return re.search(r"r-[0-9a-f]{32}", text)[0]

    def decide(self, reviewer, request, verdict="grant", note="For shop.", scope="always", ok=True):
        return self.rpc(reviewer, "decide_permission", ok, request=request, verdict=verdict, note=note, scope=scope)

    def last_message(self, to):
        msg = json.loads(self.queued(to)[-1].read_text(encoding="utf-8"))
        self.assertEqual(msg["kind"], "permission")
        return msg["body"]

    def ceiling(self, *rules):
        (self.defaults.parent / "shop.json").write_text(
            json.dumps({"version": 1, "im_may_grant": rules}), encoding="utf-8")

    def test_claude_tool_lists_do_not_walk_initiative_dependencies(self):
        config = self.home / "initiatives" / "blog" / "initiative.toml"
        lines = ["[parts]"]
        for i in range(35):
            needs = json.dumps([f"part{j}" for j in range(max(0, i - 2), i)])
            lines.append(f'part{i} = {{ run = "printf blog", needs = {needs} }}')
        config.write_text("\n".join(lines) + "\n", encoding="utf-8")

        with mock.patch.object(cos_mcp.ini_lib, "_check_parts") as validate:
            for reviewer in (self.manager, self.im):
                server = cos_mcp.Server(reviewer, out=io.StringIO())
                reply = server.handle({"method": "tools/list", "id": 1})
                self.assertNotIn("decide_permission", {t["name"] for t in reply["result"]["tools"]})
            validate.assert_not_called()

    def test_claude_lists_the_review_tool_for_a_waiting_pi_request(self):
        def names(reviewer):
            server = cos_mcp.Server(reviewer, out=io.StringIO())
            reply = server.handle({"method": "tools/list", "id": 1})
            return {tool["name"] for tool in reply["result"]["tools"]}

        # A pi launch override can send a request even with Claude Code settings.
        self.request()
        self.assertIn("decide_permission", names(self.im))
        self.assertNotIn("decide_permission", names(self.manager))

    def test_a_claude_reviewer_is_told_when_the_review_tool_becomes_available(self):
        for channel in (True, False):
            with self.subTest(channel=channel):
                reviewer = self.hub(self.shop, "t2", channel=channel)
                reviewer.register()
                out = io.StringIO()
                server = cos_mcp.Server(reviewer, out=out)
                init = server.handle({"method": "initialize", "id": 1})
                first = server.handle({"method": "tools/list", "id": 2})
                self.assertNotIn("decide_permission", {t["name"] for t in first["result"]["tools"]})

                request = self.request()
                stop = mock.Mock()
                stop.wait.side_effect = [False, True]
                server.watch(stop)
                messages = [json.loads(line) for line in out.getvalue().splitlines()]
                methods = [msg["method"] for msg in messages]
                expected = ["notifications/tools/list_changed"]
                if channel:
                    expected.append("notifications/claude/channel")
                self.assertEqual(methods, expected)
                self.assertTrue(init["result"]["capabilities"]["tools"]["listChanged"])
                if channel:
                    self.assertIn(request, messages[1]["params"]["content"])
                else:
                    self.assertIn(request, self.herdr.sent[-1][1])

                refreshed = server.handle({"method": "tools/list", "id": 3})
                self.assertIn("decide_permission", {t["name"] for t in refreshed["result"]["tools"]})
                server.write(refreshed)
                reply = server.handle({"method": "tools/call", "id": 4, "params": {
                    "name": "decide_permission", "arguments": {"request": request, "verdict": "deny",
                                                               "note": "Use the record.", "scope": "always"}}})
                self.assertFalse(reply["result"]["isError"], reply)
                later = server.handle({"method": "tools/list", "id": 5})
                self.assertIn("decide_permission", {t["name"] for t in later["result"]["tools"]})

    def test_typed_manager_to_pi_and_back_across_ready_and_held_input(self):
        reviewer = self.hub(self.shop, "t2", channel=False)
        reviewer.register()
        out = io.StringIO()
        server = cos_mcp.Server(self.agent, out=out)

        def tick():
            server.watch(mock.Mock(**{"wait.side_effect": [False, True]}))

        self.assertIn("receipt unconfirmed", reviewer.send("t3", "Check the build"))
        tick()
        self.assertNotIn("Check the build", out.getvalue())
        server.handle({"method": "claude/channel/ready", "id": 2})
        tick()
        tick()
        self.assertEqual(out.getvalue().count("Check the build"), 1)
        self.herdr.held.add("t2")
        self.assertIn("queued", self.agent.send("t2", "The build passed"))
        self.assertEqual(self.herdr.sent, [])
        self.herdr.held.clear()
        self.t[0] += hub.RETRY + 1
        reviewer.dispatch.run_once()
        tick()
        self.assertEqual([to for to, _ in self.herdr.sent], ["t2"])
        self.assertIn("The build passed", self.herdr.sent[0][1])

    def test_unregistered_reviewer_is_skipped(self):
        self.herdr.labels.pop("t2")
        self.request(reviewer="t1")
        self.assertIn("decide_permission", self.last_message("t1"))

    def test_codex_manager_can_answer_from_its_initial_cached_catalog(self):
        reviewer = self.hub(self.shop, "t2", channel=False)
        reviewer.register()
        server = cos_mcp.Server(reviewer, out=io.StringIO())
        server.handle({"method": "initialize", "id": 1, "params": {"clientInfo": {"name": "codex-mcp-client"}}})
        first = server.handle({"method": "tools/list", "id": 2})
        self.assertIn("decide_permission", {t["name"] for t in first["result"]["tools"]})
        request = self.request()
        server.watch(mock.Mock(**{"wait.side_effect": [False, True]}))
        self.assertIn(request, self.herdr.sent[-1][1])
        reply = server.handle({"method": "tools/call", "id": 3, "params": {
            "name": "decide_permission", "arguments": {"request": request, "verdict": "deny",
                                                       "note": "Use the record.", "scope": "once"}}})
        self.assertFalse(reply["result"]["isError"], reply)

    def test_typed_review_and_question_wake_a_reviewer_with_a_cached_tool_list(self):
        config = self.shop / "initiative.toml"
        config.write_text('harness = "pi"\nmodel = "acme/shop"\n' + config.read_text(encoding="utf-8").replace(
            'tab = "im"', 'tab = "im", harness = "claude"'), encoding="utf-8")
        reviewer = self.hub(self.shop, "t2", channel=False)
        reviewer.register()
        out = io.StringIO()
        server = cos_mcp.Server(reviewer, out=out)
        server.handle({"method": "initialize", "id": 1})
        first = server.handle({"method": "tools/list", "id": 2})
        self.assertNotIn("decide_permission", {t["name"] for t in first["result"]["tools"]})
        request = self.request()
        self.agent.send("t2", "Where is the shop result?", kind="question")
        self.agent.dispatch.run_once()
        self.assertEqual(self.herdr.sent, [])

        send = self.herdr.send

        def typed_send(to, text):
            self.assertIn("notifications/tools/list_changed", out.getvalue())
            send(to, text)

        # The client does not refresh its cached tool list until it is woken.
        stop = mock.Mock()
        stop.wait.side_effect = [False, False, True]
        with mock.patch.object(self.herdr, "send", side_effect=typed_send):
            server.watch(stop)
        self.assertIn("notifications/tools/list_changed", out.getvalue())
        self.assertEqual([to for to, _ in self.herdr.sent], ["t2", "t2"])
        self.assertIn(request, self.herdr.sent[0][1])
        self.assertIn("refresh the cos tools", self.herdr.sent[0][1])
        self.assertIn("Where is the shop result?", self.herdr.sent[1][1])
        self.assertEqual(self.queued("t2"), [])

        refreshed = server.handle({"method": "tools/list", "id": 3})
        self.assertIn("decide_permission", {t["name"] for t in refreshed["result"]["tools"]})

    def test_denial_record_and_the_review_message_include_the_exact_call(self):
        result = self.check()
        self.assertEqual(result["decision"], "deny")
        id = result["denial"]
        data = json.loads((self.spool.root / "denials" / f"{id}.json").read_text(encoding="utf-8"))
        self.assertEqual((data["agent"], data["session"], data["call"]), ("t3", SESSION, CALL))
        self.assertTrue(data["when"])
        request = self.request(id)
        self.assertIn(request, self.last_message("t2"))
        self.assertIn(json.dumps(CALL), self.last_message("t2"))
        pushed = []
        self.im.notify = lambda content, meta: pushed.append((content, meta))
        self.im.dispatch.run_once()
        self.assertEqual(pushed[0][1], {"sender": "hub", "kind": "permission"})
        self.assertIn("decide_permission", pushed[0][0])
        self.assertEqual(self.request(), request)  # Another denial of the same call is merged.
        self.assertEqual(self.queued("t2"), [])

    def test_the_manager_reviews_when_the_initiative_manager_is_not_running(self):
        self.herdr.dead.add(self.tab_id("im"))
        request = self.request(reviewer="t1")
        self.assertIn(request, self.last_message("t1"))
        self.assertIn("Granted:", self.decide(self.manager, request))
        self.assertEqual(self.check()["decision"], "allow")

    def test_the_manager_reviews_when_there_is_no_initiative_manager(self):
        (self.shop / "initiative.toml").write_text(f'folder = "{self.folder}"\nlauncher = "sh -l"\n',
                                                   encoding="utf-8")
        self.herdr.spaces[1]["tabs"] = [tab for tab in self.herdr.spaces[1]["tabs"] if tab["name"] != "im"]
        request = self.request(reviewer="t1")
        self.assertIn(request, self.last_message("t1"))
        self.assertEqual(self.queued("t2"), [])

    def test_a_leading_assignment_is_matched_unless_it_changes_what_runs(self):
        (self.defaults.parent / "shop.json").write_text(json.dumps({"version": 1, "agent": {
            "allow": ["Bash(printf *)"], "deny": ["Bash(printf secret*)"]}}), encoding="utf-8")

        def bash(command):
            return self.check({"tool": "bash", "input": {"command": command}})

        self.assertEqual(bash("LANG=C TERM='dumb x' printf shop")["decision"], "allow")
        self.assertEqual(bash("PYTHONDONTWRITEBYTECODE=1 printf shop")["decision"], "allow")
        for risky in ("PATH=/tmp printf shop", "LD_PRELOAD=/tmp/x.so printf shop", "PYTHONPATH=/tmp printf shop",
                      "LANG=C PATH=/tmp printf shop"):
            self.assertEqual(bash(risky)["decision"], "deny", risky)
        for hidden in ("LANG=C printf secret", "PATH=/tmp printf secret"):
            result = bash(hidden)
            self.assertEqual((result["decision"], result["rule"]), ("deny", "Bash(printf secret*)"), hidden)

    def test_a_check_shows_the_call_in_rule_notation(self):
        self.assertEqual(self.check()["call"], "Bash(printf shop)")
        self.assertEqual(self.check({"tool": "read", "input": {"path": "notes/a.md"}})["call"], "Read(notes/a.md)")
        long = self.check({"tool": "bash", "input": {"command": "printf " + "x" * 400}})["call"]
        self.assertEqual((len(long), long[-1]), (300, "…"))

    def test_the_initiative_managers_grant_must_be_inside_its_ceiling(self):
        self.ceiling("Bash(pnpm test *)")
        request = self.request()
        self.assertIn("outside im_may_grant", self.decide(self.im, request, ok=False))
        self.assertEqual(self.check()["decision"], "deny")
        self.ceiling("Bash(printf *)")
        self.assertIn("Granted: `Bash(printf shop)`", self.decide(self.im, request))
        self.assertEqual(self.check()["decision"], "allow")
        self.assertEqual(self.check({"tool": "bash", "input": {"command": "printf blog"}})["decision"], "deny")
        self.assertIn(request, (self.defaults.parent / "log.md").read_text(encoding="utf-8"))
        self.assertIn("run it again", self.last_message("t3"))

    def test_a_relative_ceiling_cannot_authorize_an_absolute_standing_grant(self):
        sibling = self.folder.with_name("shop-review")
        sibling.mkdir()
        sample = self.folder / "sample.txt"
        sample.write_text("shop", encoding="utf-8")
        local = {"tool": "read", "input": {"path": "./sample.txt"}}
        absolute = {"tool": "read", "input": {"path": str(sample)}}
        self.pi_hub("t5", NEXT)
        self.ceiling("Read(./**)")
        request = self.request(self.check(local)["denial"])
        self.assertIn("outside im_may_grant", self.decide(self.im, request, ok=False))
        self.decide(self.im, request, scope="once")
        self.assertEqual(self.check(local)["decision"], "allow")
        self.assertEqual(self.check(absolute, terminal="t5", cwd=sibling)["decision"], "deny")

        self.ceiling(f"Read(/{self.folder}/**)")
        request = self.request(self.check(local)["denial"])
        self.decide(self.im, request)
        self.assertEqual(self.check(absolute, terminal="t5", cwd=sibling)["decision"], "allow")

    def test_a_home_relative_ceiling_cannot_authorize_an_absolute_standing_grant(self):
        other_home = self.user.with_name("other-user")
        other_home.mkdir()
        sample = self.user / "shop" / "sample.txt"
        sample.parent.mkdir()
        sample.write_text("shop", encoding="utf-8")
        local = {"tool": "read", "input": {"path": "~/shop/sample.txt"}}
        absolute = {"tool": "read", "input": {"path": str(sample)}}
        self.pi_hub("t5", NEXT)
        self.ceiling("Read(~/shop/**)")
        self.assertEqual(self.check(absolute, terminal="t5", user_home=other_home)["decision"], "deny")
        request = self.request(self.check(local)["denial"])
        self.assertIn("outside im_may_grant", self.decide(self.im, request, ok=False))
        self.decide(self.im, request, scope="once")
        self.assertEqual(self.check(local)["decision"], "allow")
        self.assertEqual(self.check(absolute, terminal="t5", user_home=other_home)["decision"], "deny")

        request = self.request(self.check(local)["denial"], scope="task")
        self.decide(self.im, request, scope="task")
        self.assertEqual(self.check(local)["decision"], "allow")
        self.assertEqual(self.check(absolute, terminal="t5", user_home=other_home)["decision"], "deny")
        self.pi_hub("t3", NEXT)
        self.assertEqual(self.check(local)["decision"], "deny")

    def test_task_grant_uses_the_requesters_home_not_the_reviewers(self):
        requester_home = self.user.with_name("requester")
        for user_home in (requester_home, self.user):
            sample = user_home / "shop" / "sample.txt"
            sample.parent.mkdir(parents=True)
            sample.write_text("shop", encoding="utf-8")
        self.ceiling("Read(~/shop/**)")
        local = {"tool": "read", "input": {"path": "~/shop/sample.txt"}}
        request = self.request(self.check(local, user_home=requester_home)["denial"], scope="task")
        self.decide(self.im, request, scope="task")
        self.assertEqual(self.check(local, user_home=requester_home)["decision"], "allow")
        self.assertEqual(self.check(local)["decision"], "deny")

    def test_an_agent_cannot_decide_or_claim_a_managers_role(self):
        request = self.request()
        self.decide(self.agent, request, ok=False)
        self.agent.role = hub.INITIATIVE_MANAGER
        self.assertIn("registered", self.decide(self.agent, request, ok=False))
        self.decide(self.manager, request, ok=False)
        self.assertEqual(self.queued("t3"), [])

    def test_done_and_deny_are_delivered_without_an_allow_rule(self):
        request = self.request()
        self.decide(self.im, request, verdict="done", note="The result was shop.")
        self.assertEqual(self.last_message("t3"), "Done for you: The result was shop.")
        self.decide(self.im, request, verdict="done", ok=False)
        request = self.request()
        self.decide(self.im, request, verdict="deny", note="No need. Use the record instead.")
        self.assertEqual(self.last_message("t3"), "No: No need. Use the record instead.")
        self.assertEqual(self.check()["decision"], "deny")

    def test_a_claude_code_caller_is_refused(self):
        denial = self.check()["denial"]
        with mock.patch.dict(os.environ, {"COS_HARNESS": "pi", "CLAUDE_CODE_SESSION_ID": "s-shop"}):
            claude = self.hub(self.home, "t3", agent=True)
        self.assertNotIn("request_permission", [tool["name"] for tool in claude.tools()])
        text = self.rpc(claude, "request_permission", False, denial=denial, why="For shop.", scope="once")
        self.assertIn("Claude Code has permission prompts", text)

    def test_a_denial_is_bound_to_its_live_session(self):
        denial = self.check()["denial"]
        other = self.pi_hub("t5", SESSION)
        for caller in (other, self.pi_hub("t3", NEXT)):
            self.assertIn("no recorded denial", self.rpc(
                caller, "request_permission", False, denial=denial, why="For shop.", scope="once"))
        self.assertEqual(self.queued("t2"), [])

    def test_the_once_grant_is_exact_and_used_once(self):
        self.ceiling("Bash(printf *)")
        request = self.request(scope="once")
        self.decide(self.im, request, scope="once")
        # Same shell command and rule, different tool arguments: not the exact call.
        other = {"tool": "bash", "input": {"command": "printf shop", "timeout": 5}}
        self.assertEqual(self.check(other)["decision"], "deny")
        self.assertEqual(self.check()["decision"], "allow")
        self.assertEqual(self.check()["decision"], "deny")

    def test_task_grants_end_with_the_session(self):
        self.ceiling("Bash(printf *)")
        self.decide(self.im, self.request(scope="task"), scope="task")
        self.assertEqual(self.check()["decision"], "allow")
        self.assertEqual(self.check()["decision"], "allow")
        self.assertEqual(self.check(terminal="t5")["decision"], "deny")
        self.pi_hub("t3", NEXT)
        self.assertEqual(self.check()["decision"], "deny")

    def test_manual_escalation_leaves_the_manager_as_reviewer(self):
        request = self.request()
        self.assertIn("t1", self.decide(self.im, request, verdict="escalate"))
        self.assertIn(request, self.last_message("t1"))
        self.assertIn("the owner", self.decide(self.manager, request, verdict="escalate",
                                               note="The shop team needs to see its result."))
        item, _ = self.owner_item()
        self.assertIn("The shop team needs to see its result.", item["about"])

    def owner_item(self):
        items = attention.items(attention.queue_dir(self.home))
        self.assertEqual(len(items), 1)
        return attention.load(attention.queue_dir(self.home), items[0]["id"])

    def test_each_reviewer_gets_its_own_wait_then_the_owner_sees_only_plain_words(self):
        (self.home / "manager.toml").write_text("[pi]\nescalate_after = 2\n", encoding="utf-8")
        command = "git push origin shop"
        request = self.request(self.check({"tool": "bash", "input": {"command": command}})["denial"])
        self.t[0] += 119
        self.agent.permission_pass()
        self.assertEqual(self.queued("t1"), [])
        self.t[0] += 1
        stop = mock.Mock()
        stop.wait.side_effect = [False, True]
        server = cos_mcp.Server(self.agent, out=io.StringIO())
        server.ready.set()
        server.watch(stop)
        self.assertIn(request, self.last_message("t1"))
        self.decide(self.im, request, ok=False)
        self.t[0] += 119
        self.manager.permission_pass()
        self.assertEqual(attention.items(attention.queue_dir(self.home)), [])
        self.t[0] += 1
        self.agent.permission_pass()
        self.manager.permission_pass()
        item, body = self.owner_item()
        self.assertIn("shop: an agent wants to push", item["title"])
        self.assertNotIn(command, json.dumps(item))
        self.assertTrue(body.startswith("## Details\n"), body)
        self.assertIn(command, body)
        self.assertIn(request, self.request(self.check({"tool": "bash", "input": {"command": command}})["denial"],
                                           reviewer="the owner"))

    def test_a_reviewer_that_ends_does_not_hold_a_request(self):
        request = self.request()
        self.ends("im")
        self.assertIn(request, self.last_message("t1"))
        self.ends("manager")
        item, _ = self.owner_item()
        self.assertEqual(item["policy_request"]["id"], request)

    def ends(self, tab):
        """A reviewer's session ends and doesn't come back in time."""
        self.herdr.dead.add(self.tab_id(tab))
        self.agent.permission_pass()
        self.t[0] += 60
        self.agent.permission_pass()

    def test_a_restarted_reviewer_keeps_its_requests(self):
        request = self.request()
        reviewer = self.im
        spaces = {tab["name"]: space["name"] for space in self.herdr.spaces for tab in space["tabs"]}
        for tab, home, new in (("im", self.shop, "t12"), ("manager", self.home, "t11")):
            with self.subTest(tab=tab):
                if tab == "manager":
                    self.decide(reviewer, request, verdict="escalate")
                old = self.term(spaces[tab], tab)["terminal"]
                self.herdr.dead.add(self.tab_id(tab))
                self.agent.permission_pass()
                self.t[0] += 30                           # its tab closed and opens again
                self.agent.permission_pass()
                self.assertEqual(policy.record(self.spool.root, "requests", request)["reviewer"], old)
                self.herdr.dead.discard(self.tab_id(tab))
                self.term(spaces[tab], tab, terminal=new)
                reviewer = self.hub(home, new)
                reviewer.register()
                self.agent.permission_pass()
                self.assertIn(request, self.last_message(new))
                self.assertTrue(reviewer.reviews_pi_permissions())
                self.assertNotIn("gone_since", policy.record(self.spool.root, "requests", request))
        self.assertEqual(attention.items(attention.queue_dir(self.home)), [])
        self.decide(reviewer, request)
        self.assertEqual(self.check()["decision"], "allow")

    def older_hub(self):
        """This process's policy code from before `hidden_paths`, with a policy file that has it."""
        (self.defaults.parent / "shop.json").write_text(
            json.dumps({"version": 1, "im_may_grant": ["Bash(printf *)", "Bash(cat *)"],
                        "hidden_paths": ["/srv/shop/keys"]}), encoding="utf-8")
        known = {key: value for key, value in policy.PROTECTED.items() if key != "hidden_paths"}
        return mock.patch.object(policy, "PROTECTED", known)

    def test_a_hub_older_than_the_policy_file_still_grants(self):
        request = self.request()
        with self.older_hub():
            with self.assertRaisesRegex(ValueError, "unknown policy field hidden_paths: .* must be restarted"):
                policy.show(self.home, "shop")
            self.assertIn("Granted", self.decide(self.im, request))
        self.assertEqual(self.check()["decision"], "allow")
        self.assertEqual(policy.show(self.home, "shop")["hidden_paths"], ["/srv/shop/keys"])

    def test_an_older_hub_cannot_grant_past_a_limit_it_does_not_know(self):
        call = {"tool": "bash", "input": {"command": "cat /srv/shop/keys/a.json"}}
        request = self.request(self.check(call)["denial"])
        with self.older_hub():
            self.assertIn("only the owner", self.decide(self.im, request, ok=False))
        self.assertEqual(self.check(call)["rule"], "never-list")
        self.assertEqual(policy.record(self.spool.root, "requests", request)["state"], "pending")

    def shell_run(self, *args, terminal="t1"):
        """policy.py as run in a session's shell, on this test's Herdr."""
        spec = importlib.util.spec_from_file_location("policy_cli", POLICY)
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        out = io.StringIO()
        fake = mock.patch.dict(cos_mcp.Hub.__init__.__kwdefaults__, {"Herdr": lambda _place: self.herdr})
        with fake, mock.patch.dict(os.environ, {"HC_TERMINAL_ID": terminal}), \
                mock.patch("sys.stdout", out), mock.patch("sys.stderr", out):
            code = cli.main(["--home", str(self.home), "--hub", str(self.spool.root), *args])
        return code, out.getvalue()

    def test_the_manager_decides_from_its_shell(self):
        request = self.request()
        self.assertIn("another reviewer", self.shell_run("decide", request, "--verdict", "grant")[1])
        self.decide(self.im, request, verdict="escalate")
        for terminal in ("t2", "t3", ""):
            with self.subTest(terminal=terminal):
                code, said = self.shell_run("decide", request, "--verdict", "grant", terminal=terminal)
                self.assertEqual(code, 2, said)
                self.assertIn("only the manager", said)
        self.assertIn("note for done or deny", self.shell_run("decide", request, "--verdict", "deny")[1])
        code, said = self.shell_run("decide", request, "--verdict", "grant", "--scope", "always")
        self.assertEqual(code, 0, said)
        self.assertIn("Granted", self.last_message("t3"))
        self.assertEqual(self.check()["decision"], "allow")

    def test_a_new_rule_closes_the_requests_it_covers_also_the_owners(self):
        covered = self.request()
        for reviewer in (self.im, self.manager):
            self.decide(reviewer, covered, verdict="escalate", note="The shop team needs its result.")
        other = self.request(self.check({"tool": "bash", "input": {"command": "npm run shop"}})["denial"])
        self.assertEqual(self.owner_item()[0]["policy_request"]["id"], covered)
        rule = ("grant", "shop", "--role", "agent", "--allow", "Bash(printf *)", "--why", "Routine checks")
        code, said = self.shell_run(*rule)
        self.assertEqual(code, 0, said)
        self.assertEqual(json.loads(said)["closed_requests"], [covered])
        self.assertEqual(attention.items(attention.queue_dir(self.home)), [])
        record = policy.record(self.spool.root, "requests", covered)
        self.assertEqual((record["state"], record["decided_by"]), ("grant", "policy"))
        self.assertIn("allows this call now", self.last_message("t3"))
        self.assertEqual(policy.record(self.spool.root, "requests", other)["state"], "pending")
        self.assertNotIn("closed_requests", json.loads(self.shell_run(*rule)[1]))

    def test_with_no_reviewer_the_hub_asks_the_owner_at_once(self):
        self.herdr.dead.update((self.tab_id("im"), self.tab_id("manager")))
        request = self.request(reviewer="the owner")
        self.assertEqual(self.owner_item()[0]["policy_request"]["id"], request)

    def test_owner_item_summarizes_both_parts_of_a_compound_call(self):
        self.herdr.dead.update((self.tab_id("im"), self.tab_id("manager")))
        command = "git push origin main && rm old-shop.txt"
        self.request(self.check({"tool": "bash", "input": {"command": command}})["denial"], reviewer="the owner")
        item, body = self.owner_item()
        self.assertIn("push", item["title"])
        self.assertIn("delete", item["title"])
        self.assertIn("updates branches", item["about"])
        self.assertIn("remove files", item["about"])
        for part in command.split(" && "):
            self.assertNotIn(part, json.dumps(item))
        self.assertTrue(body.startswith("## Details\n"), body)
        self.assertIn(command, body)

    def test_owner_item_describes_the_action_run_as_administrator(self):
        self.herdr.dead.update((self.tab_id("im"), self.tab_id("manager")))
        command = "sudo -n rm old-shop.txt && git push origin main"
        self.request(self.check({"tool": "bash", "input": {"command": command}})["denial"], reviewer="the owner")
        item, body = self.owner_item()
        for action in ("administrator", "delete", "push"):
            self.assertIn(action, item["title"])
        self.assertIn("remove files", item["about"])
        self.assertNotIn("old-shop.txt", json.dumps(item))
        self.assertTrue(body.startswith("## Details\n"), body)
        self.assertIn(command, body)

    def test_owner_item_does_not_mistake_an_administrator_search_for_deletion(self):
        self.herdr.dead.update((self.tab_id("im"), self.tab_id("manager")))
        command = "sudo grep remove shop.log"
        self.request(self.check({"tool": "bash", "input": {"command": command}})["denial"], reviewer="the owner")
        item, body = self.owner_item()
        self.assertIn("administrator", item["title"])
        self.assertNotIn("delete", item["title"])
        self.assertNotIn("remove files", item["about"])
        self.assertNotIn(command, json.dumps(item))
        self.assertTrue(body.startswith("## Details\n"), body)
        self.assertIn(command, body)

    def test_owner_item_does_not_mistake_an_install_directory_for_deletion(self):
        self.herdr.dead.update((self.tab_id("im"), self.tab_id("manager")))
        command = "sudo -n npm install --prefix remove"
        self.request(self.check({"tool": "bash", "input": {"command": command}})["denial"], reviewer="the owner")
        item, body = self.owner_item()
        self.assertIn("administrator", item["title"])
        self.assertIn("install a package", item["title"])
        self.assertIn("adds software", item["about"])
        self.assertNotIn("delete", item["title"])
        self.assertNotIn("remove files", item["about"])
        self.assertNotIn(command, json.dumps(item))
        self.assertTrue(body.startswith("## Details\n"), body)
        self.assertIn(command, body)

    def test_owner_only_calls_skip_the_initiative_manager_and_the_manager_cannot_grant_them(self):
        self.defaults.write_text('{"version": 1, "agent": {"ask": ["Bash(printf *)"]}}', encoding="utf-8")
        self.ceiling("Bash")
        merge = {"tool": "bash", "input": {"command": "gh pr merge 17"}}
        for blocked in (CALL, merge):
            with self.subTest(call=blocked):
                request = self.request(self.check(blocked)["denial"], reviewer="t1")
                self.assertEqual(self.queued("t2"), [])
                self.assertIn("only the owner", self.decide(self.manager, request, ok=False))
                self.assertEqual(self.check(blocked)["decision"], "deny")
        self.t[0] += 599
        self.agent.permission_pass()
        self.assertEqual(attention.items(attention.queue_dir(self.home)), [])
        self.t[0] += 1
        self.agent.permission_pass()
        self.assertEqual(len(attention.items(attention.queue_dir(self.home))), 2)

    def test_shell_grant_cannot_allow_a_request_waiting_for_the_owner(self):
        self.defaults.write_text('{"version": 1, "agent": {"ask": ["Bash(printf *)"]}}', encoding="utf-8")
        request = self.request(reviewer="t1")
        self.assertIn("only the owner", self.decide(self.manager, request, ok=False))
        self.decide(self.manager, request, verdict="escalate")
        for rule in ("Bash(printf shop)", "Bash(printf *)", "Bash"):
            with self.subTest(rule=rule):
                proc = subprocess.run([sys.executable, str(POLICY), "--home", str(self.home),
                                       "--hub", str(self.spool.root), "grant", "shop", "--role", "agent",
                                       "--allow", rule, "--why", "Routine checks"], cwd=self.folder,
                                      env={"HOME": str(self.user)}, text=True, capture_output=True, timeout=5)
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                self.assertIn("only the owner", proc.stderr)
        self.assertEqual(self.owner_item()[0]["policy_request"]["id"], request)
        self.assertEqual(self.check_at(), "deny")

    def panel(self, click=True):
        path = self.user / attention.TOKEN
        if not path.exists():
            attention.make_token(path)
        item, _ = self.owner_item()
        now = dt.datetime.fromtimestamp(self.t[0]).astimezone()
        return attention.respond(self.home, attention.queue_dir(self.home), item["id"], {"choice": "Allow once"},
                                 False, "panel", self.herdr, self.spool, now=now,
                                 panel_token=attention.read_token(path) if click else "", panel_token_path=path)

    def check_at(self, call=CALL, **kwargs):
        now = dt.datetime.fromtimestamp(self.t[0]).astimezone()
        return policy.check(self.home, "shop", "agent", call, cwd=self.folder, user_home=self.user,
                            now=now, panel_token_path=self.user / attention.TOKEN,
                            **{"agent": "t3", "session": SESSION, **kwargs})["decision"]

    def test_owner_click_allows_the_exact_never_list_call_once(self):
        call = {"tool": "bash", "input": {"command": "gh pr merge 17"}}
        req = self.request(self.check(call)["denial"], reviewer="t1")
        self.decide(self.manager, req, verdict="escalate", note="The shop review is complete.")
        item, _ = self.owner_item()
        self.assertIn("only the owner's click", self.rpc(
            self.manager, "answer", False, id=item["id"], choice="Allow once"))
        with self.assertRaisesRegex(ValueError, "only the owner's click"):
            self.panel(click=False)
        self.assertEqual(self.check_at(call), "deny")
        self.panel()
        self.assertIn("Granted by the owner", self.last_message("t3"))
        other = {"tool": "bash", "input": {"command": "gh pr merge 17", "timeout": 5}}
        self.assertEqual(self.check_at(other), "deny")
        self.assertEqual(self.check_at(call, agent="t5"), "deny")
        self.assertEqual(self.check_at(call, session=NEXT), "deny")
        self.assertEqual(self.check_at(call), "allow")
        self.assertEqual(self.check_at(call), "deny")

    def test_an_item_whose_request_already_ended_can_be_dropped_and_grants_nothing(self):
        call = {"tool": "bash", "input": {"command": "gh pr merge 17"}}
        req = self.request(self.check(call)["denial"], reviewer="t1")
        self.decide(self.manager, req, verdict="escalate", note="The shop review is complete.")
        record = policy.record(self.spool.root, "requests", req)
        record["state"] = "expired"
        policy.save_record(self.spool.root, "requests", record)
        with self.assertRaisesRegex(ValueError, "no longer waiting for the owner: Drop clears it"):
            self.panel()
        item, _ = self.owner_item()
        path = self.user / attention.TOKEN
        now = dt.datetime.fromtimestamp(self.t[0]).astimezone()
        out = attention.respond(self.home, attention.queue_dir(self.home), item["id"], {}, True, "panel",
                                self.herdr, self.spool, now=now, panel_token=attention.read_token(path),
                                panel_token_path=path)
        self.assertIn("dropped", out)
        self.assertIn("(initiative manager of shop)", out)     # the drop goes to the IM to tidy up
        self.assertEqual(attention.items(attention.queue_dir(self.home)), [])
        self.assertEqual(policy.record(self.spool.root, "requests", req)["state"], "expired")
        self.assertEqual(self.check_at(call), "deny")

    def test_a_manager_can_drop_a_waiting_request_but_never_allow_it(self):
        call = {"tool": "bash", "input": {"command": "gh pr merge 17"}}
        req = self.request(self.check(call)["denial"], reviewer="t1")
        self.decide(self.manager, req, verdict="escalate", note="The shop review is complete.")
        item, _ = self.owner_item()
        self.assertIn("only the owner's click", self.rpc(
            self.manager, "answer", False, id=item["id"], choice="Allow once"))
        self.rpc(self.manager, "answer", True, id=item["id"], drop=True)
        self.assertEqual(attention.items(attention.queue_dir(self.home)), [])
        self.assertEqual(policy.record(self.spool.root, "requests", req)["state"], "deny")
        self.assertIn("did not allow", self.last_message("t3"))
        self.assertEqual(self.check_at(call), "deny")

    def test_the_gate_reads_the_signed_grant_but_an_explicit_deny_still_wins(self):
        self.defaults.write_text('{"version": 1, "agent": {"ask": ["Bash(printf *)"]}}', encoding="utf-8")
        self.request(reviewer="t1")
        self.ends("manager")
        self.panel()
        self.defaults.write_text('{"version": 1, "agent": {"deny": ["Bash(printf *)"]}}', encoding="utf-8")
        self.assertEqual(self.check()["reason"], "denied by policy")
        self.defaults.write_text('{"version": 1, "agent": {"ask": ["Bash(printf *)"]}}', encoding="utf-8")
        self.assertEqual(self.check()["reason"], "one-call grant from the owner")
        self.assertEqual(self.check()["reason"], "needs the owner each time")

    def test_the_attention_token_cannot_be_requested(self):
        self.ceiling("Read")
        call = {"tool": "read", "input": {"path": str(self.user / attention.TOKEN)}}
        denial = self.check(call)
        self.assertEqual(denial["reason"], policy.PANEL_SECRET)
        self.assertIn(policy.PANEL_SECRET, self.rpc(self.agent, "request_permission", False,
                      denial=denial["denial"], why="Check the panel.", scope="once"))

    def test_the_chat_windows_read_token_cannot_be_requested_either(self):
        from chat import owner

        self.assertEqual(policy.OWNER_SECRETS, (attention.TOKEN, owner.READ_FILE))
        self.ceiling("Read")
        herdr = "~/.config/herdr-app"
        for call in (
            {"tool": "read", "input": {"path": str(self.user / owner.READ_FILE)}},
            {"tool": "read", "input": {"path": str(self.user / ".config" / "herdr-app" / owner.READ_FILE)}},
            {"tool": "grep", "input": {"pattern": ".", "path": str(self.user / owner.READ_FILE)}},
            {"tool": "bash", "input": {"command": f"cat {herdr}/{owner.READ_FILE}"}},
            # the window's own way of handing it to the CLI, tried by an agent through a pipe
            {"tool": "bash", "input": {"command": f"cat {herdr}/{owner.READ_FILE} | "
                                                  "python3 core/bin/chat.py read manager --read-token-stdin"}},
        ):
            denial = self.check(call)
            self.assertEqual((denial["decision"], denial["reason"]), ("deny", policy.PANEL_SECRET), call)
            self.assertIn(policy.PANEL_SECRET, self.rpc(self.agent, "request_permission", False,
                          denial=denial["denial"], why="Read the chat.", scope="once"))
        # ... and with a redirect, which the gate refuses for any file
        redirect = f"python3 core/bin/chat.py read manager --read-token-stdin < {herdr}/{owner.READ_FILE}"
        self.assertEqual(self.check({"tool": "bash", "input": {"command": redirect}})["decision"], "deny")
        # a file beside it is still an ordinary read
        self.assertNotEqual(self.check({"tool": "read", "input": {"path": str(self.user / "notes.txt")}})["reason"],
                            policy.PANEL_SECRET)

    def test_tampered_and_expired_owner_grants_do_not_work_and_expiry_is_logged(self):
        self.herdr.dead.update((self.tab_id("im"), self.tab_id("manager")))
        self.request(reviewer="the owner")
        self.panel()
        file = self.defaults.parent / "shop.json"
        signed = file.read_text(encoding="utf-8")
        bad = json.loads(signed)
        bad["grants"][0]["mac"] = "0" * 64
        file.write_text(json.dumps(bad), encoding="utf-8")
        self.assertEqual(self.check_at(), "deny")
        file.write_text(signed, encoding="utf-8")
        self.t[0] += 600
        self.assertEqual(self.check_at(), "deny")
        now = dt.datetime.fromtimestamp(self.t[0]).astimezone()
        self.assertEqual(policy.expire(self.home, now=now), 1)
        self.assertIn("expire", (self.defaults.parent / "log.md").read_text(encoding="utf-8"))

    def test_daily_line_and_expiry_are_opt_in_and_once_per_day(self):
        start = dt.datetime(2030, 4, 5, 12).astimezone()
        self.t[0] = start.timestamp()
        long_command = "printf " + "a" * 400
        for command in (long_command, long_command, long_command, "pnpm test"):
            call = {"tool": "bash", "input": {"command": command}}
            denied = self.check(call)
            row = policy.record(self.spool.root, "denials", denied["denial"])
            row["when"] = dt.datetime.fromtimestamp(self.t[0]).astimezone().isoformat()
            policy.save_record(self.spool.root, "denials", row)
            request = self.request(denied["denial"])
            self.t[0] += 120
            self.decide(self.im, request, verdict="deny")
        policy.grant(self.home, "shop", "agent", "Bash(pnpm test *)", why="routine checks",
                     user_home=self.user, now=start, until=(start + dt.timedelta(hours=1)).isoformat())
        source = next(s for s in load_sources(ROOT / "core/sources", home=self.home) if s.name == "policy_requests")
        source.root, source.clock = self.spool.root, lambda: self.t[0]
        self.t[0] = (start + dt.timedelta(days=1)).timestamp()
        memory = {}
        self.assertEqual(source.poll(memory), [])
        self.assertTrue(policy.show(self.home, "shop")["grants"])
        source.enabled = True
        found = {line.tag: line.text for line in source.poll(memory)}
        self.assertIn("4 requests;", found["shop"])
        self.assertIn("2.0 min on average (4 answered)", found["shop"])
        self.assertRegex(found["shop"], r"most denied: printf .+ \(3\), pnpm test \(1\)")
        self.assertEqual(source.poll(memory), [])
        self.assertFalse(policy.show(self.home, "shop")["grants"])

    def test_daily_line_keeps_distinct_calls_in_full_when_they_fit(self):
        start = dt.datetime(2030, 4, 5, 12).astimezone()
        self.t[0] = start.timestamp()
        web = "pnpm test --filter @shop/shared-catalog-and-checkout-integration-tests-for-international-orders-web"
        api = web.removesuffix("-web") + "-api"
        commands = (web, api, "pnpm test")
        for command in commands:
            denial = self.check({"tool": "bash", "input": {"command": command}})["denial"]
            row = policy.record(self.spool.root, "denials", denial)
            row["when"] = dt.datetime.fromtimestamp(self.t[0]).astimezone().isoformat()
            policy.save_record(self.spool.root, "denials", row)
            request = self.request(denial)
            self.t[0] += 120
            self.decide(self.im, request, verdict="deny")
        source = next(s for s in load_sources(ROOT / "core/sources", home=self.home) if s.name == "policy_requests")
        source.enabled, source.root, source.clock = True, self.spool.root, lambda: self.t[0]
        self.t[0] = (start + dt.timedelta(days=1)).timestamp()
        line = next(signal.text for signal in source.poll({}) if signal.tag == "shop")
        for command in commands:
            self.assertIn(f"{command} (1)", line)
        self.assertIn("3 requests;", line)
        self.assertIn("2.0 min on average (3 answered)", line)

    def test_restart_agent_resumes_the_pi_conversation_in_its_tab(self):
        (self.home / "manager.toml").write_text('[pi]\nmodel_agent = "acme/shop"\n', encoding="utf-8")
        self.herdr.cwd["t3"] = str(self.folder)
        take = self.herdr.snapshot

        def snapshot():
            snap = take()
            for tab in snap.space("shop")["tabs"]:
                if tab["name"] == "review":
                    for term in snap.live_terminals(tab):
                        snap.live[term["terminal"]]["agent"] = "pi"
            return snap

        with mock.patch.object(self.herdr, "snapshot", side_effect=snapshot):
            self.herdr.working.add("review")
            self.assertIn("not idle", self.rpc(self.im, "restart_agent", False, id="t3"))
            self.assertEqual(self.herdr.calls, [])
            self.herdr.working.clear()
            self.assertIn(SESSION, self.rpc(self.im, "restart_agent", id="t3"))
        self.assertEqual(self.herdr.tabs("shop"), ["im", "review", "web"])
        self.assertEqual([name for name, _ in self.herdr.calls], ["tab.close", "tab.new", "tab.move"])
        opened = self.herdr.calls[1][1]
        self.assertEqual(opened["folder"], str(self.folder))
        self.assertTrue(cos_mcp.harness_lib.wrapped(opened["argv"]))
        pos = opened["argv"].index("--resume")
        self.assertEqual(opened["argv"][pos + 1], SESSION)

    def test_restart_named_agent_preserves_its_part_launch_settings(self):
        (self.home / "manager.toml").write_text('[pi]\nmodel_agent = "acme/shop"\n', encoding="utf-8")
        config = self.shop / "initiative.toml"
        with config.open("a", encoding="utf-8") as file:
            file.write(textwrap.dedent('''\
                [parts.review]
                launcher = "sh -c true"
                harness = "pi"
                model = "acme/review"
                env = { SHOP_MODE = "review" }
                mcp = ["checks"]
                [mcp.checks]
                command = "shop-checks"
                '''))
        self.herdr.cwd["t3"] = str(self.folder)
        take = self.herdr.snapshot

        def snapshot():
            snap = take()
            for term in snap.live_terminals(snap.tab("shop", "review")):
                snap.live[term["terminal"]]["agent"] = "pi"
            return snap

        with mock.patch.object(self.herdr, "snapshot", side_effect=snapshot):
            self.assertIn(SESSION, self.rpc(self.im, "restart_agent", id="t3"))
        argv = self.herdr.tab_argv("shop", "review")
        self.assertIn("SHOP_MODE=review", argv)
        options = next(arg.split("=", 1)[1] for arg in argv if arg.startswith("COS_HARNESS_OPTIONS="))
        self.assertEqual(json.loads(options)["model"], "acme/review")
        self.assertEqual(argv[argv.index("--") + 1:][:3], ["sh", "-c", "true"])
        mcp = next(arg.split("=", 1)[1] for arg in argv if arg.startswith("--mcp-config="))
        self.assertEqual(json.loads(mcp), {"mcpServers": {"checks": {"command": "shop-checks"}}})
        self.assertEqual(argv[-2:], ["--resume", SESSION])

    def test_grant_starts_a_restart_only_when_asked_and_delegation_does_not_allow(self):
        spec = importlib.util.spec_from_file_location("policy_cli", POLICY)
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        rule = ("shop", "--allow", "Bash(printf *)", "--why", "Routine checks")
        with mock.patch("sys.stdout", new_callable=io.StringIO), mock.patch.object(
                cli, "restart_after_grant", return_value="resumed") as restart:
            base = ["--home", str(self.home), "grant", *rule]
            self.assertEqual(cli.main([*base, "--role", "initiative-manager", "--im-may-grant"]), 0)
            self.assertEqual(policy.show(self.home, "shop")["im_may_grant"], ["Bash(printf *)"])
            self.assertEqual(self.check_at(), "deny")
            self.assertEqual(cli.main([*base, "--role", "agent", "--agent", "t3"]), 0)
            restart.assert_not_called()
            self.assertEqual(cli.main([*base, "--role", "agent", "--agent", "t3", "--restart"]), 0)
            restart.assert_called_once()
            self.assertEqual(restart.call_args.args[1].agent, "t3")

    def test_real_pi_blocks_then_allows_the_same_call_without_a_prompt(self):
        pi = shutil.which("pi")
        adapter = os.environ.get("COS_TEST_PI_ADAPTER")
        if not pi or not adapter or not Path(adapter).is_dir():
            self.skipTest("pi and pi-mcp-adapter are needed")
        root = Path(self.tmp.name)
        agent_dir = root / "pi-agent"
        agent_dir.mkdir()
        stand_in = root / "stand_in.py"
        stand_in.write_text(textwrap.dedent('''\
            import json, sys
            from pathlib import Path

            for line in sys.stdin:
                msg = json.loads(line)
                method = msg.get("method")
                result = {}
                if method == "initialize":
                    result = {"protocolVersion": msg["params"]["protocolVersion"],
                              "capabilities": {"tools": {}, "experimental": {"claude/channel": {}}},
                              "serverInfo": {"name": "cos", "version": "1"}}
                elif method == "tools/list":
                    result = {"tools": []}
                    Path("hub-started").touch()
                if "id" in msg:
                    print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}), flush=True)
            '''), encoding="utf-8")
        config = self.spool.root / "harness" / "t3.mcp.json"
        config.parent.mkdir()
        config.write_text(json.dumps({"mcpServers": {"cos": {
            "command": sys.executable, "args": [str(stand_in)], "lifecycle": "keep-alive", "directTools": True,
        }}}), encoding="utf-8")
        probe = root / "probe.ts"
        gate = json.dumps(str(ROOT / "core/pi/cos-gate.ts"))
        # RPC has no model-free tool command. Run the dispatcher with the hooks bound by a
        # real AgentSession and a synthetic assistant tool call, without starting a turn.
        probe.write_text(f"const gate = {gate};\n" + textwrap.dedent('''\
            import { existsSync, renameSync, writeFileSync } from "node:fs";
            import { createAgentSession, DefaultResourceLoader, getAgentDir, SessionManager,
                     SettingsManager } from "@earendil-works/pi-coding-agent";
            import { runToolCall } from "@earendil-works/pi-agent-core";

            export default function (pi) {
              pi.on("session_start", async (_event, ctx) => {
                const cwd = ctx.cwd, agentDir = getAgentDir();
                const settingsManager = SettingsManager.inMemory();
                const resourceLoader = new DefaultResourceLoader({ cwd, agentDir, settingsManager,
                  additionalExtensionPaths: [gate], noExtensions: true });
                await resourceLoader.reload();
                const { session } = await createAgentSession({ cwd, agentDir, settingsManager, resourceLoader,
                  sessionManager: SessionManager.inMemory(cwd), modelRegistry: ctx.modelRegistry });
                await session.bindExtensions({});
                const call = { type: "toolCall", name: "bash", id: "call-shop",
                               arguments: { command: "printf shop" } };
                const { tools } = session.agent.state;
                const assistantMessage = { role: "assistant", content: [call] };
                const { beforeToolCall, afterToolCall } = session.agent;
                for (const stage of ["first", "failed", "second"]) {
                  if (stage !== "first") {
                    const until = Date.now() + 15000;
                    while (!existsSync(stage + "-ready") && Date.now() < until) {
                      await new Promise(resolve => setTimeout(resolve, 20));
                    }
                    if (!existsSync(stage + "-ready")) return;
                  }
                  const { isError, result } = await runToolCall(call, { tools, assistantMessage,
                    context: { tools, messages: [assistantMessage] }, beforeToolCall, afterToolCall });
                  writeFileSync(stage + ".tmp", JSON.stringify({ isError, text: result.content[0].text }));
                  renameSync(stage + ".tmp", stage + ".json");
                }
              });
            }
            '''), encoding="utf-8")
        env = {"HOME": str(self.user), "PATH": os.environ["PATH"], "MANAGER_HOME": str(self.home),
               "XDG_RUNTIME_DIR": str(self.spool.root.parent), "HC_TERMINAL_ID": "t3", "COS_HARNESS": "pi",
               "COS_INITIATIVE": "shop", "COS_ROLE": "agent"}
        argv = [pi, "--mode", "rpc", "--offline", "--no-session", "--agent-dir", str(agent_dir), "--no-extensions",
                "-e", adapter, "-e", str(ROOT / "core/pi/cos-bridge.ts"), "-e", str(probe), "--mcp-config", str(config)]
        log = root / "pi.log"
        with log.open("w", encoding="utf-8") as err, subprocess.Popen(
                argv, cwd=self.folder, env=env, stdin=subprocess.PIPE, stdout=err, stderr=err) as proc:
            def result(stage):
                path = self.folder / (stage + ".json")
                deadline = time.monotonic() + 15
                while not path.is_file() and proc.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertTrue(path.is_file(), log.read_text(encoding="utf-8"))
                return json.loads(path.read_text(encoding="utf-8"))

            try:
                first = result("first")
                self.assertTrue((self.folder / "hub-started").exists())
                self.assertTrue(first["isError"], first)
                reason = first["text"]
                self.assertIn("Blocked by policy (shop, agent): `Bash(", reason)
                self.assertNotIn('{"tool"', reason)
                self.assertIn("`request_permission` with this denial and why", reason)
                self.assertTrue(reason.endswith("Don't retry it and don't work around it."))
                id = re.search(r"Denial (d-[0-9a-f]{32})\.", reason)[1]
                request = self.request(id)
                self.defaults.write_text("broken policy", encoding="utf-8")
                (self.folder / "failed-ready").touch()
                failed = result("failed")
                self.assertTrue(failed["isError"], failed)
                self.assertIn("The policy check failed", failed["text"])
                self.defaults.write_text('{"version": 1}', encoding="utf-8")
                self.ceiling("Bash(printf *)")
                self.decide(self.im, request)
                (self.folder / "second-ready").touch()
                self.assertEqual(result("second"), {"isError": False, "text": "shop"})
            finally:
                proc.stdin.close()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
