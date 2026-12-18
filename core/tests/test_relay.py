"""Tests for the permission relay: Claude Code's permission prompts raised in Attention by the hub
(core/bin/cos-mcp.py), answered only by the panel's click (core/lib/attention.py, the panel's token),
and sent back as the prompt's verdict once. The stand-in Herdr from test_cos; temp homes only.
Run: python3 -m unittest discover -s core/tests"""

from __future__ import annotations

import io
import json
import os
import stat
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core" / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import attention  # noqa: E402
from test_attention import AttentionBase, cli, cli_run  # noqa: E402
from test_cos_mcp import cos_mcp  # noqa: E402

MERGE_CMD = "gh pr merge 31 --merge --match-head-commit 0a1b2c3"


def request(rid: str = "abcde", command: str = MERGE_CMD, description: str = "Merge PR 31 into main") -> dict:
    return {"jsonrpc": "2.0", "method": cos_mcp.PERMISSION_REQUEST,
            "params": {"request_id": rid, "tool_name": "Bash", "description": description,
                       "input_preview": json.dumps({"command": command})}}


class RelayBase(AttentionBase):
    """shop's initiative manager (t2) on the channel, its Herdr home (and so the panel's token) in
    a temp folder."""

    def setUp(self) -> None:
        super().setUp()
        self.herdr_home = Path(self.tmp.name) / "herdr"
        self.herdr_home.mkdir()
        env = mock.patch.dict(os.environ, {"HERDR_APP_HOME": str(self.herdr_home), "MANAGER_HOME": str(self.home)})
        env.start()
        self.addCleanup(env.stop)
        self.token = attention.read_token(attention.make_token())
        self.out = io.StringIO()
        self.srv = cos_mcp.Server(self.hub(self.shop, "t2"), out=self.out)

    def verdicts(self):
        return [m["params"] for m in map(json.loads, self.out.getvalue().splitlines())
                if m.get("method") == "notifications/claude/channel/permission"]

    def panel(self, id: str, choice: str = "Allow", token: str = "", drop: bool = False) -> dict:
        tok = ["--panel-token", token if token else self.token] if token is not None else []
        args = ["drop", id] if drop else ["answer", id, "--data", json.dumps({"choice": choice})]
        return json.loads(cli_run(*args, *tok)[1])

    def closed(self):
        return attention.closed_items(self.queue)


class Raising(RelayBase):
    def test_the_hub_declares_the_relay_only_on_the_channel(self) -> None:
        init = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
        self.assertIn("claude/channel/permission", self.srv.handle(init)["result"]["capabilities"]["experimental"])
        quiet = cos_mcp.Server(self.hub(self.shop, "t2", channel=False), out=io.StringIO())
        self.assertNotIn("claude/channel/permission", quiet.handle(init)["result"]["capabilities"]["experimental"])
        self.assertIsNone(quiet.handle(request()))
        self.assertEqual(attention.items(self.queue), [])

    def test_a_request_becomes_an_approve_item_showing_the_exact_call(self) -> None:
        self.assertIsNone(self.srv.handle(request()))            # a notification: no reply
        [i] = attention.items(self.queue)
        self.assertEqual((i["id"], i["kind"], i["options"], i["raised_by"]),
                         ("shop.permission-abcde", "approve", ["Allow", "Deny"], "t2"))
        self.assertEqual(i["relay"]["request_id"], "abcde")
        self.assertEqual(i["title"], "Allow Bash: Merge PR 31 into main")
        _, body = attention.load(self.queue, i["id"])
        self.assertIn(MERGE_CMD, body)

    def test_a_request_that_is_not_claude_code_s_is_not_raised(self) -> None:
        bad = request()
        bad["params"]["request_id"] = "../x"
        self.srv.handle(bad)
        self.assertEqual(attention.items(self.queue), [])

    def test_no_agent_raises_or_updates_a_relay_key(self) -> None:
        self.srv.handle(request())
        with self.assertRaises(cos_mcp.Refused) as cm:
            self.raise_as("t2", agent=False, key="permission-abcde")
        self.assertIn("the hub's", str(cm.exception))


class Opting(RelayBase):
    """Only the prompts manager.toml's [attention] relay names are relayed (default: merges)."""

    def server(self, relay: str = "") -> "cos_mcp.Server":
        text = '[instance]\nkind = "manager"\n' + (f"[attention]\nrelay = {relay}\n" if relay else "")
        (self.home / "manager.toml").write_text(text, encoding="utf-8")
        return cos_mcp.Server(self.hub(self.shop, "t2"), out=self.out)

    def test_by_default_only_a_merge_is_relayed(self) -> None:
        self.srv.handle(request("fghij", "npm test"))
        self.srv.handle(request("klmno", "git push origin main"))
        self.assertEqual(attention.items(self.queue), [])
        self.srv.handle(request("pqrst", "cd ~/src/shop && gh pr merge 31 --merge"))
        self.assertEqual([i["id"] for i in attention.items(self.queue)], ["shop.permission-pqrst"])

    def test_another_tool_is_not_relayed(self) -> None:
        r = request()
        r["params"]["tool_name"] = "Write"
        self.srv.handle(r)
        self.assertEqual(attention.items(self.queue), [])

    def test_an_empty_list_turns_it_off_and_declares_nothing(self) -> None:
        srv = self.server("[]")
        init = srv.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertEqual(init["result"]["capabilities"]["experimental"], {"claude/channel": {}})
        srv.handle(request())
        self.assertEqual(attention.items(self.queue), [])

    def test_the_list_names_what_is_relayed(self) -> None:
        srv = self.server('["Write", "Bash(npm run deploy:*)"]')
        srv.handle(request("fghij", "npm run deploy -- --prod"))
        srv.handle(request("klmno"))                             # a merge, not in this list
        w = request("pqrst", "")
        w["params"].update(tool_name="Write", input_preview='{"file_path": "/x/a.md"}')
        srv.handle(w)
        self.assertEqual(sorted(i["id"] for i in attention.items(self.queue)),
                         ["shop.permission-fghij", "shop.permission-pqrst"])

    def test_a_bad_list_relays_nothing_and_says_why(self) -> None:
        err = io.StringIO()
        with mock.patch("sys.stderr", err):
            srv = self.server('["Edit(*.md)"]')
        self.assertIn("Bash(<command pattern>)", err.getvalue())
        srv.handle(request())
        self.assertEqual(attention.items(self.queue), [])

    def test_matching(self) -> None:
        rules = ["Bash(gh pr merge *)"]
        for preview, want in (
                (json.dumps({"command": "gh pr merge 31"}), True),
                (json.dumps({"command": "gh pr merge"}), True),
                (json.dumps({"command": "gh  pr   merge 31"}), True),           # spaces folded
                (json.dumps({"command": "git fetch && gh pr merge 31; git pull"}), True),
                (json.dumps({"command": "gh pr view 31 | grep merge"}), False),
                (json.dumps({"command": "gh pr mergeable 31"}), False),
                (json.dumps({"command": "echo gh pr merge 31"}), False),
                ('{"command": "gh pr merge 31 --body \"' + "x" * 50, True),   # cut short
                ("gh pr merge 31", True)):                                    # not JSON at all
            self.assertEqual(bool(attention.relay_match(rules, "Bash", preview)), want, preview)
        self.assertTrue(attention.relay_match(["Bash(gh pr merge:*)"], "Bash", '{"command": "gh pr merge 3"}'))
        self.assertEqual(attention.relay_match(["Write"], "Write", "{}"), "Write")
        self.assertEqual(attention.relay_match([], "Bash", '{"command": "gh pr merge 3"}'), "")

    def test_manager_toml_without_it_is_the_default(self) -> None:
        self.assertEqual(attention.relay_rules(self.home), ["Bash(gh pr merge *)"])
        (self.home / "manager.toml").write_text('[attention]\nrelay = []\n', encoding="utf-8")
        self.assertEqual(attention.relay_rules(self.home), [])
        (self.home / "manager.toml").write_text('[attention]\nrelay = "Bash(x)"\n', encoding="utf-8")
        with self.assertRaises(ValueError):
            attention.relay_rules(self.home)


class Answering(RelayBase):
    def setUp(self) -> None:
        super().setUp()
        self.srv.handle(request())
        self.id = "shop.permission-abcde"

    def test_the_panel_s_allow_is_sent_once(self) -> None:
        out = self.panel(self.id, "Allow")
        self.assertIn("allow", out["ok"])
        self.srv.hub.relay_pass()
        self.srv.hub.relay_pass()
        self.assertEqual(self.verdicts(), [{"request_id": "abcde", "behavior": "allow"}])
        [c] = self.closed()
        self.assertEqual((c["status"], c["answered_via"], c["decided_by"]), ("answered", "panel", "owner"))
        self.assertEqual(self.queued("t2"), [])                  # no answer message to relay: the verdict is it

    def test_deny_and_drop_both_deny(self) -> None:
        self.panel(self.id, "Deny")
        self.srv.handle(request("fghij"))
        self.panel("shop.permission-fghij", drop=True)
        self.srv.hub.relay_pass()
        self.assertEqual(self.verdicts(), [{"request_id": "abcde", "behavior": "deny"},
                                           {"request_id": "fghij", "behavior": "deny"}])

    def test_answered_in_the_terminal_the_item_goes_without_a_verdict(self) -> None:
        self.herdr.statuses["t2"] = "blocked"
        self.srv.hub.relay_pass()
        self.herdr.statuses["t2"] = "working"
        self.srv.hub.relay_pass()
        self.assertTrue(attention.path_of(self.queue, self.id).is_file())     # one pass isn't enough
        self.srv.hub.relay_pass()
        self.assertEqual(attention.items(self.queue), [])
        [c] = self.closed()
        self.assertEqual((c["status"], c["decided_by"], c["answer"]["note"]),
                         ("dropped", "hub", "Terminal prompt cleared. No verdict was observed."))
        self.assertEqual(self.verdicts(), [])

    def test_never_seen_blocked_it_stays(self) -> None:
        for _ in range(4):
            self.srv.hub.relay_pass()
        self.assertTrue(attention.path_of(self.queue, self.id).is_file())

    def test_the_session_ending_takes_its_items(self) -> None:
        self.srv.serve([])
        self.assertEqual(attention.items(self.queue), [])
        self.assertEqual(self.closed()[0]["answer"]["note"], "Its session ended before it was answered.")

    def test_a_dead_hub_s_items_are_swept(self) -> None:
        path = attention.path_of(self.queue, self.id)
        item, body = attention.load(self.queue, self.id)
        attention.write(path, {**{k: v for k, v in item.items() if k in attention.FIELDS},
                               "relay": {**item["relay"], "pid": 999999999}}, body)
        stale = attention.verdict_dir(self.spool.root, 999999999)
        stale.mkdir(parents=True)
        (stale / "abcde.json").write_text("{}")
        other = cos_mcp.Server(self.hub(self.home, "t1"), out=io.StringIO())
        other.hub.relay_pass()
        self.assertEqual(attention.items(self.queue), [])
        self.assertFalse(stale.exists())

    def test_discuss_does_not_ask_the_blocked_agent_to_change_it(self) -> None:
        attention.discuss(self.home, self.queue, self.id, self.herdr, self.spool)
        self.assertEqual(self.queued("t2"), [])


class Waiting(RelayBase):
    """An agent stopped at a dialog nothing relays: its hub raises one item after a minute, and takes
    it away once the agent has moved on."""

    def setUp(self) -> None:
        super().setUp()
        self.now = 1000.0
        self.h = self.srv.hub
        self.h.clock = lambda: self.now
        self.herdr.screens["t2"] = "\x1b[1mWhich color?\x1b[0m\n\n  1. Blue\n  2. Red\n"
        self.id = "shop.waiting-t2"

    def look(self, status: str, after: float = 5.0) -> None:
        self.now += after
        self.herdr.statuses["t2"] = status
        self.h.waiting_pass()

    def test_a_minute_blocked_raises_one_item(self) -> None:
        self.look("blocked")
        self.look("blocked", 55)
        self.assertEqual(attention.items(self.queue), [])        # not yet: 55 s
        self.look("blocked")
        [i] = attention.items(self.queue)
        self.assertEqual((i["id"], i["kind"], i["raised_by"]), (self.id, "question", "t2"))
        self.assertIn("is waiting on you in its terminal", i["title"])
        _, body = attention.load(self.queue, self.id)
        self.assertIn("Which color?", body)
        self.assertIn("2. Red", body)
        self.assertNotIn("\x1b", body)
        for _ in range(5):
            self.look("blocked")
        self.assertEqual(len(attention.items(self.queue)), 1)    # one per agent, kept

    def test_visible_codex_command_approval_surfaces_on_the_first_blocked_poll(self) -> None:
        screen = (
            "An unrelated earlier message\n"
            "  Would you like to run the following command?\n\n"
            "  Environment: local\n"
            "  Reason: Check the sample version.\n"
            "  $ git --version\n"
            "\u203a 1. Yes, proceed (y)\n"
            "  2. Yes, and don't ask again (p)\n"
            "  3. No, and tell Codex what to do differently (esc)\n"
            "  Press enter to confirm or esc to cancel\n"
        )
        self.herdr.screens["t2"] = screen
        with mock.patch.object(self.herdr, "get", return_value={"status": {"app": "codex", "state": "blocked"}}):
            self.look("blocked")
            [item] = attention.items(self.queue)
            self.assertEqual(item["id"], self.id)
            self.assertIn("Codex command approval", item["title"])
            self.assertEqual(item["options"], [])
            _, body = attention.load(self.queue, self.id)
            self.assertIn("$ git --version", body)
            self.assertIn("Reason: Check the sample version.", body)
            self.assertNotIn("An unrelated earlier message", body)
            self.assertNotIn("don't ask again", body)
            self.herdr.screens["t2"] = screen.replace("git --version", "python3 --version")
            self.look("blocked")
            [updated] = attention.items(self.queue)
            self.assertEqual(updated["id"], self.id)
            _, body = attention.load(self.queue, self.id)
            self.assertIn("$ python3 --version", body)
        self.look("working")
        self.look("working")
        self.assertEqual(attention.items(self.queue), [])
        self.assertEqual(self.herdr.keyed, [])
        self.assertEqual(self.herdr.sent, [])

    def test_unconfirmed_codex_approval_does_not_get_a_fast_item(self) -> None:
        self.herdr.screens["t2"] = "Would you like to run the following command?\n$ echo probe\n"
        with mock.patch.object(self.herdr, "get", return_value={"status": {"app": "codex", "state": "blocked"}}):
            self.look("blocked")
        self.assertEqual(attention.items(self.queue), [])

    def test_idle_at_its_prompt_is_not_waiting(self) -> None:
        for _ in range(30):
            self.look("idle")
        self.assertEqual(attention.items(self.queue), [])

    def test_it_looks_at_most_every_few_seconds(self) -> None:
        self.look("blocked")
        self.look("blocked", 61)
        self.herdr.statuses["t2"] = "working"
        self.now += 1
        self.h.waiting_pass()
        self.h.waiting_pass()
        self.assertEqual(len(attention.items(self.queue)), 1)

    def test_answered_in_the_terminal_it_goes(self) -> None:
        self.look("blocked")
        self.look("blocked", 60)
        self.look("working")
        self.assertEqual(len(attention.items(self.queue)), 1)    # one look isn't enough
        self.look("working")
        self.assertEqual(attention.items(self.queue), [])
        [c] = self.closed()
        self.assertEqual((c["status"], c["decided_by"], c["answer"]["note"]),
                         ("dropped", "hub", "Terminal prompt cleared. No verdict was observed."))

    def test_a_relayed_prompt_already_says_it(self) -> None:
        self.srv.handle(request())
        self.look("blocked")
        self.look("blocked", 120)
        self.assertEqual([i["id"] for i in attention.items(self.queue)], ["shop.permission-abcde"])

    def test_the_owner_s_drop_closes_it_tells_nobody_and_it_isn_t_raised_again(self) -> None:
        self.look("blocked")
        self.look("blocked", 60)
        said = self.panel(self.id, drop=True)
        self.assertIn("Sent to nobody", json.dumps(said))
        self.assertEqual(self.queued("t2"), [])
        self.assertEqual(self.queued("t1"), [])
        for _ in range(20):
            self.look("blocked")
        self.assertEqual(attention.items(self.queue), [])        # the same spell: not again
        self.look("working")
        self.look("blocked")
        self.look("blocked", 60)
        self.assertEqual(len(attention.items(self.queue)), 1)    # a new spell

    def test_discuss_shows_it_and_tells_the_agent_nothing(self) -> None:
        self.look("blocked")
        self.look("blocked", 60)
        attention.discuss(self.home, self.queue, self.id, self.herdr, self.spool)
        self.assertEqual(self.queued("t2"), [])

    def test_submit_closes_it_too(self) -> None:
        self.look("blocked")
        self.look("blocked", 60)
        said = attention.respond(self.home, self.queue, self.id, {"note": "done there"}, False, "panel",
                                 self.herdr, self.spool)
        self.assertIn("Sent to nobody", said)
        self.assertEqual((self.closed()[0]["status"], self.queued("t1")), ("answered", []))

    def test_the_session_ending_takes_it(self) -> None:
        self.look("blocked")
        self.look("blocked", 60)
        self.srv.serve([])
        self.assertEqual(attention.items(self.queue), [])
        self.assertEqual(self.closed()[0]["answer"]["note"], "Its session ended before it was answered.")

    def test_a_dead_hub_s_item_is_swept(self) -> None:
        self.look("blocked")
        self.look("blocked", 60)
        item, body = attention.load(self.queue, self.id)
        attention.write(attention.path_of(self.queue, self.id),
                        {**{k: v for k, v in item.items() if k in attention.FIELDS},
                         "waiting": {"pid": 999999999, "terminal": "t2"}}, body)
        other = cos_mcp.Server(self.hub(self.home, "t1"), out=io.StringIO())
        other.hub.waiting_pass()
        self.assertEqual(attention.items(self.queue), [])


class Forgery(RelayBase):
    def setUp(self) -> None:
        super().setUp()
        self.srv.handle(request())
        self.id = "shop.permission-abcde"

    def test_an_agent_s_answer_tool_never_decides_it(self) -> None:
        for me, home in (("t2", self.shop), ("t1", self.home)):
            with self.assertRaises(cos_mcp.Refused) as cm:
                self.hub(home, me).call("answer", {"id": self.id, "choice": "Allow"})
            self.assertIn("only the owner's click", str(cm.exception))
        self.assertTrue(attention.path_of(self.queue, self.id).is_file())

    def test_the_cli_without_the_token_or_with_another_never_does(self) -> None:
        self.assertIn("only the owner's click", self.panel(self.id, token=None)["error"])
        self.assertIn("only the owner's click", self.panel(self.id, token="f" * 64)["error"])
        self.assertIn("only the owner's click", self.panel(self.id, token=None, drop=True)["error"])
        attention.token_path().unlink()                          # no token at all: nothing matches
        self.assertIn("only the owner's click", self.panel(self.id, token="")["error"])
        self.srv.hub.relay_pass()
        self.assertEqual(self.verdicts(), [])

    def test_a_verdict_written_by_hand_is_not_sent(self) -> None:
        folder = attention.verdict_dir(self.spool.root, self.srv.hub.pid)
        folder.mkdir(parents=True)
        (folder / "abcde.json").write_text(json.dumps({"request_id": "abcde", "behavior": "allow",
                                                       "mac": "0" * 64}))
        (folder / "zzzzz.json").write_text(json.dumps({"request_id": "zzzzz", "behavior": "allow", "mac": "x"}))
        with mock.patch("sys.stderr", io.StringIO()):
            self.srv.hub.relay_pass()
        self.assertEqual(self.verdicts(), [])
        self.assertEqual(list(folder.iterdir()), [])
        self.panel(self.id, "Allow")                             # the real click still works
        self.srv.hub.relay_pass()
        self.assertEqual(self.verdicts(), [{"request_id": "abcde", "behavior": "allow"}])

    def test_a_half_written_verdict_waits(self) -> None:
        folder = attention.verdict_dir(self.spool.root, self.srv.hub.pid)
        folder.mkdir(parents=True)
        (folder / ".tmp-abcde.json").write_text('{"request_id": "abc')
        self.srv.hub.relay_pass()
        self.assertTrue((folder / ".tmp-abcde.json").exists())

    def test_a_verdict_for_another_hub_is_not_this_one_s(self) -> None:
        self.panel(self.id, "Allow")
        self.srv.hub.pid += 1                                    # the session's hub is another process
        self.srv.hub.relay_pass()
        self.assertEqual(self.verdicts(), [])


class Token(RelayBase):
    def test_install_mod_makes_it_owner_only_once(self) -> None:
        attention.token_path().unlink()
        (self.herdr_home / "mods").mkdir()
        cli.install_mod(self.herdr_home / "mods" / "attention")
        path = attention.token_path()
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        first = path.read_text()
        cli.install_mod(self.herdr_home / "mods" / "attention")
        self.assertEqual(path.read_text(), first)

    def test_the_token_command_never_prints_it(self) -> None:
        attention.token_path().unlink()
        rc, out = cli_run("token")
        self.assertEqual(rc, 0)
        self.assertNotIn(attention.read_token(), out)


class OneClick(RelayBase):
    """The merge item the agent raised is replaced by the prompt of the merge it runs."""

    def merge_item(self, key: str = "merge-pr-31", pr: str = "31") -> str:
        h = self.hub(self.shop, "t2", channel=False)
        h.call("raise", {"key": key, "kind": "merge", "title": f"Merge PR #{pr}?", "about": "Checks green.",
                         "decide": "Merge it into main?", "recommendation": "Merge it.",
                         "options": ["Merge it", "Not yet"], "body": "The diff, in short."})
        return f"shop.{key}"

    def test_the_prompt_takes_the_merge_item_s_place(self) -> None:
        old = self.merge_item()
        self.srv.handle(request())
        [i] = attention.items(self.queue)
        self.assertEqual((i["id"], i["title"], i["replaces"], i["recommendation"]),
                         ("shop.permission-abcde", "Merge PR #31?", old, "Merge it."))
        _, body = attention.load(self.queue, i["id"])
        self.assertIn(MERGE_CMD, body)
        self.assertIn("The diff, in short.", body)
        [c] = self.closed()
        self.assertEqual((attention.open_id(c), c["status"], c["answered_via"]), (old, "dropped", "replaced"))
        self.assertEqual(self.queued("t2"), [])
        self.panel(i["id"], "Allow")
        self.srv.hub.relay_pass()
        self.assertEqual(self.verdicts(), [{"request_id": "abcde", "behavior": "allow"}])

    def test_only_the_same_pr_s_item(self) -> None:
        self.merge_item("merge-pr-32", "32")
        self.srv.handle(request())
        self.assertEqual(sorted(i["id"] for i in attention.items(self.queue)),
                         ["shop.merge-pr-32", "shop.permission-abcde"])

    def test_merge_pr(self) -> None:
        for cmd, pr in ((MERGE_CMD, "31"), ("gh pr merge #7 --squash", "7"),
                        ("gh pr merge https://example.com/ann/shop/pull/12 --merge", "12"),
                        ('{"command": "gh pr merge 31"}', "31"), ("cd x && gh pr merge --merge", ""),
                        ("gh pr view 31", "")):
            self.assertEqual(attention.merge_pr(cmd), pr, cmd)


if __name__ == "__main__":
    unittest.main()
