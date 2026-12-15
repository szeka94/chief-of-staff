"""The chat preview mod (core/herdr/chat-preview/) is a demo: it must stay one. It opens only when asked,
imports nothing that reaches an agent, and every hub call its traces show is a real hub tool with real
arguments, so the preview never promises a tool that doesn't exist. The replies run under Node (skipped
without it). Run: python3 -m pytest -q core/tests/test_chat_preview.py"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MOD = ROOT / "core/herdr/chat-preview"
GOLDEN = ROOT / "core/tests/golden/hub-tools.json"
NODE = shutil.which("node")
ALLOWED_IMPORTS = {"gpui-kit", "gpui-base", "herdr", "fs/promises", "os", "./demo.js", "./blocks.js"}

# Every reply the preview can give: each command, each suggestion, a plain message and a reply to an agent.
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


class Shape(unittest.TestCase):
    def test_opens_only_when_asked(self) -> None:
        mod = json.loads((MOD / "mod.json").read_text(encoding="utf-8"))
        self.assertEqual(mod["place"], "none")
        self.assertEqual(mod["overlay"]["kind"], "window")

    def test_imports_nothing_that_reaches_an_agent(self) -> None:
        for name in ("main.js", "blocks.js", "demo.js"):
            text = (MOD / name).read_text(encoding="utf-8")
            imports = set(re.findall(r'^import .* from "([^"]+)";', text, re.MULTILINE))
            self.assertLessEqual(imports, ALLOWED_IMPORTS, name)
        main = (MOD / "main.js").read_text(encoding="utf-8")
        # The one program it runs opens a file the owner saved.
        self.assertEqual(re.findall(r"\bexec\(([^,]+),", main), ['platform() === "darwin" ? "open" : "xdg-open"'])

    def test_icons_drawn_are_shipped_and_shipped_are_drawn(self) -> None:
        text = "".join((MOD / n).read_text(encoding="utf-8") for n in ("main.js", "blocks.js"))
        shipped = {p.stem for p in (MOD / "icons").glob("*.svg")}
        self.assertLessEqual(set(re.findall(r'icon\("([a-z-]+)"', text)), shipped)
        self.assertEqual({n for n in shipped if f'"{n}"' not in text}, set())

    def test_the_answer_trace_uses_the_answer_tools_arguments(self) -> None:
        main = (MOD / "main.js").read_text(encoding="utf-8")
        shown = re.search(r'name: "cos\.answer", args: `(\{[^`]*\})`', main)
        assert shown
        self.assertLessEqual(set(re.findall(r'"(\w+)":', shown.group(1))), hub_tools()["answer"])


@unittest.skipUnless(NODE, "node isn't on PATH: the preview's replies run demo.js under Node")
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


if __name__ == "__main__":
    unittest.main()
