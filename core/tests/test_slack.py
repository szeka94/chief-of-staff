"""Tests for the Slack scoping: core/lib/slack.py, core/bin/slack-guard.py and `cos slack install`.
No Claude session and no Slack call: the hook is fed sample payloads.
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
import slack  # noqa: E402

_spec = importlib.util.spec_from_file_location("cos", ROOT / "core" / "bin" / "cos.py")
cos = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cos)

GUARD = ROOT / "core" / "bin" / "slack-guard.py"
SEND, READ = "slack_send_message", "slack_read_channel"
SLACK = '[slack]\nslack-shop = "write"\nslack-acme = "read"\n'


def tool(server: str, name: str) -> str:
    return f"mcp__{server}__{name}"


def git(*args, cwd: Path) -> None:
    env = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
           "GIT_AUTHOR_NAME": "Ann", "GIT_AUTHOR_EMAIL": "ann@example.com",
           "GIT_COMMITTER_NAME": "Ann", "GIT_COMMITTER_EMAIL": "ann@example.com"}
    subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True)


class Base(unittest.TestCase):
    """A manager home with shop (its own folder, both servers), blog (a folder, none) and notes (an
    initiative manager's home only, no initiative.toml)."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(os.path.realpath(self.tmp.name))
        self.home = self.root / "manager"
        self.shop_code, self.blog_code = self.root / "code" / "shop", self.root / "code" / "blog"
        for d in (self.shop_code / "src", self.blog_code, self.home / "initiatives" / "notes"):
            d.mkdir(parents=True)
        (self.home / "manager.toml").write_text(SLACK)
        self.initiative("shop", f'folder = "{self.shop_code}"\nlauncher = "true"\nslack = ["slack-shop", "slack-acme"]\n')
        self.initiative("blog", f'folder = "{self.blog_code}"\nlauncher = "true"\n')

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def initiative(self, name: str, text: str) -> Path:
        notes = self.home / "initiatives" / name
        notes.mkdir(parents=True, exist_ok=True)
        (notes / "initiative.toml").write_text(text + '\n[parts]\nagent = { task = "go" }\n')
        return notes

    def guard(self, folder: Path, name: str) -> str:
        return slack.guard(self.home, {"tool_name": name, "cwd": str(folder)})


class Place(Base):
    def test_an_initiative_s_folder_and_below(self) -> None:
        config = slack.load(self.home)
        self.assertEqual(slack.place(config, str(self.shop_code / "src")), "shop")
        self.assertEqual(slack.place(config, str(self.blog_code)), "blog")

    def test_the_manager_home_is_the_manager_and_a_notes_folder_its_initiative(self) -> None:
        config = slack.load(self.home)
        self.assertEqual(slack.place(config, str(self.home)), slack.MANAGER)
        self.assertEqual(slack.place(config, str(self.home / "briefings")), slack.MANAGER)
        self.assertEqual(slack.place(config, str(self.home / "initiatives" / "notes")), "notes")
        self.assertEqual(slack.place(config, str(self.home / "initiatives" / "shop")), "shop")

    def test_a_folder_nobody_owns(self) -> None:
        other = self.root / "elsewhere"
        other.mkdir()
        self.assertEqual(slack.place(slack.load(self.home), str(other)), slack.NOBODY)

    def test_a_worktree_anywhere_is_its_repository_s(self) -> None:
        git("init", "-q", cwd=self.shop_code)
        git("commit", "-q", "--allow-empty", "-m", "start", cwd=self.shop_code)
        tree = self.root / "worktrees" / "ticket-1"
        git("worktree", "add", "-q", str(tree), cwd=self.shop_code)
        self.assertEqual(slack.place(slack.load(self.home), str(tree)), "shop")

    def test_repos_count_too(self) -> None:
        api = self.root / "code" / "shop-api"
        api.mkdir()
        self.initiative("shop", f'folder = "{self.shop_code}"\nrepos = ["{api}"]\nlauncher = "true"\n')
        self.assertEqual(slack.place(slack.load(self.home), str(api)), "shop")


class Decide(Base):
    def test_an_initiative_uses_its_servers_at_their_mode(self) -> None:
        self.assertEqual(self.guard(self.shop_code, tool("slack-shop", SEND)), "")
        self.assertEqual(self.guard(self.shop_code, tool("slack-acme", READ)), "")
        self.assertIn("read only", self.guard(self.shop_code, tool("slack-acme", SEND)))

    def test_a_read_server_allows_only_the_read_tools(self) -> None:
        for name in slack.WRITE_TOOLS + ("slack_delete_message", "slack_something_new"):
            self.assertIn("read only", self.guard(self.shop_code, tool("slack-acme", name)), name)
        for name in slack.READ_TOOLS:
            self.assertEqual(self.guard(self.shop_code, tool("slack-acme", name)), "", name)

    def test_a_server_not_in_the_list_is_refused(self) -> None:
        reason = self.guard(self.blog_code, tool("slack-shop", READ))
        self.assertIn("not one of blog's sessions' workspaces", reason)
        self.assertIn("not one of notes's", self.guard(self.home / "initiatives" / "notes", tool("slack-shop", READ)))

    def test_the_manager_gets_every_server_at_its_mode(self) -> None:
        self.assertEqual(self.guard(self.home, tool("slack-shop", SEND)), "")
        self.assertEqual(self.guard(self.home, tool("slack-acme", READ)), "")
        self.assertIn("read only", self.guard(self.home, tool("slack-acme", SEND)))

    def test_nobody_s_folder_reads_every_server(self) -> None:
        other = self.root / "elsewhere"
        other.mkdir()
        self.assertEqual(self.guard(other, tool("slack-shop", READ)), "")
        self.assertIn("read only", self.guard(other, tool("slack-shop", SEND)))

    def test_an_unlisted_slack_server_is_refused_everywhere(self) -> None:
        for folder in (self.home, self.shop_code):
            self.assertIn("not in the manager's manager.toml [slack]", self.guard(folder, tool("slack-new", READ)))
        self.assertIn("[slack]", self.guard(self.home, tool("claude_ai_Slack", READ)))

    def test_other_tools_are_left_alone(self) -> None:
        for name in ("Bash", tool("plane", "create_item"), "mcp__x"):
            self.assertEqual(self.guard(self.blog_code, name), "")

    def test_a_listed_server_without_slack_in_its_name_is_guarded(self) -> None:
        (self.home / "manager.toml").write_text(SLACK + 'team-chat = "read"\n')
        self.assertIn("not one of shop's", self.guard(self.shop_code, tool("team-chat", READ)))


class BadConfig(Base):
    def test_a_bad_mode_refuses_slack_and_says_why(self) -> None:
        (self.home / "manager.toml").write_text('[slack]\nslack-shop = "rw"\n')
        reason = self.guard(self.shop_code, tool("slack-shop", READ))
        self.assertIn("must be \"read\" or \"write\"", reason)
        self.assertEqual(self.guard(self.shop_code, tool("plane", "x")), "")

    def test_no_slack_section_refuses_slack(self) -> None:
        (self.home / "manager.toml").write_text('[secrets]\nprovider = "none"\n')
        self.assertIn("no [slack] section", self.guard(self.home, tool("slack-shop", READ)))

    def test_an_initiative_toml_that_can_not_be_read_refuses_slack(self) -> None:
        (self.home / "initiatives" / "blog" / "initiative.toml").write_text("folder = \n")
        self.assertIn("blog/initiative.toml can't be read", self.guard(self.shop_code, tool("slack-shop", READ)))

    def test_a_slack_list_that_is_not_a_list(self) -> None:
        self.initiative("blog", f'folder = "{self.blog_code}"\nslack = "slack-shop"\n')
        self.assertIn("slack must be a list", self.guard(self.home, tool("slack-shop", READ)))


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

    def test_unreadable_input_is_refused(self) -> None:
        rc, out = self.run_hook(None, raw="not json")
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_a_crash_refuses_slack_only(self) -> None:
        guard = importlib.util.spec_from_file_location("guard", GUARD)
        mod = importlib.util.module_from_spec(guard)
        guard.loader.exec_module(mod)
        for name, refused in ((tool("slack-shop", READ), True), (tool("plane", "x"), False)):
            out = io.StringIO()
            with mock.patch.object(mod.slack, "guard", side_effect=RuntimeError("boom")), \
                    mock.patch("sys.stdout", out):
                mod.hook(self.home, io.StringIO(json.dumps({"tool_name": name})))
            self.assertEqual("boom" in out.getvalue(), refused, name)

    def test_explain(self) -> None:
        proc = subprocess.run([sys.executable, str(GUARD), "--home", str(self.home), "--explain",
                               str(self.blog_code), tool("slack-shop", READ)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0)
        self.assertIn("initiative blog", proc.stdout)
        self.assertIn("slack-shop: refused", proc.stdout)
        self.assertIn("hidden from the sessions cos starts: mcp__slack-shop__* mcp__slack-acme__*", proc.stdout)
        self.assertIn(f"{tool('slack-shop', READ)}: REFUSED", proc.stdout)


class Hide(Base):
    def test_servers_not_in_the_list_and_a_read_server_s_writes(self) -> None:
        self.assertEqual(slack.hide_args(self.home, "blog"), ["--disallowedTools=mcp__slack-shop__*,mcp__slack-acme__*"])
        (arg,) = slack.hide_args(self.home, "shop")
        rules = arg.split("=", 1)[1].split(",")
        self.assertEqual(rules, [tool("slack-acme", t) for t in slack.WRITE_TOOLS])

    def test_nothing_to_hide_or_no_config(self) -> None:
        (self.home / "manager.toml").write_text('[slack]\nslack-shop = "write"\n')
        self.initiative("blog", f'folder = "{self.blog_code}"\nslack = ["slack-shop"]\n')
        self.assertEqual(slack.hide_args(self.home, "blog"), [])
        (self.home / "manager.toml").write_text("")
        self.assertEqual(slack.hide_args(self.home, "shop"), [])

    def test_every_agent_part_cos_starts_gets_them(self) -> None:
        ini = ini_lib.load(self.home, "blog")
        argv = cos.Cos(self.home, herdr=object()).argv(ini, ini.parts["agent"])
        self.assertEqual(argv, ["true", "--disallowedTools=mcp__slack-shop__*,mcp__slack-acme__*"])

    def test_the_read_and_write_lists_do_not_overlap(self) -> None:
        self.assertFalse(slack.READ_TOOLS & set(slack.WRITE_TOOLS))


class Check(Base):
    def test_cos_check_names_an_unknown_server(self) -> None:
        self.initiative("blog", f'folder = "{self.blog_code}"\nlauncher = "true"\nslack = ["slack-blog"]\n')
        problems = ini_lib.load(self.home, "blog").problems
        self.assertEqual(len(problems), 1)
        self.assertIn("slack-blog is not in the manager's manager.toml [slack]", problems[0])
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
        rc = cos.slack_install(self.home, self.settings, check, out)
        return rc, out.getvalue()

    def ours(self):
        entries = json.loads(self.settings.read_text())["hooks"]["PreToolUse"]
        return [e for e in entries if "slack-guard.py" in e["hooks"][0]["command"]]

    def test_install_adds_the_hook_once_and_shows_the_change(self) -> None:
        self.assertEqual(self.install(check=True)[0], 1)
        rc, out = self.install()
        self.assertEqual(rc, 0)
        self.assertIn('+        "matcher": "^mcp__.*[Ss][Ll][Aa][Cc][Kk]"', out)
        data = json.loads(self.settings.read_text())
        self.assertEqual(data["model"], "x")
        self.assertEqual(data["hooks"]["PreToolUse"][0], self.mine["hooks"]["PreToolUse"][0])
        (entry,) = self.ours()
        self.assertEqual(entry["hooks"][0]["command"],
                         f"python3 {self.home}/core/bin/slack-guard.py --home {self.home}")
        self.assertEqual(self.install(check=True), (0, f"cos slack: installed in {self.settings}\n"))

    def test_install_is_idempotent(self) -> None:
        self.install()
        before = self.settings.read_bytes()
        rc, out = self.install()
        self.assertEqual((rc, self.settings.read_bytes()), (0, before))
        self.assertIn("already installed", out)

    def test_a_new_listed_server_makes_it_stale_and_install_replaces_it(self) -> None:
        self.install()
        (self.home / "manager.toml").write_text(SLACK + 'team-chat = "read"\n')
        rc, out = self.install(check=True)
        self.assertEqual(rc, 1)
        self.assertIn("not as it should be now", out)
        self.install()
        (entry,) = self.ours()
        self.assertIn("^mcp__team-chat__", entry["matcher"])

    def test_no_settings_file_yet(self) -> None:
        self.settings.unlink()
        self.assertEqual(self.install()[0], 0)
        self.assertEqual(len(self.ours()), 1)

    def test_settings_it_can_not_read_are_left_alone(self) -> None:
        self.settings.write_text("{ not json")
        rc, out = self.install()
        self.assertEqual((rc, self.settings.read_text()), (1, "{ not json"))
        self.assertIn("left it as it is", out)

    def test_no_slack_config_installs_nothing(self) -> None:
        (self.home / "manager.toml").write_text("")
        rc, out = self.install()
        self.assertEqual(rc, 1)
        self.assertIn("no [slack] section", out)
        self.assertEqual(self.ours(), [])

    def test_the_settings_path_follows_claude_config_dir(self) -> None:
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.root / "cc")}):
            self.assertEqual(slack.settings_path(), self.root / "cc" / "settings.json")
        with mock.patch.dict(os.environ, {"HOME": str(self.root)}), mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CLAUDE_CONFIG_DIR", None)
            self.assertEqual(slack.settings_path(), self.root / ".claude" / "settings.json")


if __name__ == "__main__":
    unittest.main()
