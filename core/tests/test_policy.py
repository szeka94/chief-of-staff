"""The policy, with a stand-in home, hub and Claude Code history."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "lib"))

import policy  # noqa: E402

NOW = dt.datetime(2030, 1, 2, 12, tzinfo=dt.timezone.utc)
LATER = NOW + dt.timedelta(hours=1)


def bash(command):
    return {"tool": "bash", "input": {"command": command}}


class Policy(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.home = root / "home"
        self.folder = root / "shop"
        self.user = root / "user"
        self.hub = root / "hub"
        self.notes = self.home / "initiatives" / "shop"
        self.policies = self.home / "policies"
        self.file = self.policies / "shop.json"
        for directory in (self.folder, self.user, self.hub, self.notes, self.policies):
            directory.mkdir(parents=True)
        (self.notes / "initiative.toml").write_text(
            f'folder = "{self.folder}"\nlauncher = "shop-launch"\n[parts]\nworker = {{}}\n', encoding="utf-8")
        self.save(self.policies / "defaults.json", {"version": 1})
        env = mock.patch.dict(os.environ, HOME=str(self.user))
        env.start()
        self.addCleanup(env.stop)
        self.env = {"MANAGER_HOME": str(self.home), "HOME": str(self.user), "COS_INITIATIVE": "shop",
                    "COS_ROLE": "agent", "HC_TERMINAL_ID": "t1", "PATH": os.environ.get("PATH", "")}

    def save(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")

    def rules(self, **kinds):
        self.save(self.file, {"version": 1, "agent": kinds})

    def check(self, call, *, role="agent", cwd=None, **kwargs):
        return policy.check(self.home, "shop", role, call, cwd=cwd or self.folder, user_home=self.user,
                            **{"now": NOW, **kwargs})

    def grant(self, rule, **kwargs):
        return policy.grant(self.home, "shop", "agent", rule, why="checks for shop", user_home=self.user,
                            now=NOW, **kwargs)

    def cli(self, *args, call=None):
        return subprocess.run([sys.executable, str(CORE / "bin" / "policy.py"), "--hub", str(self.hub), *args],
                              input=json.dumps(call) if call is not None else "", cwd=self.folder,
                              env=self.env, text=True, capture_output=True, check=True)

    def test_step_1_hub_precedes_every_rule_and_can_recover_from_a_broken_file(self):
        self.rules(deny=["mcp__cos__*"])
        call = {"tool": "cos_request_permission", "input": {}}
        self.assertEqual(self.check(call, servers=("cos",))["decision"], "allow")
        self.file.write_text("not json", encoding="utf-8")
        self.assertEqual(self.check(call, servers=("cos",))["decision"], "allow")

    def test_step_2_never_list_precedes_a_deny_or_grant(self):
        self.rules(allow=["Bash", "Write", "Read", "mcp__shop_prod__*"], deny=["Bash(sudo *)"])
        for command in ("sudo echo hi", "git push origin main", "git -C . push origin HEAD:main",
                        "git push -f origin topic", "git push origin +topic", "git push --force-with-lease origin topic",
                        "git push", "cat .env.local", "op read note", "npm run deploy:prod", "deploy production",
                        "rm core/harness/file", "rm policies/shop.json"):
            with self.subTest(command=command):
                self.assertEqual(self.check(bash(command))["rule"], "never-list")
        for tool, path in (("write", "core/pi/gate.ts"), ("edit", "shop-launch"), ("read", ".env")):
            with self.subTest(path=path):
                self.assertEqual(self.check({"tool": tool, "input": {"path": path}})["rule"], "never-list")
        for method, decision in (("update_ticket", "deny"), ("list_tickets", "allow")):
            call = {"tool": "shop_prod_" + method, "input": {}}
            self.assertEqual(self.check(call, servers=("shop_prod",))["decision"], decision)
        self.assertEqual(self.check(bash("gh pr merge 8"))["reason"], "needs the owner each time")
        self.assertEqual(self.check(bash("git push origin topic"))["decision"], "allow")
        self.assertEqual(self.check(bash("deploy --target staging"))["decision"], "allow")
        self.assertEqual(self.check(bash("cat policies/shop.json"))["decision"], "allow")

    def test_secret_cli_global_options_do_not_hide_the_service(self):
        self.rules(allow=["Bash"])
        for command in ("aws --profile shop secretsmanager get-secret-value --secret-id shop",
                        "gcloud --project shop secrets versions access latest --secret shop"):
            with self.subTest(command=command):
                self.assertEqual(self.check(bash(command))["rule"], "never-list")
        self.assertEqual(self.check(bash("aws --profile shop sts get-caller-identity"))["decision"], "allow")

    def test_deploy_cli_global_options_do_not_hide_a_production_deploy(self):
        self.rules(allow=["Bash"])
        for command in ("kubectl --context production apply -f app.yaml",
                        "helm --kube-context=production upgrade shop ./chart"):
            with self.subTest(command=command):
                self.assertEqual(self.check(bash(command))["reason"], "only the owner can allow a production deploy")
        self.assertEqual(self.check(bash("kubectl --context staging apply -f app.yaml"))["decision"], "allow")
        self.assertEqual(self.check(bash("kubectl --context production get pods"))["decision"], "allow")

    def test_terraform_apply_help_is_not_a_deploy(self):
        self.rules(allow=["Bash(terraform *)"])
        for command in ("terraform apply -help", "terraform -chdir=infra apply -help",
                        "terraform -chdir=infra apply -help # usage",
                        "terraform -chdir=infra apply -no-color -help",
                        'terraform -chdir="infra folder" apply -help -no-color # deployment usage'):
            with self.subTest(command=command):
                result = self.check(bash(command))
                self.assertEqual((result["decision"], result["rule"]), ("allow", "Bash(terraform *)"))
        for command in ("terraform apply -auto-approve", "terraform -chdir=infra apply -auto-approve # -help",
                        "terraform -chdir=infra apply -- -help", "terraform -chdir=infra apply -help#usage"):
            with self.subTest(command=command):
                self.assertEqual(self.check(bash(command))["rule"], "never-list")

    def test_recursive_removal_of_a_protected_directorys_parent_is_denied(self):
        self.rules(allow=["Bash"])
        (self.folder / "core" / "pi").mkdir(parents=True)
        (self.folder / "tmp").mkdir()
        for command in ("rm -r core", "rm -fR -- core", "rm --recursive -- ."):
            with self.subTest(command=command):
                self.assertEqual(self.check(bash(command))["rule"], "never-list")
        self.assertEqual(self.check(bash("rm -r tmp"))["decision"], "allow")

    def test_recursive_removal_can_remove_a_tree_without_protected_paths(self):
        self.rules(allow=["Bash(rm -r core)"])
        (self.folder / "core").mkdir()
        (self.folder / "core" / "report.txt").write_text("A report for shop.", encoding="utf-8")
        self.assertEqual(self.check(bash("rm -r core"))["decision"], "allow")

    def test_step_3_deny_precedes_grants_allow_and_ask(self):
        self.rules(allow=["Bash(npm *)"], ask=["Bash(npm test *)"], deny=["Bash(npm test --watch)"])
        self.grant("Bash(npm test *)")
        self.assertEqual(self.check(bash("npm test --watch"))["reason"], "denied by policy")

    def test_step_4_claimed_one_use_grants_are_inactive(self):
        self.rules(deny=["Bash(npm test *)"])
        for command, rule in (("sudo echo hi", "never-list"), ("npm test", "Bash(npm test *)"),
                              ("npm run shop", "")):
            call = bash(command)
            call["owner_grant"] = {"rule": rule, "signed": True}
            self.assertEqual(self.check(call)["decision"], "deny")
            self.assertEqual(self.check(call)["rule"], rule)

    def test_step_5_ask_precedes_ordinary_grants_and_allows(self):
        self.rules(allow=["Bash(npm *)"], ask=["Bash(npm test *)"])
        self.save(self.policies / "defaults.json", {"version": 1, "agent": {"ask": ["Bash(npm run lint)"]}})
        self.grant("Bash(npm *)", until=LATER.isoformat())
        for command, rule in (("npm test", "Bash(npm test *)"), ("npm run lint", "Bash(npm run lint)"),
                              ("npm run build && npm test", "Bash(npm test *)")):
            with self.subTest(command=command):
                result = self.check(bash(command))
                self.assertEqual((result["decision"], result["rule"], result["reason"]),
                                 ("deny", rule, policy.ASK_OWNER))
        self.assertEqual(self.check(bash("npm run build"))["decision"], "allow")

    def test_ask_names_the_owner_each_time(self):
        self.rules(ask=["Bash(npm test *)"])
        result = self.check(bash("npm test"))
        self.assertEqual((result["decision"], result["reason"]), ("deny", "needs the owner each time"))
        self.assertTrue(result["denial"].startswith("d-"))

    def test_step_7_unknown_calls_are_denied(self):
        self.assertEqual(self.check(bash("npm test"))["rule"], "")
        self.assertEqual(self.check({"tool": "other", "input": {}})["decision"], "deny")

    def test_translation_including_mcp_names_with_underscores(self):
        for pi, expected in (("bash", "Bash"), ("read", "Read"), ("edit", "Edit"), ("write", "Write"),
                             ("grep", "Grep"), ("find", "Glob"), ("ls", "LS")):
            with self.subTest(tool=pi):
                self.assertEqual(policy.translate(pi, {}, ()).name, expected)
        servers = ("board", "board_team", "cos", "cos_team")
        self.rules(allow=["mcp__board_team__get_*"])
        for name, args in (("board_team_get_ticket_by_id", {}),
                           ("mcp", {"server": "board_team", "tool": "get_ticket_by_id"}),
                           ("mcp", {"action": "call", "tool": "board_team_get_ticket_by_id"})):
            with self.subTest(name=name, args=args):
                self.assertEqual(self.check({"tool": name, "input": args}, servers=servers)["rule"],
                                 "mcp__board_team__get_*")
        self.assertEqual(self.check({"tool": "cos_team_create_ticket", "input": {}}, servers=servers)["decision"], "deny")

    def test_mcp_wildcards_do_not_cross_server_boundaries(self):
        servers = ("board", "board__team")
        self.rules(allow=["mcp__board__*"])
        self.assertEqual(self.check({"tool": "board_list_tickets", "input": {}}, servers=servers)["decision"], "allow")
        call = {"tool": "board__team_list__tickets", "input": {}}
        self.assertEqual(self.check(call, servers=servers)["decision"], "deny")
        self.rules(allow=["mcp__board__team__list__*"], deny=["mcp__board__*"])
        self.assertEqual(self.check(call, servers=servers)["decision"], "allow")
        self.rules(allow=["mcp__board__t*__list_tickets"])
        call = {"tool": "board__team_list_tickets", "input": {}}
        self.assertEqual(self.check(call, servers=servers)["decision"], "deny")

    def test_every_part_must_be_allowed(self):
        self.rules(allow=["Bash(npm test *)", "Bash(git status *)"])
        self.assertEqual(self.check(bash("git status && npm test | git status\nnpm test"))["decision"], "allow")
        self.assertEqual(self.check(bash("npm test && npm install"))["decision"], "deny")
        self.assertEqual(self.check(bash("npm test ; sudo echo hi"))["rule"], "never-list")

    def test_compound_commands_can_have_newlines_after_semicolons(self):
        (self.policies / "defaults.json").unlink()
        self.assertEqual(self.check(bash("git status;\n\ngit diff"))["decision"], "allow")
        self.assertEqual(self.check(bash("git status;\n npm test"))["decision"], "deny")
        self.assertEqual(self.check(bash("git status; ; git diff"))["reason"], "write it as plain commands")

    def test_unsplittable_commands_are_denied(self):
        self.rules(allow=["Bash"])
        for command in ("(npm test)", "echo `npm test`", "echo $(npm test)", "eval 'npm test'",
                        'echo "left;right"', "{ npm test; }", "npm test &&", "echo hi > policies/shop.json"):
            with self.subTest(command=command):
                self.assertEqual(self.check(bash(command))["reason"], "write it as plain commands")

    def test_a_commit_message_may_have_line_breaks(self):
        self.rules(allow=["Bash(git commit *)"])
        message = "git commit -m 'Fix the total\n\nSee git push --force & sudo; it was wrong.\nCo-Authored-By: Ann'"
        self.assertEqual(self.check(bash(message))["decision"], "allow")
        self.assertEqual(self.check(bash(message + "\nnpm install"))["decision"], "deny")
        self.assertEqual(self.check(bash(message + "; sudo echo hi"))["rule"], "never-list")
        refused = self.check(bash('git commit -m "$(cat message.txt)"'))
        self.assertEqual(refused["decision"], "deny")
        self.assertIn("use a second -m", refused["reason"])

    def test_agent_grant_expires_at_its_deadline_and_expire_removes_it(self):
        self.grant("Bash(npm test *)", until=LATER.isoformat(), agent="t1")
        self.assertEqual(self.check(bash("npm test"), agent="t2")["decision"], "deny")
        self.assertEqual(self.check(bash("npm test"), agent="t1")["decision"], "allow")
        self.assertEqual(self.check(bash("npm test"), agent="t1", now=LATER)["decision"], "deny")
        self.assertEqual(policy.expire(self.home, now=LATER), 1)
        self.assertEqual(policy.show(self.home, "shop")["grants"], [])
        self.assertIn("expire", (self.policies / "log.md").read_text(encoding="utf-8"))

    def test_grant_refuses_never_list_and_bad_rules_without_writing(self):
        for rule in ("Bash(sudo *)", "Bash(git push origin main *)", "Bash(gh pr merge *)", "Write(./core/pi/**)",
                     "Write(./shop-launch)", "mcp__shop_prod__set_*", "not a rule", "Bash()", "Bash(echo one; echo two)"):
            with self.subTest(rule=rule), self.assertRaises(ValueError):
                self.grant(rule)
        self.assertFalse(self.file.exists())
        self.assertFalse((self.policies / "log.md").exists())

    def test_atomic_write_and_log(self):
        self.rules(allow=["Bash(git status *)"])
        original = self.file.read_text(encoding="utf-8")
        replace = Path.replace
        observed = []

        def observe(temp, final):
            self.assertEqual(temp.parent, final.parent)
            self.assertNotEqual(temp, final)
            self.assertEqual(final.read_text(encoding="utf-8"), original)
            observed.append(json.loads(temp.read_text(encoding="utf-8")))
            return replace(temp, final)

        with mock.patch.object(Path, "replace", observe):
            self.grant("Bash(npm test *)", until=LATER.isoformat())
        self.assertEqual(observed, [json.loads(self.file.read_text(encoding="utf-8"))])
        self.assertEqual({p.name for p in self.policies.iterdir()}, {".lock", "defaults.json", "log.md", "shop.json"})
        audit = (self.policies / "log.md").read_text(encoding="utf-8")
        for text in (NOW.isoformat(), "manager", "grant", "shop", "Bash(npm test *)", "checks for shop", LATER.isoformat()):
            self.assertIn(text, audit)

    def test_failed_audit_write_does_not_publish_a_grant(self):
        self.rules(allow=["Bash(git status *)"])
        original = self.file.read_text(encoding="utf-8")
        audit = mock.MagicMock()
        audit.__enter__.return_value.write.side_effect = OSError("audit write failed")
        real_open = Path.open

        def open_file(path, *args, **kwargs):
            return audit if path == self.policies / "log.md" else real_open(path, *args, **kwargs)

        with mock.patch.object(Path, "open", open_file), self.assertRaisesRegex(OSError, "audit write failed"):
            self.grant("Bash(npm test *)")
        self.assertEqual(self.file.read_text(encoding="utf-8"), original)
        self.assertEqual(policy.show(self.home, "shop")["grants"], [])

    def test_ticket_role_uses_agent_rules_unless_it_has_its_own_section(self):
        self.rules(allow=["Bash(npm test *)"])
        self.assertEqual(self.check(bash("npm test"), role="ticket-agent")["decision"], "allow")
        self.save(self.file, {"version": 1, "agent": {"allow": ["Bash(npm test *)"]}, "ticket-agent": {}})
        self.assertEqual(self.check(bash("npm test"), role="ticket-agent")["decision"], "deny")

    def test_template_defaults_keep_the_role_in_its_folders(self):
        (self.policies / "defaults.json").unlink()
        file = self.folder / "cart.py"
        self.assertEqual(self.check({"tool": "write", "input": {"path": str(file)}})["decision"], "allow")
        self.assertEqual(self.check({"tool": "write", "input": {"path": "../blog/cart.py"}})["decision"], "deny")
        (self.folder / "outside").symlink_to(self.notes, target_is_directory=True)
        self.assertEqual(self.check({"tool": "write", "input": {"path": "outside/notes.md"}})["decision"], "deny")
        nested = self.notes / "nested"
        nested.mkdir()
        (self.folder / "link").symlink_to(nested, target_is_directory=True)
        self.assertEqual(self.check({"tool": "write", "input": {"path": "link/../notes.md"}})["decision"], "deny")
        self.assertEqual(self.check({"tool": "read", "input": {"path": str(file)}}, role="initiative-manager",
                                    cwd=self.notes)["decision"], "allow")
        self.assertEqual(self.check({"tool": "edit", "input": {"path": str(file)}}, role="initiative-manager",
                                    cwd=self.notes)["decision"], "deny")
        for command, expected in (("git add journal.md", "allow"), ("git add .", "deny"),
                                  ("git commit -m note -- journal.md", "allow"), ("git commit -a", "deny"),
                                  ("git add ../blog/journal.md", "deny"), ("python3 core/bin/signals.py --flush", "allow")):
            with self.subTest(command=command):
                self.assertEqual(self.check(bash(command), role="initiative-manager", cwd=self.notes)["decision"], expected)
        mcp = {"tool": "blog_board_list_tickets", "input": {}}
        self.assertEqual(self.check(mcp, servers=("blog_board",))["decision"], "deny")
        self.save(self.folder / ".mcp.json", {"mcpServers": {"blog_board": {}}})
        self.assertEqual(self.check(mcp, servers=("blog_board",))["decision"], "allow")
        toml = self.notes / "initiative.toml"
        with toml.open("a", encoding="utf-8") as out:
            out.write('[parts.manager]\nmcp = ["shop_board"]\n[mcp.shop_board]\ncommand = "board"\n')
        call = {"tool": "shop_board_create_ticket", "input": {}}
        self.assertEqual(self.check(call, role="initiative-manager", cwd=self.notes,
                                    servers=("shop_board",))["decision"], "allow")
        self.assertEqual(self.check(mcp, role="initiative-manager", cwd=self.notes,
                                    servers=("blog_board",))["decision"], "deny")

    def test_manager_git_by_path_from_the_initiative_repo(self):
        (self.policies / "defaults.json").unlink()
        for command, expected in (
                ('git -C "$MANAGER_HOME" add -- journal.md', "allow"),
                ('git -C "$MANAGER_HOME" commit -m "shop: note" -- journal.md', "allow"),
                (f'git -C "{self.notes}" add -- journal.md', "allow"),
                ('git -C "$MANAGER_HOME" add -- ../blog/journal.md', "deny"),
                ('git -C "$MANAGER_HOME" add -- .', "deny"),
                ('git -C "$MANAGER_HOME" commit -a', "deny"),
                ("git -C . add -- journal.md", "deny"),
                ("git -C '$MANAGER_HOME' add -- journal.md", "deny"),
                (f'./git -C "{self.notes}" add -- journal.md', "deny"),
                ('git -C "$MANAGER_HOME" add -- "$SHOP_PATH"', "deny")):
            with self.subTest(command=command):
                self.assertEqual(self.check(bash(command), role="initiative-manager")["decision"], expected)

    def test_manager_runs_home_qualified_core_scripts_from_the_initiative_repo(self):
        (self.policies / "defaults.json").unlink()
        for command, expected in (
                ('python3 "$MANAGER_HOME/core/bin/signals.py" --flush', "allow"),
                ('python3 "$MANAGER_HOME/core/bin/attention.py" resume shop', "allow"),
                ('python3 "$MANAGER_HOME/core/bin/signals.py" --wait', "deny"),
                ('python3 "$SHOP_HOME/core/bin/signals.py" --flush', "deny")):
            with self.subTest(command=command):
                self.assertEqual(self.check(bash(command), role="initiative-manager")["decision"], expected)

    def test_cli_check_grant_revoke_show_explain_and_expire(self):
        self.save(self.hub / "harness" / "t1.mcp.json", {"mcpServers": {"cos": {}}})
        result = json.loads(self.cli("check", "--json", call={"tool": "cos_list_agents", "input": {}}).stdout)
        self.assertEqual(set(result), {"decision", "rule", "reason", "denial", "call"})
        self.assertEqual(result["decision"], "allow")
        rule = ("shop", "--role", "agent", "--allow", "Bash(npm test *)")
        self.cli("grant", *rule, "--why", "run the checks")
        self.assertEqual(json.loads(self.cli("show", "shop").stdout)["grants"][0]["rule"], rule[-1])
        self.assertEqual(json.loads(self.cli("expire", "shop").stdout), {"expired": 0})
        self.assertEqual(json.loads(self.cli("check", "--json", call=bash("npm test")).stdout)["decision"], "allow")
        self.assertEqual(json.loads(self.cli("revoke", *rule, "--why", "checks completed").stdout), {"revoked": 1})
        result = json.loads(self.cli("explain", "gh pr merge 1234567890").stdout)
        self.assertEqual(result["sentence"], "The agent wants to merge a pull request.")
        self.assertNotIn("1234567890", json.dumps(result))
        self.save(self.folder / ".claude" / "settings.json", {"permissions": {"allow": ["Bash(npm test *)"]}})
        self.cli("seed", "shop", "--write")
        self.assertEqual(json.loads(self.cli("check", "--json", call=bash("npm test")).stdout)["decision"], "allow")

    def test_explain_package_installs_through_python_and_python3(self):
        for command in ("python -m pip install pytest", "python3 -m pip install pytest"):
            with self.subTest(command=command):
                result = policy.explain(self.home, "shop", "agent", bash(command), cwd=self.folder, user_home=self.user)
                self.assertEqual(result["sentence"], "The agent wants to install a package.")

    def history(self, *rows):
        project = self.user / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(self.folder))
        project.mkdir(parents=True)
        log = project / "session.jsonl"
        log.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
        os.utime(log, (NOW.timestamp(), NOW.timestamp()))

    def test_seed_requires_a_matching_result_that_shows_the_tool_ran(self):
        self.history(
            {"type": "assistant", "cwd": str(self.folder), "message": {"content": [
                {"type": "tool_use", "id": "denied", "name": "Bash", "input": {"command": "npm test"}},
                {"type": "tool_use", "id": "failed", "name": "Bash", "input": {"command": "npm test"}},
                {"type": "tool_use", "id": "ran", "name": "Bash", "input": {"command": "npm run lint"}},
                {"type": "tool_use", "id": "missing", "name": "Bash", "input": {"command": "npm build"}}]}},
            {"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "denied", "is_error": True,
                 "content": "The owner denied permission to use this tool."},
                {"type": "tool_result", "tool_use_id": "failed", "is_error": True,
                 "content": "Exit code 1\nA test failed."},
                {"type": "tool_result", "tool_use_id": "ran", "content": "Done"}]}})
        proposal = policy.seed(self.home, "shop", user_home=self.user, now=NOW)
        self.assertEqual(proposal["proposed"]["agent"], {"Bash(npm run *)": 1, "Bash(npm test *)": 1})

    def test_seed_omits_find_delete(self):
        self.history(
            {"type": "assistant", "cwd": str(self.folder), "message": {"content": [
                {"type": "tool_use", "id": "delete", "name": "Bash", "input": {"command": "find tmp -delete"}}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "delete"}]}})
        proposal = policy.seed(self.home, "shop", user_home=self.user, now=NOW)
        self.assertEqual(proposal["proposed"]["agent"], {})
        self.assertEqual(proposal["omitted"], {"delete": 1})

    def test_seed_omits_deletes_and_deploys_before_using_generic_prefixes(self):
        self.history(
            {"type": "assistant", "cwd": str(self.folder), "message": {"content": [
                {"type": "tool_use", "id": "delete", "name": "Bash", "input": {"command": "npx rimraf tmp"}},
                {"type": "tool_use", "id": "deploy", "name": "Bash",
                 "input": {"command": "terraform apply -auto-approve"}},
                {"type": "tool_use", "id": "delete-opts", "name": "Bash",
                 "input": {"command": "npx --yes rimraf tmp"}},
                {"type": "tool_use", "id": "deploy-opts", "name": "Bash",
                 "input": {"command": "terraform -chdir=infra apply -auto-approve"}}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": tool_id}
                                                   for tool_id in ("delete", "deploy", "delete-opts", "deploy-opts")]}})
        proposal = policy.seed(self.home, "shop", user_home=self.user, now=NOW)
        self.assertEqual(proposal, {"proposed": {"agent": {}, "initiative-manager": {}},
                                    "omitted": {"delete": 2, "deploy": 2}})

    def test_seed_keeps_observed_toolchain_prefixes_without_arguments(self):
        self.history(
            {"type": "assistant", "cwd": str(self.folder), "message": {"content": [
                {"type": "tool_use", "id": "lint", "name": "Bash", "input": {"command": "npx eslint src"}},
                {"type": "tool_use", "id": "test", "name": "Bash", "input": {"command": "just test"}},
                {"type": "tool_use", "id": "git", "name": "Bash", "input": {"command": "git reset HEAD"}}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": tool_id}
                                                   for tool_id in ("lint", "test", "git")]}})
        proposal = policy.seed(self.home, "shop", user_home=self.user, now=NOW)
        self.assertEqual(proposal["proposed"]["agent"], {"Bash(npx *)": 1, "Bash(just *)": 1})
        self.assertEqual(proposal["omitted"], {"unrecognised command prefix": 1})

    def test_seed_only_keeps_rules_and_counts_from_the_initiatives_recent_history(self):
        ids = []

        def tool_use(name, **values):
            ids.append(f"tool-{len(ids)}")
            return {"type": "tool_use", "id": ids[-1], "name": name, "input": values}

        def row(cwd, when, *blocks):
            return {"cwd": str(cwd), "type": "assistant", "timestamp": when.isoformat(),
                    "message": {"content": blocks}}

        self.history(
            row(self.folder, NOW,
                tool_use("Bash", command="npm run private-script -- private-argument && npm test -q"),
                tool_use("Bash", command="npm test -- private-option"),
                tool_use("Bash", command="git push origin topic; gh pr merge 123; deploy production; rm private-file"),
                tool_use("Bash", command="cat .env"),
                tool_use("Write", file_path="src/nested/private-file", content="private-content"),
                tool_use("Edit", file_path="private-file", old_string="private-text"),
                tool_use("Glob", pattern="private-pattern"),
                tool_use("mcp__shop_board__list_tickets", query="private-query"),
                tool_use("mcp__shop_board__delete_ticket", id="private-ticket")),
            row(self.folder, NOW - dt.timedelta(days=15), tool_use("Bash", command="cargo test")),
            row(self.folder.parent / "blog", NOW, tool_use("Bash", command="go test")),
            {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": tool_id}
                                                   for tool_id in ids]}})
        self.save(self.folder / ".claude" / "settings.json", {"permissions": {"allow":
                  ["Bash(pnpm test *)", "Bash(rm *)", "Bash(echo private-argument)"]}})
        proposal = policy.seed(self.home, "shop", user_home=self.user, now=NOW)
        self.assertEqual(proposal["proposed"]["agent"], {
            "Bash(npm run *)": 1, "Bash(npm test *)": 2, "Bash(pnpm test *)": 0, "Write(./src/**)": 1,
            "Edit(./*)": 1, "Glob(./**)": 1, "mcp__shop_board__list_tickets": 1})
        self.assertTrue({"push", "merge", "deploy", "delete", "never-list"} <= set(proposal["omitted"]))
        self.assertFalse(self.file.exists())
        self.assertEqual(policy.seed(self.home, "shop", user_home=self.user, now=NOW, write=True), proposal)
        self.assertEqual(set(policy.show(self.home, "shop")["agent"]["allow"]), set(proposal["proposed"]["agent"]))
        for text in (json.dumps(proposal), self.file.read_text(encoding="utf-8"),
                     (self.policies / "log.md").read_text(encoding="utf-8")):
            self.assertNotIn("private-", text)
            self.assertNotIn("123", text)
