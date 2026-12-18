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
    out = {{"labels": world["labels"].get(args[1], {{}}), "state": terminal["state"],
           "status": {{"app": terminal["agent"], "state": "working" if args[1] == "t1" else "idle"}}}}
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
        (root / "world.json").write_text(json.dumps(world), encoding="utf-8")
        bin_dir = self.user / ".local/bin"
        bin_dir.mkdir(parents=True)
        script = STAND_IN.format(python=sys.executable, world=str(root / "world.json"))
        for name in ("hc", "herdr-app"):
            (bin_dir / name).write_text(script, encoding="utf-8")
            (bin_dir / name).chmod(0o755)

    def window(self, scenario: str) -> dict:
        r = subprocess.run(
            [str(NODE), str(HARNESS), scenario, str(self.herdr)],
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

    def cli(self, *args: str, stdin: str = "") -> dict:
        r = subprocess.run(
            [sys.executable, str(self.home / "core/bin/chat.py"), "--home", str(self.home), *args, "--json"],
            input=stdin,
            capture_output=True,
            text=True,
            timeout=60,
            env=self.env,
            check=False,
        )
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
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

    def test_a_relayed_permission_prompt_is_never_answered_from_the_chat(self) -> None:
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
        out = self.window("real-relay")  # no button is drawn; a click on its card all the same
        self.assertFalse([i for i in out["ids"] if i.startswith(f"card-{prompt}-o-")])
        self.assertIn(
            "It is a permission prompt: answer it in the Attention panel, where the call is shown.", out["texts"]
        )
        self.assertEqual(out["calls"], [["attention.py", "show", prompt, "--json"]])  # checked, never answered
        found, _ = attention.find(queue, prompt)
        self.assertEqual(found.get("status"), "open")
        self.assertEqual(list((self.run_dir / "cos-hub").glob(f"{attention.VERDICTS}/*/abcde.json")), [])  # no verdict


if __name__ == "__main__":
    unittest.main()
