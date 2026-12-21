"""The chat end to end: the window's live source (core/herdr/chat/live.js, under the Node stand-ins in
chat_mod/) runs the real chat CLI and attention.py in a fixture home, reads real session records,
and draws what `chat.py read` found; the composer's message reaches the terminal through the real
`say`.

Nothing here touches a real Herdr: the CLI's `hc` and `herdr-app` are a stand-in script that answers
from a JSON file and logs every call, found first on a PATH under a temporary HOME. The records
are chat_read/'s fixtures (made-up content), the same ones test_chat_read.py checks event by event.
Skipped without node. Run: python3 -m pytest -q core/tests/test_chat_e2e.py"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core/lib"))

import attention
import hub
from chat import owner

FIXTURES = ROOT / "core/tests/chat_read"
HARNESS = ROOT / "core/tests/chat_mod/harness.mjs"
NODE = shutil.which("node")
MGR = "5a1e0000-0000-4000-8000-000000000001"
SHOP = "5a1e0000-0000-4000-8000-000000000002"
WORKER = "01912345-1234-7123-8123-123456789abc"
AD_HOC = "5a1e0000-0000-4000-8000-000000000003"
PI_WORKER = "5a1e0000-0000-4000-8000-000000000004"
HOME_CWD, SHOP_CWD = "/work/ann/home", "/work/ann/shop"
DROP = ("CLAUDE", "HERDR_", "HC_", "MANAGER_HOME", "COS_")

# Herdr for the CLI: `herdr-app ls`, `hc ls | get | send`, answered from world.json; anything else
# fails. Every call is logged, so a test sees exactly what reached "the terminals".
STAND_IN = """#!{python}
import json, sys
from pathlib import Path

world = json.loads(Path({world!r}).read_text(encoding="utf-8"))
name, args = Path(sys.argv[0]).name, sys.argv[1:]
with open(world["log"], "a", encoding="utf-8") as log:
    log.write(json.dumps([name, *args]) + "\\n")
if name == "herdr-app" and args == ["ls"]:
    out = {{"spaces": world["spaces"]}}
elif name == "hc" and args[:2] == ["ls", "--json"]:
    out = {{"terminals": [t for t in world["terminals"] if "--label" not in args or t["address"] in world["labels"]]}}
elif name == "hc" and args[:1] == ["get"]:
    terminal = next(t for t in world["terminals"] if t["address"] == args[1])
    labels = world["labels"].get(args[1], {{}})
    if args[1] == world.get("switch_on_second_get"):
        calls = [json.loads(line) for line in Path(world["log"]).read_text().splitlines()]
        if calls.count([name, *args]) > 1:
            labels = {{**labels, "cos.session": world["next_session"]}}
    out = {{"labels": labels, "address": terminal["address"], "state": terminal["state"], "cwd": terminal["cwd"],
           "status": {{"app": terminal["agent"], "state": "working" if args[1] == "t1" else "idle"}}}}
elif name == "hc" and args == ["connect"]:
    request = json.loads(sys.stdin.readline())
    assert request["method"] == "doc.get"
    out = {{"result": {{"value": {{"spaces": world["spaces"]}}}}}}
elif name == "herdr-app" and args[0] == "do":
    command, data = args[1], json.loads(args[2])
    if command == "tab.new":
        tabs = next(s["tabs"] for s in world["spaces"] if s["id"] == data["space"])
        tabs.append({{"name": data["name"], "id": f"chat-{{len(tabs)}}", "terminals": [],
                     "root": {{"type": "block", "id": f"p-{{len(tabs)}}",
                               "content": {{"mod": data["mod"], "props": data["props"]}}}}}})
    elif command == "tab.close":
        for space in world["spaces"]:
            space["tabs"] = [t for t in space["tabs"] if t["id"] != data["id"]]
    else:
        assert command in ("tab.move", "tab.select")
    Path({world!r}).write_text(json.dumps(world))
    out = {{"ok": True}}
elif name == "hc" and args[:1] == ["send"]:
    out = {{"ok": True}}
else:
    out = {{"error": "the stand-in does not do that"}}
print(json.dumps(out))
sys.exit(1 if "error" in out else 0)
"""


@unittest.skipUnless(NODE, "node isn't on PATH: the window runs under Node")
class EndToEnd(unittest.TestCase):
    """A manager home with chat on: the manager (Claude Code, working) and shop's initiative manager
    (pi, idle) are live with their records; blog has none. Two Attention items are open."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.home, self.user, self.herdr, self.run_dir = root / "home", root / "user", root / "herdr", root / "run"
        self.log = root / "herdr-calls.jsonl"
        self.make_home()
        self.make_records()
        self.make_herdr(root)
        self.token = attention.read_token(attention.make_token(self.herdr / attention.TOKEN))
        owner.record(self.home, self.herdr)  # as install-mod leaves it: this Herdr home is the window's
        self.read_token = attention.read_token(self.herdr / owner.READ_FILE)
        queue = attention.queue_dir(self.home)
        queue.mkdir()
        fields = {
            "kind": "decision",
            "about": "Mugs sell out.",
            "decide": "Raise it or keep it.",
            "options": ["Raise", "Keep"],
        }
        attention.raise_item(
            queue,
            {**fields, "key": "price-check", "title": "Raise the mug price?"},
            {"raised_by": "t1", "role": "manager", "session": MGR},
        )
        attention.raise_item(
            queue,
            {**fields, "key": "discount", "title": "Discount mugs?"},
            {"raised_by": "t2", "role": "initiative-manager", "initiative": "shop", "session": SHOP},
        )
        bus = self.home / ".signals/bus/log"
        bus.mkdir(parents=True)
        shutil.copy(FIXTURES / "bus-2026-12.jsonl", bus / "2026-12.jsonl")
        bin_dir = self.user / ".local/bin"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(DROP)}
        self.env.update(
            HOME=str(self.user),
            HERDR_APP_HOME=str(self.herdr),
            XDG_RUNTIME_DIR=str(self.run_dir),
            PATH=os.pathsep.join([str(bin_dir), os.environ.get("PATH", "")]),
        )

    def make_home(self) -> None:
        for name, toml in (
            ("shop", 'launcher = "sh -l"\n[parts]\nmanager = { tab = "im" }\n'),
            ("blog", 'launcher = "sh -l"\n'),
        ):
            (self.home / "initiatives" / name).mkdir(parents=True)
            (self.home / "initiatives" / name / "initiative.toml").write_text(toml, encoding="utf-8")
        (self.home / "manager.toml").write_text("[chat]\nenabled = true\n", encoding="utf-8")
        (self.home / "core").symlink_to(ROOT / "core")

    def make_records(self) -> None:
        claude = self.user / ".claude/projects/-work-ann-home" / f"{MGR}.jsonl"
        pi = self.user / ".pi/agent/sessions/--work-ann-shop--" / f"2026-11-30T10-00-00-000Z_{SHOP}.jsonl"
        for source, target in (("claude.jsonl", claude), ("pi.jsonl", pi)):
            target.parent.mkdir(parents=True)
            shutil.copy(FIXTURES / source, target)
        self.claude_folder = claude.parent
        sessions = self.run_dir / "cos-hub" / "sessions"
        sessions.mkdir(parents=True)
        (sessions / "t2").write_text(SHOP + "\n", encoding="utf-8")  # pi's bridge agrees on its session

    def make_herdr(self, root: Path) -> None:
        self.herdr.mkdir()
        (self.herdr / "cos-home").write_text(f"{self.home}\n", encoding="utf-8")
        world = {
            "log": str(self.log),
            "spaces": [
                {
                    "name": hub.MANAGER_SPACE,
                    "id": "s-mgr",
                    "tabs": [
                        {
                            "name": hub.MANAGER_TAB,
                            "id": "tab-t1",
                            "terminals": [{"terminal": "t1", "app": "claude-code", "status": "working"}],
                        }
                    ],
                },
                {
                    "name": "shop",
                    "id": "s-shop",
                    "tabs": [
                        {"name": "im", "id": "tab-t2", "terminals": [{"terminal": "t2", "app": "pi", "status": "idle"}]}
                    ],
                },
            ],
            "terminals": [
                {"address": "t1", "state": "live", "agent": "claude-code", "cwd": HOME_CWD},
                {"address": "t2", "state": "live", "agent": "pi", "cwd": SHOP_CWD},
            ],
            "labels": {
                "t1": {"cos": "1", "cos.role": "manager", "cos.session": MGR},
                "t2": {"cos": "1", "cos.role": "initiative-manager", "cos.initiative": "shop", "cos.session": SHOP},
            },
        }
        self.world_path = root / "world.json"
        self.world_path.write_text(json.dumps(world), encoding="utf-8")
        bin_dir = self.user / ".local/bin"
        bin_dir.mkdir(parents=True)
        script = STAND_IN.format(python=sys.executable, world=str(root / "world.json"))
        for name in ("hc", "herdr-app"):
            (bin_dir / name).write_text(script, encoding="utf-8")
            (bin_dir / name).chmod(0o755)

    def window(self, scenario: str, *props: str) -> dict:
        r = subprocess.run(
            [str(NODE), str(HARNESS), scenario, str(self.herdr), *props],
            capture_output=True,
            text=True,
            timeout=120,
            env=self.env,
            check=False,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["errors"], [])
        self.assertIsNone(out["problem"])
        return out

    def cli(self, *args: str, stdin: str = "", code: int = 0) -> dict:
        r = subprocess.run(
            [sys.executable, str(self.home / "core/bin/chat.py"), "--home", str(self.home), *args, "--json"],
            input=stdin,
            capture_output=True,
            text=True,
            timeout=60,
            env=self.env,
            check=False,
        )
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return json.loads(r.stdout)

    def herdr_calls(self) -> list[list[str]]:
        text = self.log.read_text(encoding="utf-8") if self.log.exists() else ""
        return [json.loads(line) for line in text.splitlines()]

    def test_the_window_draws_what_the_real_read_found(self) -> None:
        read = self.cli("read", "manager", "--read-token-stdin", stdin=f"{self.read_token}\n")
        self.assertEqual((read["state"], read["detail"], read["session"]), ("running", "full", MGR))
        out = self.window("real")
        self.assertEqual(
            [c[:4] for c in out["setup"]],
            [
                ["chat.py", "--home", str(self.home), "version"],
                ["chat.py", "--home", str(self.home), "threads"],
                ["attention.py", "list", "--json"],
                ["chat.py", "--home", str(self.home), "read"],
            ],
        )
        # The read token reaches the real CLI on its stdin (sh opens its file), and is on no command line.
        self.assertEqual(out["setup"][-1][-1], "--read-token-stdin")
        self.assertEqual(set(out["piped"]), {str(self.herdr / owner.READ_FILE)})
        self.assertFalse([c for c in out["setup"] if any(self.read_token in a for a in c)])
        self.assertEqual(out["selected"], "manager")
        texts = out["texts"]
        events = read["events"]
        for e in events:
            if e["type"] in ("owner", "assistant"):
                self.assertIn(e["text"], texts)  # every turn, as the CLI read it
            elif e["type"] in ("hub_in", "hub_out"):  # the same card both ways: its title and its body
                self.assertIn(e["title"], texts)
                self.assertIn(e["body"], texts)
            elif e["type"] == "notice":
                self.assertIn(e["text"], texts)
        shown = next(e for e in events if e["type"] == "blocks")
        self.assertIn(shown["blocks"][1]["title"], texts)  # the chart a `show` call placed
        # Its attention block (the third) is drawn as the item's card, with the item's buttons, in the reply.
        self.assertTrue([i for i in out["ids"] if i.startswith("b-e-") and i.endswith(f"-{len(shown['blocks'])}-o-0")])
        self.assertIn("Raise the mug price?", texts)
        self.assertIn("2 tool calls", texts)  # the trace, folded, from the steps
        self.assertIn(str(self.claude_folder), out["watched"])  # the record's folder, as read names it
        self.assertIn(str(attention.queue_dir(self.home)), out["watched"])
        self.assertFalse([t for t in texts if t.startswith("The conversation is hidden")])
        self.assertFalse([c for c in out["setup"] if any(a.startswith("--panel-token") for a in c)])  # reading only
        # The `send` the hub refused is drawn as not sent; the shown text lost its lone surrogate (the
        # record holds one, which no read could print as UTF-8) and its bidi override.
        self.assertEqual(texts.count("not sent: the hub refused it"), 1)
        self.assertIn("Mugs  sold out again.", texts)
        self.assertFalse(
            [c for c in self.herdr_calls() if c[:2] not in (["herdr-app", "ls"], ["hc", "ls"], ["hc", "get"])]
        )

    def test_threads_name_the_tab_the_window_selects(self) -> None:
        listed = {t["id"]: t for t in self.cli("threads")["threads"]}
        self.assertEqual([listed[t]["tab_id"] for t in ("manager", "shop", "blog")], ["tab-t1", "tab-t2", ""])
        self.assertEqual(listed["shop"]["tab"], "im")  # the name, where the id is what tab.select takes

    def test_another_thread_reads_its_own_record(self) -> None:
        out = self.window("real-shop")
        self.assertEqual(out["selected"], "shop")
        self.assertIn("The discount is set to 10% on mugs.", out["texts"])  # pi's record, not the manager's
        self.assertNotIn("Orders are up 40% this week.", out["texts"])
        self.assertIn("Discount mugs?", out["texts"])
        self.assertNotIn("Raise the mug price?", out["texts"])

    def test_the_composer_reaches_the_one_terminal_through_say(self) -> None:
        out = self.window("real-say")
        self.assertEqual(out["calls"][-1][:5], ["chat.py", "--home", str(self.home), "say", "shop"])
        self.assertEqual(out["input"], "")  # sent: the box is cleared
        self.assertIsNone(out["note"])
        sends = [c for c in self.herdr_calls() if c[:2] == ["hc", "send"]]
        self.assertEqual(sends, [["hc", "send", "t2", "Ship it today", "--if", "idle", "--json"]])

    def test_a_cards_option_is_answered_through_attention_with_the_token(self) -> None:
        out = self.window("real-answer")
        self.assertEqual(
            out["calls"][:2],
            [
                ["attention.py", "show", "manager.price-check", "--json"],
                [
                    "attention.py",
                    "answer",
                    "manager.price-check",
                    "--data",
                    '{"choice":"Raise"}',
                    f"--panel-token={self.token}",
                ],
            ],
        )
        self.assertIn("You answered “Raise”.", out["texts"])
        found, _ = attention.find(attention.queue_dir(self.home), "manager.price-check")
        self.assertEqual((found.get("status"), found.get("answered_via")), ("answered", "panel"))

    def test_a_relayed_permission_prompt_is_answered_from_the_chat_as_from_the_panel(self) -> None:
        queue = attention.queue_dir(self.home)
        request = {
            "request_id": "abcde",
            "tool_name": "Bash",
            "description": "Tidy the build folder",
            "input_preview": "git push origin --delete release && rm -rf build",
        }
        prompt, _ = attention.raise_relay(queue, request, {"raised_by": "t1", "role": "manager", "session": MGR}, 4242)
        read = self.cli("read", "manager", "--read-token-stdin", stdin=f"{self.read_token}\n")
        card = next(c for c in read["attention"] if c["id"] == prompt)
        self.assertEqual((card["relay"], card["panel_only"]), (True, True))
        out = self.window("real-relay")  # the card shows the exact call, then Allow is clicked
        self.assertTrue(any("git push origin --delete release && rm -rf build" in t for t in out["texts"]))
        self.assertIn(["attention.py", "show", prompt, "--json"], out["setup"])
        answered = [c for c in out["calls"] if c[1] == "answer"]
        self.assertEqual(len(answered), 1)
        self.assertEqual(answered[0][:4], ["attention.py", "answer", prompt, "--data"])
        self.assertTrue(answered[0][-1].startswith("--panel-token="))
        self.assertIn("You answered “Allow”.", out["texts"])
        found, _ = attention.find(queue, prompt)
        self.assertEqual((found.get("status"), found.get("answered_via")), ("answered", "panel"))
        # the verdict its hub hands Claude Code's prompt, as a click in the panel leaves it
        verdicts = list((self.run_dir / "cos-hub").glob(f"{attention.VERDICTS}/*/abcde.json"))
        self.assertEqual(len(verdicts), 1)
        self.assertEqual(json.loads(verdicts[0].read_text())["behavior"], "allow")

    def agent_sessions(self) -> dict:
        world = json.loads(self.world_path.read_text())
        shop = world["spaces"][1]
        shop["tabs"].append({"name": "review", "id": "tab-review", "terminals": []})
        for tab, tid, app, role, sid in [
            (shop["tabs"][1], "t3", "codex", "agent", WORKER),
            (shop["tabs"][1], "t4", "claude-code", "other", AD_HOC),
            (shop["tabs"][1], "t5", "pi", "agent", PI_WORKER),
            (shop["tabs"][1], "t6", "codex", "other", ""),
            (shop["tabs"][1], "t7", "unsupported", "other", AD_HOC),
        ]:
            tab["terminals"].append({"terminal": tid, "app": app, "status": "idle"})
            world["terminals"].append({"address": tid, "state": "live", "agent": app, "cwd": SHOP_CWD})
            world["labels"][tid] = {"cos": "1", "cos.role": role, "cos.session": sid}
        self.world_path.write_text(json.dumps(world))
        codex = self.user / ".codex/sessions/2024/08/05" / f"rollout-test-{WORKER}.jsonl"
        codex.parent.mkdir(parents=True)
        rows = [
            {"type": "session_meta", "payload": {"id": WORKER, "cwd": SHOP_CWD}},
            {"type": "response_item", "payload": {"type": "reasoning", "text": "PRIVATE-REASONING"}},
        ]
        for kind, body in (
            ("UserMessage", "Review mugs\nHerdr launch ID: " + "1" * 32),
            ("AgentMessage", "Worker conversation"),
        ):
            rows.append(
                {
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "item": {
                            "type": kind,
                            "content": [{"type": "text", "text": body}],
                        },
                    },
                }
            )
        codex.write_text("".join(json.dumps(row) + "\n" for row in rows))
        claude = self.user / ".claude/projects/-work-ann-shop" / f"{AD_HOC}.jsonl"
        claude.parent.mkdir(parents=True)
        claude.write_text(
            json.dumps(
                {
                    "type": "assistant",
                    "sessionId": AD_HOC,
                    "cwd": SHOP_CWD,
                    "uuid": "assistant-1",
                    "message": {"content": "Ad hoc conversation"},
                }
            )
            + "\n"
        )
        pi = self.user / ".pi/agent/sessions/--work-ann-shop--" / f"agent_{PI_WORKER}.jsonl"
        pi.write_text((FIXTURES / "pi.jsonl").read_text().replace(SHOP, PI_WORKER))
        hub.save_session(self.run_dir / "cos-hub", "t5", PI_WORKER, hub.PI_SESSIONS)
        return world

    def test_worker_and_ad_hoc_have_separate_chats_and_send_targets(self) -> None:
        self.agent_sessions()
        listed = self.cli("threads")
        worker = f"agent:t3:codex:{WORKER}"
        ad_hoc = f"agent:t4:claude-code:{AD_HOC}"
        pi = f"agent:t5:pi:{PI_WORKER}"
        session_keys = [row["id"] for row in listed["threads"] if row.get("kind") == "session"]
        self.assertEqual(session_keys, [worker, ad_hoc, pi])
        availability = {row["id"]: row.get("chat_unavailable") for row in listed["team"]}
        self.assertEqual(availability["t6"], "No session binding")
        self.assertEqual(availability["t7"], "Unsupported or exited")

        out = self.window("real-agent-team")
        self.assertEqual(out["selected"], "manager")
        self.assertTrue(any(c[3:6] == ["dock", worker, "--focus"] for c in out["calls"]))
        docked = self.cli("dock", worker, "--focus")["docked"]
        ad_hoc_tab = self.cli("dock", "--terminal", "t4", "--focus")["docked"]
        self.assertNotEqual(docked, ad_hoc_tab)

        for key, tid, own, other in (
            (worker, "t3", "Worker conversation", "Ad hoc conversation"),
            (ad_hoc, "t4", "Ad hoc conversation", "Worker conversation"),
            (pi, "t5", "The discount is set to 10% on mugs.", "Worker conversation"),
        ):
            with self.subTest(key=key):
                out = self.window("real-agent-send", key)
                self.assertEqual(out["selected"], key)
                self.assertIn(own, out["texts"])
                self.assertNotIn(other, out["texts"])
                self.assertNotIn("PRIVATE-REASONING", json.dumps(out["texts"]))
                self.assertNotIn("Herdr launch ID", json.dumps(out["texts"]))
                self.assertIn(["pane.focus", {"terminal": tid}], out["runs"])
        sends = [c[2:4] for c in self.herdr_calls() if c[:2] == ["hc", "send"]]
        self.assertEqual(sends, [["t3", "Keep reviewing"], ["t4", "Keep reviewing"], ["t5", "Keep reviewing"]])

        no_token = self.cli("read", worker)
        self.assertEqual((no_token["detail"], no_token["events"]), ("none", []))
        refused = self.cli("say", ad_hoc, "--text=Blocked", code=1)
        self.assertFalse(refused["sent"])
        self.assertTrue(self.cli("dock", "--terminal", "t6", code=1)["error"])
        self.assertTrue(self.cli("dock", "--undock", worker)["closed"])
        self.assertEqual(self.cli("dock", ad_hoc)["docked"], ad_hoc_tab)

    def test_rebound_and_exited_workers_never_use_a_different_conversation(self) -> None:
        world = self.agent_sessions()
        worker = f"agent:t3:codex:{WORKER}"
        token = f"--panel-token={self.token}"
        world.update(switch_on_second_get="t3", next_session=AD_HOC)
        self.world_path.write_text(json.dumps(world))
        self.log.write_text("")
        send = self.cli("say", worker, token, "--text=Do not send", code=1)
        self.assertIn("changed before sending", send["reason"])

        world["labels"]["t3"]["cos.session"] = AD_HOC
        world["terminals"] = [t for t in world["terminals"] if t["address"] != "t4"]
        self.world_path.write_text(json.dumps(world))
        hub.save_session(self.run_dir / "cos-hub", "t5", AD_HOC, hub.PI_SESSIONS)
        for stale in (worker, f"agent:t4:claude-code:{AD_HOC}", f"agent:t5:pi:{PI_WORKER}"):
            out = self.cli("read", stale, "--read-token-stdin", stdin=f"{self.read_token}\n")
            self.assertEqual((out["state"], out["session"], out["events"]), ("stopped", "", []))
            self.assertFalse(self.cli("say", stale, token, "--text=Still do not send", code=1)["sent"])
        self.assertFalse([c for c in self.herdr_calls() if c[:2] == ["hc", "send"]])


if __name__ == "__main__":
    unittest.main()
