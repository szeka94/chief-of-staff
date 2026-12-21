"""The chat window (core/herdr/chat/): one view with two sources. The live source shows only what the
chat CLI (core/bin/chat.py) reads, writes only through it and through attention.py, and says in plain
words when it can't; the scripted source (props {source: "demo"}, the demo tour's button) stays a
demo. The window runs under Node with stand-ins for Herdr's modules (chat_mod/, on top of
attention_mod/), against CLI answers in chat_mod/fixtures/ written to the spec's JSON shapes.
Skipped without node. Run: python3 -m pytest -q core/tests/test_chat_mod.py"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core/lib"))

import attention
from chat import owner

MOD = ROOT / "core/herdr/chat"
HARNESS = ROOT / "core/tests/chat_mod/harness.mjs"
GOLDEN = ROOT / "core/tests/golden/hub-tools.json"
NODE = shutil.which("node")
HOME = "/srv/cos-home"
ALLOWED_IMPORTS = {
    "gpui-kit", "gpui-base", "herdr", "fs/promises", "os", "./demo.js", "./blocks.js", "./live.js", "./voice.js",
}

# Every reply the scripted source can give: each command, each suggestion, a plain message and a reply to an agent.
REPLIES = """
const demo = await import(process.argv[1]);
const asks = [...demo.COMMANDS.map((c) => c.cmd), ...demo.SUGGESTIONS.map((s) => s.text), "hello", "@shop ok"];
console.log(JSON.stringify(asks.map((ask, n) => ({ ask, reply: demo.replyFor(ask, n) }))));
"""


def hub_tools() -> dict[str, set[str]]:
    """Each hub tool's name and argument names, from the contract snapshot."""
    found: dict[str, set[str]] = {}

    def walk(node: object) -> None:
        if isinstance(node, dict):
            schema = node.get("inputSchema")
            if isinstance(node.get("name"), str) and isinstance(schema, dict):
                found.setdefault(node["name"], set(schema.get("properties") or {}))
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(json.loads(GOLDEN.read_text(encoding="utf-8")))
    return found


def chat(*args: str) -> list[str]:
    """A call of the chat CLI as the window makes it."""
    return ["chat.py", "--home", HOME, *args]


class Shape(unittest.TestCase):
    def test_it_is_docked_never_a_floating_window(self) -> None:
        mod = json.loads((MOD / "mod.json").read_text(encoding="utf-8"))
        self.assertEqual(mod["place"], "none")       # only where a tab puts it (core/lib/chat/dock.py)
        self.assertNotIn("overlay", mod)
        self.assertNotIn("palette", mod)

    def test_the_demo_opens_the_scripted_source_only_from_the_tours_button(self) -> None:
        self.assertNotIn('"chat"', (ROOT / "core/demo/herdr/layouts/main.json").read_text(encoding="utf-8"))
        tour = (ROOT / "core/demo/herdr/tour/main.js").read_text(encoding="utf-8")
        self.assertEqual(tour.count('mod: "chat"'), 1)
        self.assertIn('props: { source: "demo" }', tour)
        self.assertIn("Chat (demo)", tour)
        window = (ROOT / "core/lib/demo/window.py").read_text(encoding="utf-8")
        self.assertIn('"chat": window.deps.ctx.root / "core/herdr/chat"', window)

    def test_imports_and_programs(self) -> None:
        texts = {
            name: (MOD / name).read_text(encoding="utf-8")
            for name in ("main.js", "blocks.js", "demo.js", "live.js", "voice.js")
        }
        for name, text in texts.items():
            imports = set(re.findall(r'^import .* from "([^"]+)";', text, re.MULTILINE))
            self.assertLessEqual(imports, ALLOWED_IMPORTS, name)
        programs = {name: re.findall(r"(?<![.\w])exec\(([^,]+),", text) for name, text in texts.items()}
        # The view opens a saved file or a file's folder; the live source runs the two CLIs; nothing else runs.
        # `python` is "python3", or for voice the chat CLI's own interpreter as `version` reported it.
        # Its one `sh` is a fixed script that gives the CLI the read token's file as stdin: no text of
        # ours or an agent's is ever part of the script.
        self.assertEqual(
            programs,
            {
                "main.js": ["this.opener()", "this.opener()"],
                "blocks.js": [],
                "demo.js": [],
                "live.js": ["python", '"sh"'],
                "voice.js": [],         # it asks the chat CLI, through the live source
            },
        )
        self.assertIn("""const STDIN_FROM = 'exec "$@" < "$0"';""", texts["live.js"])
        self.assertEqual(re.findall(r'exec\("sh", \[([^\]]*)\]', texts["live.js"]), ['"-c", STDIN_FROM, file, ...cli'])
        self.assertNotIn("herdr", set(re.findall(r'^import .* from "([^"]+)";', texts["demo.js"], re.MULTILINE)))

    def test_icons_drawn_are_shipped_and_shipped_are_drawn(self) -> None:
        text = "".join((MOD / n).read_text(encoding="utf-8") for n in ("main.js", "blocks.js"))
        self.assertIn('const ICONS = "mods/chat/icons";', text)
        shipped = {p.stem for p in (MOD / "icons").glob("*.svg")}
        self.assertLessEqual(set(re.findall(r'icon\("([a-z-]+)"', text)), shipped)
        self.assertEqual({n for n in shipped if f'"{n}"' not in text}, set())

    def test_the_scripted_answer_trace_uses_the_answer_tools_arguments(self) -> None:
        demo = (MOD / "demo.js").read_text(encoding="utf-8")
        shown = re.search(r'name: "cos\.answer", args: `(\{[^`]*\})`', demo)
        assert shown
        self.assertLessEqual(set(re.findall(r'"(\w+)":', shown.group(1))), hub_tools()["answer"])

    def test_the_live_source_reads_the_tokens_attention_and_owner_name(self) -> None:
        live = (MOD / "live.js").read_text(encoding="utf-8")
        self.assertIn(f"${{appHome()}}/{attention.TOKEN}", live)
        self.assertIn(f'const READ_TOKEN = "{owner.READ_FILE}";', live)
        self.assertIn("${appHome()}/${READ_TOKEN}", live)


@unittest.skipUnless(NODE, "node isn't on PATH: the scripted replies run demo.js under Node")
class Replies(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        r = subprocess.run(
            [str(NODE), "--input-type=module", "-e", REPLIES, (MOD / "demo.js").as_uri()],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if r.returncode:
            raise AssertionError(r.stderr)
        cls.replies = json.loads(r.stdout)
        blocks = (MOD / "blocks.js").read_text(encoding="utf-8")
        listed = re.search(r"export const BLOCKS = \{([^}]*)\}", blocks)
        assert listed
        cls.kinds = {"md"} | {p.split(":")[0].strip() for p in listed.group(1).split(",")}

    def test_every_reply_draws(self) -> None:
        for r in self.replies:
            self.assertTrue(r["reply"]["blocks"], r["ask"])
            for b in r["reply"]["blocks"]:
                self.assertIn(b["type"], self.kinds, r["ask"])

    def test_charts_take_the_show_tools_data_list(self) -> None:
        charts = [b for r in self.replies for b in r["reply"]["blocks"] if b["type"] == "chart"]
        self.assertEqual({c["kind"] for c in charts}, {"bars", "line"})
        for c in charts:
            self.assertTrue(all(set(d) == {"label", "value"} for d in c["data"]), c["title"])

    def test_traces_show_real_hub_tools_with_real_arguments(self) -> None:
        tools = hub_tools()
        for r in self.replies:
            for step in r["reply"]["steps"]:
                if step["kind"] != "tool":
                    continue
                name = step["name"].removeprefix("cos.")
                self.assertIn(name, tools, r["ask"])
                self.assertLessEqual(set(json.loads(step["args"])), tools[name], f"{r['ask']}: {step['name']}")

    def test_a_send_says_nothing_was_sent(self) -> None:
        sends = [s for r in self.replies for s in r["reply"]["steps"] if s.get("name") == "cos.send"]
        self.assertTrue(sends)
        for s in sends:
            self.assertIn("demo: nothing was sent", s["result"])


@unittest.skipUnless(NODE, "node isn't on PATH: the window's tests run main.js under Node")
class Window(unittest.TestCase):
    """The window opened on the fixtures' home: three threads (Manager working, shop blocked on a
    prompt, blog not running), the Manager's thread shown. Each scenario clicks, then reports what was
    drawn (texts, ids), what the CLIs were asked (setup: while opening; calls: after) and what Herdr
    was asked to run."""

    def scenario(self, name: str) -> dict:
        r = subprocess.run([str(NODE), str(HARNESS), name], capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["errors"], [])
        return out

    def assert_drawn(self, out: dict, *texts: str) -> None:
        for text in texts:
            self.assertIn(text, out["texts"])

    def test_work_is_visible_even_without_a_bus_log(self):
        out = self.scenario("work")
        self.assert_drawn(out, "Recent work", "shop · waiting · new", "Build queued", "CI will wake me",
                          "123456789")
        self.assertNotIn("NaN", " ".join(out["texts"]))
        self.assertTrue(any("Chat reads · p95" in s for s in out["texts"]))

    def test_slow_read_in_shared_folder_keeps_last_event_and_draft(self):
        out = self.scenario("slow-read")
        self.assertEqual(out["mid"], [0, 1, 2])
        self.assertEqual(out["rows"], 400)
        for text in ("Turn 400", "Turn 401"):
            self.assertEqual(out["texts"].count(text), 1)
        self.assertEqual(out["input"], "Keep this draft")

    def test_watch_reads_immediately_and_drains_a_burst_without_stale_reads(self):
        self.assertEqual(self.scenario("burst")["mid"], [1, 1, 2, 2, 3])

    def test_tool_progress_is_transient_and_calls_can_be_expanded(self):
        out = self.scenario("tool-progress")
        self.assertTrue(out["mid"])
        self.assertNotIn("Running tools…", out["texts"])
        self.assert_drawn(out, "1 tool call", "cos.status", "120 ms", "→ failed")

    def test_pasted_text_shows_without_its_tags(self) -> None:
        out = self.scenario("pasted")
        self.assertFalse([x for x in out["texts"] if "pasted_content" in x])
        self.assertTrue([x for x in out["texts"] if "line one\n\nline two" in x and x.startswith("Look:")])
        self.assertTrue([x for x in out["texts"] if x.endswith("and this")])

    def test_a_sent_paste_settles_when_recorded_in_tags_with_other_spacing(self) -> None:
        out = self.scenario("say-pasted-settles")
        self.assertFalse([x for x in out["texts"] if "waiting for the agent" in x])
        self.assertFalse([x for x in out["texts"] if "pasted_content" in x])

    def test_a_sent_message_stops_waiting_once_a_later_owner_message_is_recorded(self) -> None:
        out = self.scenario("say-settled-by-later")
        self.assertFalse([x for x in out["texts"] if "waiting for the agent" in x])
        self.assertIn("Merge it, and the other one too", out["texts"])

    def test_new_events_follow_the_end_only_while_the_owner_is_at_it(self) -> None:
        out = self.scenario("follow-at-end")
        self.assertEqual(out["mid"], {"ids": [], "scrolled": [out["rows"]]})

    def test_scrolled_up_the_place_stays_and_the_new_messages_pill_shows(self) -> None:
        out = self.scenario("follow-scrolled-up")
        self.assertEqual(out["scrolled"], [])
        self.assertIn("chat-new-messages", out["ids"])

    def test_the_pill_goes_to_the_end_and_goes_away(self) -> None:
        out = self.scenario("follow-pill")
        self.assertEqual(out["mid"], {"ids": ["chat-new-messages"], "scrolled": []})
        self.assertEqual(out["scrolled"], [out["rows"]])
        self.assertNotIn("chat-new-messages", out["ids"])

    def test_scrolled_back_to_the_end_by_hand_the_pill_goes(self) -> None:
        self.assertNotIn("chat-new-messages", self.scenario("follow-scrolled-back")["ids"])

    def test_the_owners_own_send_goes_to_the_end_even_scrolled_up(self) -> None:
        out = self.scenario("follow-say")
        self.assertEqual(out["mid"]["scrolled"], [])
        self.assertEqual(out["scrolled"], [out["rows"]])
        self.assertNotIn("chat-new-messages", out["ids"])

    def test_returning_to_a_retained_chat_tab_refocuses_the_composer(self) -> None:
        out = self.scenario("focus-return")
        self.assertEqual(out["mid"], {"initial": 1, "whileAway": 1, "returned": 2, "insideChat": 2})

    def test_opening_reads_the_version_the_threads_the_inbox_and_the_shown_thread(self) -> None:
        out = self.scenario("live")
        self.assertEqual(
            out["setup"],
            [
                chat("version", "--json"),
                chat("threads", "--json"),
                ["attention.py", "list", "--json"],
                chat("read", "manager", "--json", "--limit", "200", "--read-token-stdin"),
            ],
        )
        self.assertEqual(out["selected"], "manager")
        self.assertIn("/srv/cos-home/attention", out["watched"])
        # The panel's token is on a command line only for a click (say, answer), never for reading.
        panel = self.scenario("panel")
        self.assertFalse([c for c in out["setup"] + panel["calls"] if "--panel-token=tok" in c])
        # The read token is on no command line at all: its file is the stdin of each read and traffic.
        for seen in (out, panel):
            self.assertEqual(set(seen["piped"]), {"/herdr/cos-chat-read-token"})
            self.assertFalse([c for c in seen["setup"] + seen["calls"] if any("rtok" in a for a in c)])

    def test_every_event_type_draws(self) -> None:
        out = self.scenario("live")
        self.assert_drawn(
            out,
            "The conversation was compacted.",  # notice
            "How is shop doing this week?",  # owner
            "**shop** shipped the checkout fix.",  # assistant (Markdown)
            "3 tool calls",
            "mcp__cos__list_agents",
            "{} MARKER-ARGS",
            "→ done",  # step, step_result ok
            "Bash",
            "→ denied: a rule asks first",  # denied, with its why
            "Read",
            "→ failed: no such file",  # error
            "to t3a1",
            "task",
            "Draft the launch post",  # hub_out, with what it said
            "Two paragraphs, MARKER-SENT.",
            "Checkout fix merged",
            "Tests pass. MARKER-BODY",
            "agent in shop",  # hub_in, full detail
        )
        self.assertEqual(out["rows"], 5)  # notice, owner, one reply (text, trace, blocks), hub_out, hub_in
        self.assertEqual(out["texts"].count("How is shop doing this week?"), 1)

    def test_team_messages_are_the_agents_rows_never_the_owners(self) -> None:
        out = self.scenario("team")
        self.assert_drawn(
            out,
            "Item 1 done",
            "Rows fade in now.",
            "teammate",
            "All done here",  # the session's "finished", folded to its title
            "to chat-polish",
            "Go on item 2",
            "started pdf-viewer",
            "Build a viewer",
            "not started: it failed",
        )
        self.assertNotIn("All done here\nMARKER-FOLDED", out["texts"])
        self.assertTrue(any(x.startswith("between sessions") for x in out["texts"]))
        self.assertFalse(any(x.startswith("via the hub") for x in out["texts"]))
        self.assertFalse(any(i.startswith("msg-p-") for i in out["ids"]))
        opened = self.scenario("team-open")
        self.assert_drawn(opened, "All done here\nMARKER-FOLDED")

    def test_hub_messages_both_ways_are_cards_with_their_direction_and_first_lines(self) -> None:
        out = self.scenario("cards")
        self.assertEqual(out["rows"], 5)
        self.assertEqual([i for i in out["ids"] if i.startswith(("sent-", "received-"))],
                         ["sent-e-1", "sent-e-2", "received-e-3", "received-e-4", "sent-e-5"])
        self.assert_drawn(
            out,
            "to t3a1", "task", "Draft the launch post", "Two paragraphs.",  # short, out: whole
            "to t9", "ticket", "Fix the checkout",
            "Brief line 1.\nBrief line 2.\nBrief line 3.\nBrief line 4.…",  # long, out: its first lines
            "report", "Draft done", "It is in /srv/blog/post.md.",  # short, in: whole
            "escalation", "Prices look wrong",
            "Detail line 1.\nDetail line 2.\nDetail line 3.\nDetail line 4.…",  # long, in: its first lines
            "question", "Which supplier?", "not sent: the hub refused it",  # no body, refused
        )
        self.assertEqual(out["texts"].count("Show all"), 2)  # only the long ones open
        self.assertEqual([i for i in out["ids"] if i.startswith("more-")], ["more-e-2", "more-e-4"])
        self.assertFalse([x for x in out["texts"] if "line 5." in x])

        opened = self.scenario("cards-open")  # the long one out by its card, the long one in by Show all
        whole = [x for x in opened["texts"] if "line 8." in x]
        self.assertEqual(whole, ["\n".join(f"{w} line {n}." for n in range(1, 9)) for w in ("Brief", "Detail")])
        self.assertEqual(opened["texts"].count("Show less"), 2)

        folded = self.scenario("cards-fold")  # a second click folds each again
        self.assertEqual(folded["texts"], out["texts"])

    def picks(self, out: dict) -> list[str]:
        return [i.removeprefix("pick-") for i in out["ids"] if i.startswith("pick-")]

    def test_slash_opens_the_threads_commands_and_skills_asked_of_the_cli(self) -> None:
        out = self.scenario("pick-open")
        self.assertIn(chat("slash", "manager", "--json"), out["calls"])
        self.assertEqual(
            self.picks(out),
            ["/clear", "/compact", "/model", "/records", "/route-work", "/signals", "/acme-tools:release-notes"],
        )
        self.assertIn("How the manager keeps its records", out["texts"])
        self.assertNotIn("no slash", out["texts"])  # not a command: dropped
        self.assertIn("↑ ↓ move · Tab or Enter completes · Esc closes", out["texts"])
        # its keys are bound in the box only while the list is open, over the box's own
        picker = [b for b in out["bindings"] if b["action"].startswith("chat_pick_")]
        self.assertEqual(
            {(b["keystroke"], b["action"], b["context"]) for b in picker},
            {(k, f"chat_pick_{a}", "ChatPicker > Input") for k, a in
             (("up", "up"), ("down", "down"), ("tab", "complete"), ("escape", "close"))},
        )
        stopped = self.scenario("pick-stopped")  # a thread that isn't running isn't asked, and has no list
        self.assertFalse([c for c in stopped["calls"] if "slash" in c])
        self.assertEqual(self.picks(stopped), [])

    def test_typing_filters_names_that_start_with_it_then_names_that_hold_it(self) -> None:
        self.assertEqual(self.picks(self.scenario("pick-filter")), ["/records", "/acme-tools:release-notes"])

    def test_the_keys_move_and_complete_and_the_list_wraps(self) -> None:
        out = self.scenario("pick-keys")  # down, down, up, down: the third; Tab completes it
        self.assertEqual(out["input"], "/model ")
        self.assertEqual(out["selection"], {"start": 7, "end": 7})  # the cursor after it, for an argument
        self.assertEqual(self.picks(out), [])  # completed: the list closes
        self.assertEqual(self.scenario("pick-wrap")["input"], "/acme-tools:release-notes ")  # up from the top
        self.assertEqual(self.scenario("pick-click")["input"], "/compact ")

    def test_enter_completes_first_and_then_sends(self) -> None:
        out = self.scenario("pick-enter")
        self.assertEqual(out["mid"]["input"], "/clear ")
        said = [c for c in out["calls"] if c[3:4] == ["say"]]
        self.assertEqual(said, [chat("say", "manager", "--text=/clear", "--json", "--panel-token=tok")])
        self.assertEqual(out["input"], "")

    def test_escape_closes_the_list_until_the_text_changes(self) -> None:
        out = self.scenario("pick-esc")
        self.assertEqual(out["mid"]["ids"], [])
        self.assertEqual(self.picks(out), ["/records", "/acme-tools:release-notes"])

    def test_a_name_the_list_does_not_know_is_sent_as_typed(self) -> None:
        out = self.scenario("pick-unknown")
        self.assertEqual(self.picks(out), [])
        self.assertIn(chat("say", "manager", "--text=/nosuch", "--json", "--panel-token=tok"), out["calls"])

    def test_harness_notices_are_quiet_lines_never_the_owners(self) -> None:
        out = self.scenario("notices")
        self.assert_drawn(
            out,
            "Background command finished: Apply the fix (exit 0)",
            "Terminal t7 exited (exit 0)",
            "Interrupted",
            "The conversation was compacted.",
        )
        self.assertEqual(out["rows"], 4)
        self.assertFalse([i for i in out["ids"] if i.startswith("msg-p-")])
        self.assertFalse([x for x in out["texts"] if "Output file" in x])  # folded
        opened = self.scenario("notices-open")
        self.assertIn("Status: completed\nTask: b1x\nOutput file: /srv/tasks/b1x.output", opened["texts"])

    def test_every_block_type_draws(self) -> None:
        out = self.scenario("live")
        self.assert_drawn(
            out,
            "Here is the week in numbers.",  # md
            "Hours this week",
            "18.5 h in all",
            "12.5 h",  # chart: bars
            "Orders per day",
            "Wed: 4",  # chart: line
            "Initiatives",
            "2 rows",
            "Initiative",
            "working",  # table, with a pill column
            "weekly.md",
            "The weekly report",
            "/srv/reports/weekly.md",  # file
        )
        self.assertIn("b-e-3-6-o-0", out["ids"])  # attention: the item's card, with its buttons
        self.assertIn("b-e-3-5-folder", out["ids"])

    def test_the_threads_open_items_are_cards_and_one_that_asks_questions_points_to_the_panel(self) -> None:
        out = self.scenario("live")
        self.assertIn("b-e-3-6-o-1", out["ids"])  # shop-12 is drawn where the reply showed it, with its buttons
        self.assertFalse([i for i in out["ids"] if i.startswith("card-shop-12")])  # and not again below
        self.assertEqual(out["texts"].count("Merge it now, or wait for the call?"), 1)
        self.assert_drawn(
            out,
            "Merge it now, or wait for the call?",
            "Recommended: Merge it",
            "When does the post go out?",
            "Which day?",
        )
        # blog-3 asks a question: a pill per option, and Submit, as the Attention panel offers it
        self.assertTrue({"card-blog-3-q0-0", "card-blog-3-q0-1", "card-blog-3-submit"} <= set(out["ids"]))
        self.assertNotIn("card-blog-3-o-0", out["ids"])

    def test_without_the_read_token_the_window_says_the_conversation_is_hidden(self) -> None:
        out = self.scenario("hidden")
        self.assert_drawn(
            out,
            "The conversation is hidden: the window's read token is missing. "
            "Run core/bin/chat.py install-mod in your manager home.",
        )
        self.assertEqual(out["rows"], 0)
        self.assertEqual(out["piped"], [])  # no token file: the CLI is asked plainly, and gives the state only
        self.assertFalse([c for c in out["setup"] if "--read-token-stdin" in c])

    def test_a_permission_prompt_card_shows_the_exact_call_and_allow_and_deny(self) -> None:
        out = self.scenario("relay")
        # each card's call is read with `show` and drawn as the panel shows it, fenced
        self.assertIn(["attention.py", "show", "manager.permission-abcde", "--json"], out["setup"])
        self.assertIn(["attention.py", "show", "shop.policy-r1", "--json"], out["setup"])
        self.assert_drawn(
            out,
            "**Bash**: Tidy the build folder\n\n```\nrm -rf build\n```",
            '## Details\n\n```\n{"tool": "bash", "input": {"command": "git push origin main"}}\n```',
            "Allow", "Deny", "Allow once", "Not yet",
        )
        self.assertNotIn("It is a permission prompt: answer it in the Attention panel, where the call is shown.",
                         out["texts"])
        # placed in the reply with `show`: drawn there only, not again as the thread's open item
        self.assertEqual(out["texts"].count("**Bash**: Tidy the build folder\n\n```\nrm -rf build\n```"), 1)
        self.assertEqual(out["calls"], [])

    def test_allow_and_deny_answer_the_prompt_as_the_panel_does(self) -> None:
        out = self.scenario("relay-allow")
        self.assertEqual(
            out["calls"][:2],
            [
                ["attention.py", "show", "manager.permission-abcde", "--json"],
                ["attention.py", "answer", "manager.permission-abcde", "--data", '{"choice":"Allow"}',
                 "--panel-token=tok"],
            ],
        )
        self.assert_drawn(out, "You answered “Allow”.")
        out = self.scenario("relay-deny")
        answered = [c for c in out["calls"] if c[1] == "answer"]
        self.assertEqual(answered, [["attention.py", "answer", "shop.policy-r1", "--data", '{"choice":"Not yet"}',
                                     "--panel-token=tok"]])

    def test_a_call_that_changed_since_it_was_drawn_is_drawn_not_answered(self) -> None:
        out = self.scenario("relay-changed")
        self.assertEqual(out["calls"], [["attention.py", "show", "manager.permission-abcde", "--json"]])
        self.assert_drawn(out, "Not sent: the call changed since it was drawn. Read it below, then answer.",
                          "**Bash**: Tidy the build folder\n\n```\nrm -rf /\n```")
        for scenario in ("answer-relay", "answer-policy"):  # a card drawn before it became one: its call drawn first
            out = self.scenario(scenario)
            self.assertEqual(out["calls"], [["attention.py", "show", "shop-12", "--json"]], scenario)
            self.assert_drawn(out, "Not sent: the call changed since it was drawn. Read it below, then answer.")
        out = self.scenario("answer-relay-twice")  # …and the next click answers the call now drawn
        self.assert_drawn(out, "**Bash**: Merge it\n\n```\ngh pr merge 12\n```", "You answered “Merge it”.")
        self.assertEqual([c[1] for c in out["calls"]].count("answer"), 1)

    def test_cards_stand_at_their_raise_time_with_their_date_and_time(self) -> None:
        out = self.scenario("card-order")
        placed = [i for i in out["ids"] if re.fullmatch(r"card-shop\.\w+|msg-e-\d+", i)]
        self.assertEqual(
            placed,
            [
                "card-shop.old",  # raised before the first row
                "card-shop.early",  # and updated later: it stays where it was raised
                "msg-e-1",
                "msg-e-2",  # the reply it was raised during comes first
                "card-shop.launch",
                "msg-e-4",
                "msg-e-5",
                "card-shop.blog",  # raised after the last row: nearest the composer
                "card-shop.untimed",  # no time: last
            ],
        )
        self.assert_drawn(out, "Mar 1 2025 09:30")
        when = [t for t in out["texts"] if re.fullmatch(r"Dec 16( \d{4})? \d\d:\d\d", t)]
        self.assertEqual([w[-5:] for w in when], ["09:00", "10:05", "12:00"])
        self.assertNotIn("card-shop.untimed-raised", out["ids"])

    def test_a_send_or_show_the_hub_refused_says_it_did_not_reach_anyone(self) -> None:
        out = self.scenario("refused")
        self.assert_drawn(out, "Draft the launch post", "not sent: the hub refused it", "Check the prices")
        self.assertEqual(out["texts"].count("not sent: the hub refused it"), 1)  # the delivered one isn't marked
        self.assertNotIn("MARKER-NOT-SHOWN", out["texts"])
        self.assertIn("trace-e-3", out["ids"])  # the refused show, as a failed step of the reply

    def test_a_second_read_starts_at_the_cursor_and_adds_only_the_new_events(self) -> None:
        out = self.scenario("incremental")
        self.assertEqual(
            out["calls"],
            [
                chat(
                    "read",
                    "manager",
                    "--json",
                    "--limit",
                    "200",
                    "--after",
                    "6f1c2a3e-0000-4000-8000-000000000001:4096",
                    "--read-token-stdin",
                )
            ],
        )
        self.assert_drawn(out, "One more thing: blog is waiting on you.", "How is shop doing this week?")
        self.assertEqual(out["texts"].count("How is shop doing this week?"), 1)

    def test_a_reset_starts_the_thread_over(self) -> None:
        out = self.scenario("reset")
        self.assert_drawn(out, "A new session started.", "Fresh start")
        self.assertNotIn("How is shop doing this week?", out["texts"])
        self.assertEqual(out["rows"], 2)

    def test_send_types_the_message_into_the_thread_once(self) -> None:
        for scenario in ("say", "say-enter", "say-twice"):
            out = self.scenario(scenario)
            text = "Merge it\tplease" if scenario == "say" else "Merge it"
            self.assertEqual(
                out["calls"], [chat("say", "manager", f"--text={text}", "--json", "--panel-token=tok")], scenario
            )
            self.assertEqual(out["input"], "", scenario)
            self.assertIsNone(out["note"], scenario)

    def test_shift_enter_starts_a_new_line_and_enter_sends_without_its_own_newline(self) -> None:
        for scenario, text in (("say-shift-enter", "Merge it\nplease"), ("say-enter-own-newline", "Merge it")):
            out = self.scenario(scenario)
            self.assertEqual(
                out["calls"], [chat("say", "manager", f"--text={text}", "--json", "--panel-token=tok")], scenario
            )
            self.assertEqual(out["input"], "", scenario)

    def test_recorded_before_say_returns_has_no_duplicate_pending_row(self) -> None:
        out = self.scenario("say-race")
        self.assertEqual(out["texts"].count("Fast turn"), 1)
        self.assertTrue(any(x.endswith("· recorded") for x in out["texts"]))

    def test_unconfirmed_message_has_resend_and_dismiss(self) -> None:
        say = chat("say", "manager", "--text=Merge it", "--json", "--panel-token=tok")
        out = self.scenario("say-lost")
        self.assertEqual(out["calls"], [say, say])       # Resend typed it in again
        self.assertTrue([x for x in out["texts"] if x.endswith("waiting for the agent")])
        self.assertFalse([x for x in out["texts"] if x.endswith("receipt unconfirmed")])
        out = self.scenario("say-lost-dismiss")
        self.assertEqual(out["calls"], [say])
        self.assertFalse([x for x in out["texts"] if x.endswith(("receipt unconfirmed", "waiting for the agent"))])
        out = self.scenario("say-restart")             # the session changed: receipt unconfirmed at once
        self.assertTrue([x for x in out["texts"] if x.endswith("receipt unconfirmed")])
        self.assertIn("Merge it", out["texts"])

    def test_a_sent_slash_command_settles_into_its_quiet_notice(self) -> None:
        out = self.scenario("say-command")
        self.assertIn("Ran /model", out["texts"])
        self.assertNotIn("/model", out["texts"])                  # no bubble of its own
        self.assertFalse([x for x in out["texts"] if x.endswith(("waiting for the agent", "receipt unconfirmed"))])

    def test_a_sent_clear_follows_the_new_conversation_and_stops_waiting(self) -> None:
        out = self.scenario("say-clear")
        self.assertIn("Conversation cleared", out["texts"])
        self.assertNotIn("/clear", out["texts"])
        self.assertIn("Merge it", out["texts"])                   # sent to the old one: receipt unconfirmed
        self.assertEqual(len([x for x in out["texts"] if x.endswith("receipt unconfirmed")]), 1)
        self.assertFalse([x for x in out["texts"] if x.endswith("waiting for the agent")])

    def test_a_pasted_image_goes_with_the_message_and_settles_into_the_recorded_one(self) -> None:
        out = self.scenario("say-image")
        self.assertEqual(
            out["calls"][:3],
            [
                chat("image", "clip", "--json"),
                chat("image", "add", "/pics/b.jpg", "--json"),   # the text file was never copied
                chat("say", "manager", "--text=", "--image=/herdr/cache/chat/1-aa.png", "--json", "--panel-token=tok"),
            ],
        )
        self.assertNotIn("chat-attachments", out["ids"])          # sent: the composer is empty again
        self.assertNotIn("[Image #1]", out["texts"])
        self.assertEqual(sum(i.startswith("msg-p-") for i in out["ids"]), 1)   # the waiting row became the recorded one
        self.assertNotIn("waiting for the agent", " ".join(out["texts"]))

    def test_a_send_enters_the_log_immediately_and_reports_a_hold_inline(self) -> None:
        out = self.scenario("say-held")
        mid = out["mid"]
        self.assertIn("Merge it", mid["before"]["texts"])
        self.assertTrue(any(x.endswith("· sending") for x in mid["before"]["texts"]))
        self.assertEqual(mid["input"], "")
        self.assertTrue(any(x.endswith("held · unfinished draft in the terminal") for x in mid["held"]["texts"]))
        for snapshot in (mid["before"], mid["held"], out):
            self.assertIn(mid["id"], snapshot["ids"])
            self.assertNotIn("chat-note", snapshot["ids"])
        self.assertTrue(any(x.endswith("waiting for the agent") for x in out["texts"]))

    def test_transcript_before_send_response_settles_the_same_message(self) -> None:
        out = self.scenario("say-before-ack")
        self.assertIn(out["mid"]["id"], out["ids"])
        self.assertEqual(out["mid"]["count"], 1)
        self.assertFalse(any(x.endswith(("· sending", "waiting for the agent")) for x in out["texts"]))

    def test_send_refusal_does_not_replace_a_new_draft(self) -> None:
        out = self.scenario("say-refused-after-edit")
        self.assertEqual(out["input"], "Another draft")
        self.assert_drawn(out, "Merge it", "Not sent: the terminal exited")
        self.assertTrue(any(item.startswith("resend-p-") for item in out["ids"]))

    def test_say_outlasts_hcs_hold_for_a_draft_and_other_calls_keep_their_minute(self) -> None:
        out = self.scenario("say")
        waits = dict(out["timeouts"])
        self.assertEqual(waits["say"], 90000)                       # past chat/say.py SEND_TIMEOUT (75 s)
        self.assertEqual(waits["threads"], 60000)

    def test_a_refused_message_keeps_the_draft_and_says_why(self) -> None:
        out = self.scenario("say-refused")
        self.assertEqual(len(out["calls"]), 1)
        self.assertEqual(out["input"], "Merge it")
        self.assert_drawn(out, "Not sent: the owner has an unfinished draft in that terminal: nothing was typed")
        out = self.scenario("say-no-token")
        self.assertEqual(out["calls"][-1], chat("say", "manager", "--text=Merge it", "--json"))
        self.assertEqual(out["input"], "Merge it")
        self.assertTrue(out["note"]["error"])

    def test_an_option_answers_through_attention_with_the_token(self) -> None:
        out = self.scenario("answer")
        self.assertEqual(
            out["calls"][:2],
            [
                ["attention.py", "show", "shop-12", "--json"],
                ["attention.py", "answer", "shop-12", "--data", '{"choice":"Merge it"}', "--panel-token=tok"],
            ],
        )
        self.assert_drawn(out, "You answered “Merge it”.", "Sent to shop.")

    def test_an_item_that_runs_a_command_shows_it_and_answers_with_its_revision(self) -> None:
        out = self.scenario("answer-action")
        self.assert_drawn(out, "Exact Bash command", "gh pr merge 7", "gh pr view 7",
                          "“Merge it” allows this command once for 30 minutes.", "You answered “Merge it”.")
        self.assertEqual(
            [c for c in out["calls"] if c[1] == "answer"],
            [["attention.py", "answer", "shop-12", "--data", '{"choice":"Merge it"}', "--panel-token=tok",
              "--action-revision=rev-1"]],
        )

    def test_without_the_token_nothing_is_answered(self) -> None:
        out = self.scenario("answer-no-token")
        self.assertNotIn("answer", [c[1] for c in out["calls"]])

    def test_questions_and_written_answers_are_answered_in_the_card(self) -> None:
        out = self.scenario("answer-questions")
        self.assertEqual(
            [c for c in out["calls"] if c[1] == "answer"],
            [["attention.py", "answer", "blog-3", "--data", '{"answers":{"q1":"Tuesday"}}', "--panel-token=tok"]],
        )
        self.assert_drawn(out, "You answered “Tuesday”.")
        out = self.scenario("answer-words")
        self.assertEqual(
            [c for c in out["calls"] if c[1] == "answer"],
            [["attention.py", "answer", "shop.words", "--data", '{"note":"Friday, after the review"}',
              "--panel-token=tok"]],
        )

    def test_a_cards_box_keeps_its_keys_enter_sends_it_and_escape_goes_back(self) -> None:
        out = self.scenario("card-keys")
        self.assertEqual(out["mid"], {"typedInComposer": "", "afterEscape": 1, "field": False,
                                      "composerAfterSend": 2})
        self.assertEqual(
            [c for c in out["calls"] if c[1] == "answer"],
            [["attention.py", "answer", "shop.words", "--data", '{"note":"Fri"}', "--panel-token=tok"]],
        )

    def test_an_empty_written_answer_is_not_sent_and_says_why(self) -> None:
        out = self.scenario("answer-words-empty")
        self.assertNotIn("answer", [c[1] for c in out["calls"]])
        self.assert_drawn(out, "Write your answer in the box first.")

    def test_an_error_card_offers_done_and_dismiss_and_no_box(self) -> None:
        out = self.scenario("answer-done")
        self.assertEqual(
            [c for c in out["calls"] if c[1] == "answer"],
            [["attention.py", "answer", "shop.hub", "--data", "{}", "--panel-token=tok"]],
        )
        self.assert_drawn(out, "You answered “Done”.")
        out = self.scenario("answer-dismiss")
        self.assertEqual([c for c in out["calls"] if c[1] in ("answer", "drop")],
                         [["attention.py", "drop", "shop.hub", "--panel-token=tok"]])
        self.assert_drawn(out, "You dismissed it.")
        self.assertNotIn("card-shop.hub-text", out["ids"])

    def test_no_microphone_unless_the_cli_says_voice_is_on(self) -> None:
        out = self.scenario("live")
        self.assertNotIn("chat-mic", out["ids"])
        self.assertNotIn("chat-read-aloud", out["ids"])
        self.assertFalse([c for c in out["setup"] + out["calls"] if "voice" in c])

    def test_the_microphone_shows_at_once_the_words_come_while_talking_and_land_in_the_box(self) -> None:
        out = self.scenario("voice")
        self.assertIn(chat("voice", "serve", "--json"), out["setup"])     # the helper starts with the window
        waits = [chat("voice", "wait", f"--after={n}", "--json") for n in (1, 2, 3)]
        self.assertEqual(
            out["calls"],
            [chat("voice", "start", "--json"), *waits[:2], chat("voice", "stop", "--json"), waits[2]],
        )
        # Recording the moment it is pressed, before the helper answers; then the words so far.
        self.assertEqual(out["mid"], {"pressed": ["Recording 0:00"], "recording": ["Recording 0:00", "…send it"]})
        self.assertEqual(out["input"], "About the invoice: send it on Friday")   # after the draft, not sent
        self.assertEqual(
            out["note"], {"text": "Heard 2.5 s, all in 0.6 s after you stopped: Enter sends it.", "error": False}
        )
        self.assertNotIn("chat-recording", out["ids"])
        self.assertIn("chat-read-aloud", out["ids"])
        # Voice runs on the CLI's own interpreter, as `version` named it; the rest on python3.
        ran = {(cmd, program) for cmd, program in out["interpreters"]}
        self.assertEqual({p for c, p in ran if c == "voice"}, {"/opt/py/bin/python3"})
        self.assertEqual({p for c, p in ran if c != "voice"}, {"python3"})

    def test_with_voice_send_the_words_are_sent_at_once(self) -> None:
        out = self.scenario("voice-send")
        said = chat("say", "manager", "--text=send it on Friday", "--json", "--panel-token=tok")
        self.assertEqual(out["calls"][-1], said)
        self.assertEqual(out["input"], "")

    def test_ctrl_i_starts_and_ends_it_and_escape_discards_it(self) -> None:
        self.assertIn('["ctrl-i", "voice"]', (MOD / "main.js").read_text(encoding="utf-8"))
        out = self.scenario("voice-keys")
        asked = [c[4] for c in out["calls"] if c[3] == "voice" and c[4] != "wait"]
        self.assertEqual(asked, ["start", "stop", "start", "cancel"])
        self.assertEqual(out["input"], "send it on Friday")
        self.assertIsNone(out["note"])
        out = self.scenario("voice-early")      # ended before the helper answered the press
        asked = [c[4] for c in out["calls"] if c[3] == "voice" and c[4] != "wait"]
        self.assertEqual(asked, ["start", "stop"])
        self.assertEqual(out["input"], "send it on Friday")

    def test_voice_errors_are_said_in_the_composer(self) -> None:
        out = self.scenario("voice-refused")
        self.assertEqual(
            out["note"]["text"],
            "No recording: no recorder is installed: install pulseaudio-utils (parecord), alsa-utils (arecord), "
            "ffmpeg or pipewire (pw-record)",
        )
        self.assertTrue(out["note"]["error"])
        self.assertNotIn("chat-recording", out["ids"])
        out = self.scenario("voice-failed")
        down = "Not transcribed: OpenAI's API is down (HTTP 503): try again in a moment"
        self.assertEqual(out["note"], {"text": down, "error": True})
        self.assertEqual(out["input"], "send it on")    # the words heard before it failed stay in the box

    def test_read_aloud_is_a_kept_toggle_and_reads_only_new_replies(self) -> None:
        out = self.scenario("read-aloud")
        self.assertEqual(out["mid"], {"stored": "on", "on": True})
        spoken = [c for c in out["calls"] if c[3:5] == ["voice", "speak"]]
        self.assertEqual(spoken, [chat("voice", "speak", "--text=One more thing: blog is waiting on you.", "--json")])

    def test_a_thread_not_running_says_so_and_sends_nothing(self) -> None:
        out = self.scenario("not-running")
        self.assert_drawn(out, "Not running: start it from its space.")
        self.assertEqual(out["calls"], [chat("read", "blog", "--json", "--limit", "200", "--read-token-stdin")])
        self.assertEqual(out["input"], "hello")

    def test_a_blocked_thread_offers_its_terminal_and_does_nothing_else(self) -> None:
        out = self.scenario("blocked")
        self.assert_drawn(out, "Waiting on a prompt in its terminal.", "Open terminal")
        self.assertEqual(out["runs"], [["tab.select", {"id": "tab-shop"}]])
        self.assertEqual([c[3] for c in out["calls"]], ["read"])

    def test_in_a_view_the_row_over_it_is_its_header_and_its_team_button_opens_the_panel(self) -> None:
        out = self.scenario("face")
        self.assertNotIn("chat-terminal", out["ids"])
        self.assertNotIn("chat-team", out["ids"])
        self.assertIn("team-close", out["ids"])  # the panel, opened by the team button over the chat
        self.assertEqual(out["runs"], [])

    def test_in_a_view_a_file_goes_in_the_views_viewer_and_no_pane_is_split(self) -> None:
        out = self.scenario("face-file")
        self.assertEqual(out["runs"], [])
        self.assertEqual([c for c in out["calls"] if c[3] == "view"], [
            chat("view", "/srv/reports/weekly.md", "--thread", "manager", "--overlay", "--json"),
            chat("view", "/srv/shop/PLAN.md", "--thread", "manager", "--overlay", "--json")])

    def test_docked_it_shows_its_own_thread_and_opens_its_terminal(self) -> None:
        out = self.scenario("docked")
        self.assertEqual(out["selected"], "shop")
        self.assertNotIn("thread-manager", out["ids"])          # no list of threads: the tab is shop's
        self.assertEqual(out["runs"], [["tab.select", {"id": "tab-shop"}]])
        self.assertIn(chat("read", "shop", "--json", "--limit", "200", "--read-token-stdin"), out["setup"])

    def test_docked_another_thread_is_shown_in_its_own_tab_not_here(self) -> None:
        out = self.scenario("docked-other")
        self.assertEqual(out["selected"], "shop")
        self.assertEqual(out["runs"], [["tab.select", {"id": "tab-manager"}]])

    def test_off_unlinked_or_another_release_is_one_sentence_and_no_data(self) -> None:
        cases = {
            "off": "Chat is off in /srv/cos-home: set [chat] enabled = true in its manager.toml.",
            "no-home": "No chief-of-staff home is linked to this Herdr: "
            "run core/bin/chat.py install-mod in your manager home.",
            "old-cli": "This window and /srv/cos-home are different releases (window v6, CLI v2): pull /srv/cos-home, "
            "then reload the mod.",
        }
        for scenario, sentence in cases.items():
            out = self.scenario(scenario)
            self.assertEqual(out["problem"], sentence, scenario)
            self.assertIn(sentence, out["texts"], scenario)
            self.assertEqual(out["rows"], 0, scenario)
            self.assertLessEqual(len(out["setup"]), 1, scenario)  # at most `version`: nothing read past it

    def test_the_side_panel_shows_the_team_the_inbox_and_the_traffic(self) -> None:
        out = self.scenario("panel")
        self.assertEqual(out["calls"], [chat("traffic", "--json", "--read-token-stdin")])
        self.assertIn("team-t3a1", out["ids"])
        self.assertIn("inbox-blog-3", out["ids"])
        self.assertIn("traffic-1234", out["ids"])
        out = self.scenario("traffic-off")
        self.assert_drawn(out, "this home has no bus log")
        self.assertFalse([i for i in out["ids"] if i.startswith("traffic-")])

    def test_an_inbox_item_shows_its_thread(self) -> None:
        self.assertEqual(self.scenario("inbox")["selected"], "blog")

    def test_typing_in_the_reply_forwards_the_first_character_only(self) -> None:
        out = self.scenario("type-to-composer")
        self.assertEqual(out["input"], "two É")
        self.assertEqual(out["selection"], {"start": 5, "end": 5})
        self.assertEqual(out["mid"], {"focus": 1, "handled": 1})

    def test_reply_presses_bubble_in_docked_chat_but_do_not_drag_the_preview(self) -> None:
        self.assertEqual(self.scenario("selection-press")["mid"], {"docked": False, "floating": True})

    def test_a_rendered_link_copies_or_opens_its_full_destination(self) -> None:
        out = self.scenario("link-actions")["mid"]
        url = "https://example.test/docs?name=two%20words&mode=copy#section"
        self.assertEqual(out["copied"], url)
        self.assertEqual(out["opened"], url)
        self.assertEqual(out["fullMessage"], f"See [the guide]({url}).")
        self.assertEqual(out["closed"], ["overlay-1", "overlay-2"])
        self.assertEqual(out["popup"]["kind"], "popup")
        self.assertEqual(out["popup"]["at"], {"x": 30, "y": 40})

    def test_a_file_offers_its_path_and_folder_never_the_file(self) -> None:
        out = self.scenario("file-folder")
        self.assertIn(out["calls"], ([["xdg-open", "/srv/reports"]], [["open", "/srv/reports"]]))
        self.assertEqual(out["clipboard"], "/srv/reports/weekly.md")

    def test_a_file_and_an_items_file_open_in_the_doc_viewer_beside_the_chat(self) -> None:
        out = self.scenario("file-view")  # View, the file's name, then the Attention card's file line
        # Each one closes the viewer in the shown tab and splits this chat's own pane, never the other tab's.
        split = {"direction": "right", "mod": "doc", "pane": "p1"}
        close = ["pane.close", {"pane": "p2"}]
        self.assertEqual(out["runs"],
                         [close, ["pane.split", {**split, "props": {"path": "/srv/reports/weekly.md"}}]] * 2
                         + [close, ["pane.split", {**split, "props": {"path": "/srv/shop/PLAN.md"}}]])
        self.assertEqual(out["calls"], [])  # nothing runs the file

    def test_an_image_in_a_message_opens_large_in_the_doc_viewer_beside_the_chat(self) -> None:
        out = self.scenario("image-view")
        self.assertEqual(
            out["runs"],
            [["pane.split", {"direction": "right", "mod": "doc", "pane": "p1",
                             "props": {"path": "/herdr/cache/chat/1-aa.png"}}]],
        )

    def test_the_records_folder_is_watched_when_the_cli_names_it(self) -> None:
        self.assertIn("/srv/sessions/manager", self.scenario("live")["watched"])  # read's `folder`
        self.assertNotIn("", self.scenario("not-running")["watched"])  # a stopped thread names none

    def test_the_scripted_source_draws_in_the_same_view_and_runs_nothing(self) -> None:
        out = self.scenario("demo")
        self.assertEqual(out["setup"] + out["calls"], [])
        self.assertEqual(out["runs"], [])
        self.assert_drawn(
            out,
            "Preview · demo replies, not connected",
            "Hours this week",
            "Hub messages per day",
            "Demo: nothing was sent.",
        )

    def test_the_tours_chat_button_opens_the_scripted_window_and_nothing_else(self) -> None:
        r = subprocess.run([str(NODE), str(HARNESS), "tour"], capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            json.loads(r.stdout),
            {
                "overlays": [
                    {
                        "mod": "chat",
                        "props": {"source": "demo"},
                        "kind": "window",
                        "key": "chat",
                        "width": 960,
                        "height": 720,
                    }
                ],
                "runs": [],
                "calls": [],
                "errors": [],
            },
        )


if __name__ == "__main__":
    unittest.main()
