"""A pi denial and its review, without a real hub home or a model call."""

from __future__ import annotations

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
               "HC_TERMINAL_ID": terminal, "COS_INITIATIVE": "shop", "COS_ROLE": "agent"}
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

    def test_manual_escalation_leaves_the_manager_as_reviewer_and_never_grants_a_never_list_call(self):
        denial = self.check({"tool": "bash", "input": {"command": "sudo printf shop"}})["denial"]
        self.ceiling("Bash")
        request = self.request(denial)
        self.assertIn("never-list", self.decide(self.im, request, ok=False))
        self.assertIn("t1", self.decide(self.im, request, verdict="escalate"))
        self.assertIn(request, self.last_message("t1"))
        self.assertIn("never-list", self.decide(self.manager, request, ok=False))
        self.decide(self.manager, request, verdict="escalate", ok=False)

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
                self.assertIn("Blocked by policy (shop, agent):", reason)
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
