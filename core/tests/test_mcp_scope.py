"""Tests for the MCP scoping: core/lib/mcp_scope.py, core/bin/mcp-guard.py and `cos mcp install`.
No Claude session and no MCP call: the hook is fed sample payloads.
Run: python3 -m unittest discover -s core/tests"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core" / "lib"))

import initiative as ini_lib  # noqa: E402
import mcp_scope  # noqa: E402

_spec = importlib.util.spec_from_file_location("cos", ROOT / "core" / "bin" / "cos.py")
cos = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cos)

GUARD = ROOT / "core" / "bin" / "mcp-guard.py"
SEND, READ = "slack_send_message", "slack_read_channel"
SLACK = mcp_scope.PRESETS["slack"]
SCOPED = ('[scoped_mcp]\nslack-shop = "all"\nslack-acme = "read:slack"\n'
          'crm-acme = ["get_contact", "search_contacts"]\n')


def tool(server: str, name: str) -> str:
    return f"mcp__{server}__{name}"


def git(*args, cwd: Path) -> None:
    env = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
           "GIT_AUTHOR_NAME": "Ann", "GIT_AUTHOR_EMAIL": "ann@example.com",
           "GIT_COMMITTER_NAME": "Ann", "GIT_COMMITTER_EMAIL": "ann@example.com"}
    subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True)


class Base(unittest.TestCase):
    """A manager home with shop (its own folder, all three scoped servers), blog (a folder, none) and
    notes (an initiative manager's home only, no initiative.toml)."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(os.path.realpath(self.tmp.name))
        self.home = self.root / "manager"
        self.shop_code, self.blog_code = self.root / "code" / "shop", self.root / "code" / "blog"
        for d in (self.shop_code / "src", self.blog_code, self.home / "initiatives" / "notes"):
            d.mkdir(parents=True)
        (self.home / "manager.toml").write_text(SCOPED)
        self.initiative("shop", f'folder = "{self.shop_code}"\nlauncher = "true"\n'
                                'scoped_mcp = ["slack-shop", "slack-acme", "crm-acme"]\n')
        self.initiative("blog", f'folder = "{self.blog_code}"\nlauncher = "true"\n')

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def initiative(self, name: str, text: str) -> Path:
        notes = self.home / "initiatives" / name
        notes.mkdir(parents=True, exist_ok=True)
        (notes / "initiative.toml").write_text(text + '\n[parts]\nagent = { task = "go" }\n')
        return notes

    def scoped(self, text: str) -> None:
        (self.home / "manager.toml").write_text(text)

    def guard(self, folder: Path, name: str) -> str:
        return mcp_scope.guard(self.home, {"tool_name": name, "cwd": str(folder)})


class Place(Base):
    def test_an_initiative_s_folder_and_below(self) -> None:
        config = mcp_scope.load(self.home)
        self.assertEqual(mcp_scope.place(config, str(self.shop_code / "src")), "shop")
        self.assertEqual(mcp_scope.place(config, str(self.blog_code)), "blog")

    def test_the_manager_home_is_the_manager_and_a_notes_folder_its_initiative(self) -> None:
        config = mcp_scope.load(self.home)
        self.assertEqual(mcp_scope.place(config, str(self.home)), mcp_scope.MANAGER)
        self.assertEqual(mcp_scope.place(config, str(self.home / "briefings")), mcp_scope.MANAGER)
        self.assertEqual(mcp_scope.place(config, str(self.home / "initiatives" / "notes")), "notes")
        self.assertEqual(mcp_scope.place(config, str(self.home / "initiatives" / "shop")), "shop")

    def test_a_folder_nobody_owns(self) -> None:
        other = self.root / "elsewhere"
        other.mkdir()
        self.assertEqual(mcp_scope.place(mcp_scope.load(self.home), str(other)), mcp_scope.NOBODY)

    def test_a_worktree_anywhere_is_its_repository_s(self) -> None:
        git("init", "-q", cwd=self.shop_code)
        git("commit", "-q", "--allow-empty", "-m", "start", cwd=self.shop_code)
        tree = self.root / "worktrees" / "ticket-1"
        git("worktree", "add", "-q", str(tree), cwd=self.shop_code)
        self.assertEqual(mcp_scope.place(mcp_scope.load(self.home), str(tree)), "shop")

    def test_repos_count_too(self) -> None:
        api = self.root / "code" / "shop-api"
        api.mkdir()
        self.initiative("shop", f'folder = "{self.shop_code}"\nrepos = ["{api}"]\nlauncher = "true"\n')
        self.assertEqual(mcp_scope.place(mcp_scope.load(self.home), str(api)), "shop")


class Access(unittest.TestCase):
    def test_the_values(self) -> None:
        self.assertIsNone(mcp_scope.access("all").read)
        slack = mcp_scope.access("read:slack")
        self.assertEqual((slack.read, slack.hide), (SLACK.read, SLACK.write))
        crm = mcp_scope.access(["get_contact", " search "])
        self.assertEqual((crm.read, crm.hide), (frozenset({"get_contact", "search"}), ()))

    def test_read_needs_its_tools(self) -> None:
        for value, says in (("read", "needs its read tools"), ("read:nope", "no preset 'nope'"),
                            ([], "at least one"), (["mcp__crm__get"], "bare"), ("write", "use \"all\"")):
            with self.assertRaises(ValueError) as caught:
                mcp_scope.access(value)
            self.assertIn(says, str(caught.exception), value)

    def test_the_slack_preset_s_read_and_write_lists_do_not_overlap(self) -> None:
        self.assertFalse(SLACK.read & set(SLACK.write))
        self.assertIn("slack_get_file_upload_url", SLACK.write)


class Decide(Base):
    def test_an_initiative_uses_its_servers_at_their_access(self) -> None:
        self.assertEqual(self.guard(self.shop_code, tool("slack-shop", SEND)), "")
        self.assertEqual(self.guard(self.shop_code, tool("slack-acme", READ)), "")
        self.assertIn("read only", self.guard(self.shop_code, tool("slack-acme", SEND)))

    def test_a_preset_read_server_allows_only_its_read_tools(self) -> None:
        for name in SLACK.write + ("slack_delete_message", "slack_something_new", "authenticate"):
            self.assertIn("read only", self.guard(self.shop_code, tool("slack-acme", name)), name)
        for name in SLACK.read:
            self.assertEqual(self.guard(self.shop_code, tool("slack-acme", name)), "", name)

    def test_a_server_that_is_not_slack_with_its_own_read_list(self) -> None:
        for name in ("get_contact", "search_contacts"):
            self.assertEqual(self.guard(self.shop_code, tool("crm-acme", name)), "", name)
        reason = self.guard(self.shop_code, tool("crm-acme", "update_contact"))
        self.assertIn("crm-acme is read only for shop's sessions", reason)
        self.assertIn("not one of blog's", self.guard(self.blog_code, tool("crm-acme", "get_contact")))

    def test_a_scoped_server_not_in_the_list_is_refused(self) -> None:
        reason = self.guard(self.blog_code, tool("slack-shop", READ))
        self.assertIn("not one of blog's sessions' servers", reason)
        self.assertIn("not one of notes's", self.guard(self.home / "initiatives" / "notes", tool("slack-shop", READ)))

    def test_the_manager_gets_every_server_at_its_access(self) -> None:
        self.assertEqual(self.guard(self.home, tool("slack-shop", SEND)), "")
        self.assertEqual(self.guard(self.home, tool("slack-acme", READ)), "")
        self.assertIn("read only", self.guard(self.home, tool("slack-acme", SEND)))
        self.assertIn("read only", self.guard(self.home, tool("crm-acme", "delete_contact")))

    def test_nobody_s_folder_gets_none_of_the_scoped_servers(self) -> None:
        other = self.root / "elsewhere"
        other.mkdir()
        for name in (tool("slack-shop", READ), tool("slack-acme", READ), tool("crm-acme", "get_contact")):
            self.assertIn("this session's folder is no initiative's", self.guard(other, name), name)
        self.assertEqual(self.guard(other, tool("plane", "create_item")), "")

    def test_an_unlisted_server_is_left_alone_everywhere(self) -> None:
        for folder in (self.home, self.shop_code, self.blog_code, self.root):
            for name in (tool("slack-new", SEND), tool("claude_ai_Slack", SEND), tool("plane", "create_item"),
                         "Bash", "mcp__x"):
                self.assertEqual(self.guard(folder, name), "", (folder, name))

    def test_a_claude_ai_connector_is_scoped_by_its_tool_name(self) -> None:
        self.scoped(SCOPED + 'claude_ai_Slack = "read:slack"\n')
        self.assertIn("not one of shop's", self.guard(self.shop_code, tool("claude_ai_Slack", READ)))
        self.assertIn("read only", self.guard(self.home, tool("claude_ai_Slack", SEND)))
        self.assertEqual(self.guard(self.home, tool("claude_ai_Slack", READ)), "")

    def test_a_server_whose_name_starts_like_another_s(self) -> None:
        self.scoped('[scoped_mcp]\ncrm = "all"\ncrm__eu = ["get"]\n')
        self.initiative("shop", f'folder = "{self.shop_code}"\nscoped_mcp = ["crm"]\n')
        self.assertEqual(self.guard(self.shop_code, tool("crm", "eu_update")), "")
        self.assertIn("not one of shop's", self.guard(self.shop_code, tool("crm__eu", "update")))


class NoConfig(Base):
    def test_no_section_allows_everything_without_reading_the_initiatives(self) -> None:
        self.scoped('[secrets]\nprovider = "none"\n')
        (self.home / "initiatives" / "blog" / "initiative.toml").write_text("folder = \n")
        for name in (tool("slack-shop", SEND), tool("slack-acme", SEND), tool("crm-acme", "x")):
            self.assertEqual(self.guard(self.blog_code, name), "", name)
        self.assertEqual(mcp_scope.hide_args(self.home, "blog"), [])

    def test_an_empty_manager_toml_too(self) -> None:
        self.scoped("")
        self.assertEqual(self.guard(self.root, tool("slack-acme", SEND)), "")


class BadConfig(Base):
    def test_a_read_server_with_no_tools_is_refused_and_only_it(self) -> None:
        self.scoped(SCOPED + 'docs-acme = "read"\n')
        self.initiative("blog", f'folder = "{self.blog_code}"\nscoped_mcp = ["docs-acme"]\n')
        for folder in (self.home, self.blog_code):
            reason = self.guard(folder, tool("docs-acme", "get_page"))
            self.assertIn("refused until its line in the manager's manager.toml [scoped_mcp] is fixed", reason)
            self.assertIn("needs its read tools", reason)
        self.assertEqual(self.guard(self.shop_code, tool("slack-shop", SEND)), "")
        self.assertEqual(mcp_scope.hide_args(self.home, "blog"),
                         ["--disallowedTools=mcp__slack-shop__*,mcp__slack-acme__*,mcp__crm-acme__*,mcp__docs-acme__*"])

    def test_cos_check_says_so(self) -> None:
        self.scoped(SCOPED + 'docs-acme = "read"\n')
        out = io.StringIO()
        with mock.patch("sys.stdout", out):
            rc = cos.Cos(self.home, herdr=object()).check(None)
        self.assertEqual(rc, 1)
        self.assertIn("manager.toml [scoped_mcp]: 1 problem(s):", out.getvalue())
        self.assertIn("docs-acme: \"read\" needs its read tools", out.getvalue())
        self.assertIn("every call to docs-acme is refused", out.getvalue())

    def test_cos_check_is_quiet_about_it_without_a_section(self) -> None:
        self.scoped("")
        out = io.StringIO()
        with mock.patch("sys.stdout", out):
            cos.Cos(self.home, herdr=object()).check(None)
        self.assertNotIn("manager.toml [scoped_mcp]:", out.getvalue())
        self.assertIn("blog: ok", out.getvalue())

    def test_an_initiative_toml_that_can_not_be_read_refuses_the_scoped_servers_only(self) -> None:
        (self.home / "initiatives" / "blog" / "initiative.toml").write_text("folder = \n")
        self.assertIn("blog/initiative.toml can't be read", self.guard(self.shop_code, tool("slack-shop", READ)))
        self.assertEqual(self.guard(self.shop_code, tool("plane", "x")), "")

    def test_a_manager_toml_that_can_not_be_read_refuses_what_reached_the_hook(self) -> None:
        self.scoped("[scoped_mcp\n")
        self.assertIn("can't be read", self.guard(self.shop_code, tool("slack-shop", READ)))
        (self.home / "manager.toml").unlink()
        self.assertIn("can't be read", self.guard(self.shop_code, tool("slack-shop", READ)))

    def test_a_list_that_is_not_a_list(self) -> None:
        self.initiative("blog", f'folder = "{self.blog_code}"\nscoped_mcp = "slack-shop"\n')
        self.assertIn("scoped_mcp must be a list", self.guard(self.home, tool("slack-shop", READ)))


class Hook(Base):
    def run_hook(self, payload, raw: str = ""):
        proc = subprocess.run([sys.executable, str(GUARD), "--home", str(self.home)], capture_output=True,
                              text=True, input=raw or json.dumps(payload), timeout=30)
        return proc.returncode, proc.stdout

    def test_a_refusal_is_a_deny_decision_with_its_reason(self) -> None:
        rc, out = self.run_hook({"tool_name": tool("slack-acme", SEND), "cwd": str(self.shop_code)})
        self.assertEqual(rc, 0)
        decision = json.loads(out)["hookSpecificOutput"]
        self.assertEqual((decision["hookEventName"], decision["permissionDecision"]), ("PreToolUse", "deny"))
        self.assertIn("read only", decision["permissionDecisionReason"])

    def test_an_allowed_call_gets_no_output(self) -> None:
        self.assertEqual(self.run_hook({"tool_name": tool("slack-shop", SEND), "cwd": str(self.shop_code)}), (0, ""))
        self.assertEqual(self.run_hook({"tool_name": tool("plane", "x"), "cwd": str(self.blog_code)}), (0, ""))

    def test_unreadable_input_is_refused(self) -> None:
        rc, out = self.run_hook(None, raw="not json")
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_a_crash_refuses_the_call(self) -> None:
        guard = importlib.util.spec_from_file_location("guard", GUARD)
        mod = importlib.util.module_from_spec(guard)
        guard.loader.exec_module(mod)
        out = io.StringIO()
        with mock.patch.object(mod.mcp_scope, "guard", side_effect=RuntimeError("boom")), \
                mock.patch("sys.stdout", out):
            mod.hook(self.home, io.StringIO(json.dumps({"tool_name": tool("slack-shop", READ)})))
        self.assertIn("boom", json.loads(out.getvalue())["hookSpecificOutput"]["permissionDecisionReason"])

    def explain(self, *args: str) -> str:
        proc = subprocess.run([sys.executable, str(GUARD), "--home", str(self.home), "--explain", *args],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return proc.stdout

    def test_explain(self) -> None:
        out = self.explain(str(self.blog_code), tool("slack-shop", READ), tool("plane", "x"))
        self.assertIn("initiative blog", out)
        self.assertIn("slack-shop: refused", out)
        self.assertIn("any other MCP server: not scoped", out)
        self.assertIn("hidden from the sessions cos starts: mcp__slack-shop__* mcp__slack-acme__* mcp__crm-acme__*", out)
        self.assertIn(f"{tool('slack-shop', READ)}: REFUSED", out)
        self.assertIn(f"{tool('plane', 'x')}: allowed", out)
        out = self.explain(str(self.shop_code))
        self.assertIn("slack-acme: read only (the slack preset's 15 read tools)", out)
        self.assertIn("crm-acme: read only (get_contact, search_contacts)", out)

    def test_explain_with_nothing_scoped(self) -> None:
        self.scoped("")
        self.assertIn("scopes no MCP server", self.explain(str(self.blog_code)))


class Hide(Base):
    def test_servers_not_in_the_list_and_a_preset_s_writes(self) -> None:
        self.assertEqual(mcp_scope.hide_args(self.home, "blog"),
                         ["--disallowedTools=mcp__slack-shop__*,mcp__slack-acme__*,mcp__crm-acme__*"])
        (arg,) = mcp_scope.hide_args(self.home, "shop")
        rules = arg.split("=", 1)[1].split(",")
        self.assertEqual(rules, [tool("slack-acme", t) for t in SLACK.write])

    def test_nothing_to_hide(self) -> None:
        self.scoped('[scoped_mcp]\nslack-shop = "all"\n')
        self.initiative("blog", f'folder = "{self.blog_code}"\nscoped_mcp = ["slack-shop"]\n')
        self.assertEqual(mcp_scope.hide_args(self.home, "blog"), [])

    def test_every_agent_part_cos_starts_gets_them(self) -> None:
        ini = ini_lib.load(self.home, "blog")
        argv = cos.Cos(self.home, herdr=object()).argv(ini, ini.parts["agent"])
        self.assertEqual(argv, ["true", "--disallowedTools=mcp__slack-shop__*,mcp__slack-acme__*,mcp__crm-acme__*"])


class Check(Base):
    def test_cos_check_names_an_unknown_server(self) -> None:
        self.initiative("blog", f'folder = "{self.blog_code}"\nlauncher = "true"\nscoped_mcp = ["slack-blog"]\n')
        problems = ini_lib.load(self.home, "blog").problems
        self.assertEqual(len(problems), 1)
        self.assertIn("slack-blog is not in the manager's manager.toml [scoped_mcp]", problems[0])
        self.assertEqual(ini_lib.load(self.home, "shop").problems, [])


class Install(Base):
    def setUp(self) -> None:
        super().setUp()
        self.settings = self.root / "claude" / "settings.json"
        self.settings.parent.mkdir()
        self.mine = {"model": "x", "hooks": {"PreToolUse": [
            {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo hi"}]}]}}
        self.settings.write_text(json.dumps(self.mine, indent=2) + "\n")

    def install(self, check: bool = False):
        out = io.StringIO()
        rc = cos.mcp_install(self.home, self.settings, check, out)
        return rc, out.getvalue()

    def ours(self):
        entries = json.loads(self.settings.read_text())["hooks"]["PreToolUse"]
        return [e for e in entries if "mcp-guard.py" in e["hooks"][0]["command"]]

    def test_install_adds_the_hook_once_and_shows_the_change(self) -> None:
        self.assertEqual(self.install(check=True)[0], 1)
        rc, out = self.install()
        self.assertEqual(rc, 0)
        self.assertIn('+        "matcher": "^mcp__(crm-acme|slack-acme|slack-shop)__"', out)
        data = json.loads(self.settings.read_text())
        self.assertEqual(data["model"], "x")
        self.assertEqual(data["hooks"]["PreToolUse"][0], self.mine["hooks"]["PreToolUse"][0])
        (entry,) = self.ours()
        self.assertEqual(entry["hooks"][0]["command"],
                         f"python3 {self.home}/core/bin/mcp-guard.py --home {self.home}")
        self.assertEqual(self.install(check=True), (0, f"cos mcp: installed in {self.settings}\n"))

    def test_the_matcher_takes_only_the_scoped_servers(self) -> None:
        self.install()
        pattern = __import__("re").compile(self.ours()[0]["matcher"])
        for name in (tool("slack-shop", SEND), tool("crm-acme", "get_contact")):
            self.assertTrue(pattern.search(name), name)
        for name in (tool("slack-new", SEND), tool("plane", "x"), tool("slack-shopx", SEND), "Bash"):
            self.assertFalse(pattern.search(name), name)

    def test_install_is_idempotent(self) -> None:
        self.install()
        before = self.settings.read_bytes()
        rc, out = self.install()
        self.assertEqual((rc, self.settings.read_bytes()), (0, before))
        self.assertIn("already installed", out)

    def test_a_new_scoped_server_makes_it_stale_and_install_replaces_it(self) -> None:
        self.install()
        self.scoped(SCOPED + 'team-chat = ["read_messages"]\n')
        rc, out = self.install(check=True)
        self.assertEqual(rc, 1)
        self.assertIn("not as it should be now", out)
        self.install()
        (entry,) = self.ours()
        self.assertIn("|team-chat)__", entry["matcher"])

    def test_no_settings_file_yet(self) -> None:
        self.settings.unlink()
        self.assertEqual(self.install()[0], 0)
        self.assertEqual(len(self.ours()), 1)

    def test_settings_it_can_not_read_are_left_alone(self) -> None:
        self.settings.write_text("{ not json")
        rc, out = self.install()
        self.assertEqual((rc, self.settings.read_text()), (1, "{ not json"))
        self.assertIn("left it as it is", out)

    def test_nothing_scoped_installs_nothing_and_checks_clean(self) -> None:
        self.scoped("")
        rc, out = self.install()
        self.assertEqual(rc, 1)
        self.assertIn("nothing to install", out)
        self.assertEqual(self.ours(), [])
        self.assertEqual(self.install(check=True)[0], 0)

    def test_a_hook_left_after_the_config_went_is_reported(self) -> None:
        self.install()
        self.scoped("")
        rc, out = self.install(check=True)
        self.assertEqual(rc, 1)
        self.assertIn("allows everything", out)

    def test_the_settings_path_follows_claude_config_dir(self) -> None:
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.root / "cc")}):
            self.assertEqual(mcp_scope.settings_path(), self.root / "cc" / "settings.json")
        with mock.patch.dict(os.environ, {"HOME": str(self.root)}):
            os.environ.pop("CLAUDE_CONFIG_DIR", None)
            self.assertEqual(mcp_scope.settings_path(), self.root / ".claude" / "settings.json")


if __name__ == "__main__":
    unittest.main()
