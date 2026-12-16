"""The space view's header mod (core/herdr/space-view): which child of the layout's stack it shows for
the shown space and tab, the Chat/Terminal switch, the terminal coming up by itself, and a file on
top until closed.

Skipped without node. Run: python3 -m pytest -q core/tests/test_space_view.py"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MOD = ROOT / "core/herdr/space-view"
HARNESS = ROOT / "core/tests/chat_mod/space_view.mjs"
NODE = shutil.which("node")
MANAGER = "👑 manager"


def select(child: str) -> list[object]:
    return ["layout.select", {"stack": "space-view", "child": child}]


class Shape(unittest.TestCase):
    def test_it_is_put_only_where_the_layout_puts_it_and_runs_no_program(self) -> None:
        mod = json.loads((MOD / "mod.json").read_text(encoding="utf-8"))
        self.assertEqual(mod["place"], "none")
        self.assertEqual(
            {p["command"] for p in mod["palette"]},
            {"space-view.toggle", "space-view.chat", "space-view.terminal", "space-view.close"},
        )
        text = (MOD / "main.js").read_text(encoding="utf-8")
        self.assertNotIn("exec(", text)
        self.assertLessEqual(
            set(re.findall(r'^import .* from "([^"]+)";', text, re.MULTILINE)), {"gpui-kit", "gpui-base", "herdr"}
        )

    def test_its_key_is_for_the_views_layout_only(self) -> None:
        keys = json.loads((MOD / "keys.json").read_text(encoding="utf-8"))
        self.assertEqual(keys, {"layout:attention": {"ctrl-`": "space-view.toggle"}})


@unittest.skipUnless(NODE, "node isn't on PATH: the header runs main.js under Node")
class Header(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        r = subprocess.run([str(NODE), str(HARNESS)], capture_output=True, text=True, timeout=60, check=False)
        if r.returncode != 0:
            raise AssertionError(r.stderr)
        cls.out = json.loads(r.stdout)

    def test_the_agents_tab_shows_its_face_and_anything_else_the_terminal(self) -> None:
        self.assertEqual(
            self.out["children"],
            {
                "managerFront": "sv-m",  # the front face, the chat by default
                "managerTerminal": "main",
                "anotherTab": "main",  # a worker's tab of the same space: plain Herdr
                "noView": "main",  # a space nobody declared a view for
                "shopFront": "main",  # front = "terminal"
                "overlay": "space-view-overlay",
                "overlayGone": "sv-m",  # closed elsewhere: back to the front
            },
        )
        self.assertEqual(self.out["faceDefault"], "chat")

    def test_the_terminal_comes_up_when_the_agent_needs_the_owner_or_its_tab_gains_a_pane(self) -> None:
        self.assertEqual(self.out["noticed"], {"first": [], "blocked": ["shop"], "split": ["shop"], "stillBlocked": []})

    def test_the_switch_selects_the_child_and_the_keyboard_goes_with_the_terminal(self) -> None:
        commands = self.out["commands"]
        self.assertEqual(commands["first"], [select("sv-m")])
        self.assertEqual(commands["toTerminal"], [select("main"), ["pane.focus", {"pane": "p-t1"}]])
        self.assertEqual(commands["back"], [select("sv-m")])
        self.assertEqual(commands["shared"]["face"], {"space": MANAGER, "face": "terminal"})

    def test_from_another_tab_the_agents_tab_comes_first(self) -> None:
        self.assertEqual(self.out["fromAnotherTab"], {"runs": [["tab.select", {"id": "tb-m"}]], "face": "terminal"})

    def test_a_file_on_top_until_closed_then_the_face_it_covered(self) -> None:
        overlay = self.out["overlay"]
        self.assertEqual(
            overlay["shown"]["runs"], [["layout.select", {"stack": "space-view", "child": "space-view-overlay"}]]
        )
        self.assertEqual(overlay["shown"]["doc"], {"space": MANAGER, "path": "/srv/plan.md"})
        self.assertEqual(overlay["closed"]["face"], "terminal")
        self.assertIsNone(overlay["closed"]["doc"])
        self.assertEqual(json.loads(overlay["closed"]["file"]), {})  # gone from the file too
        self.assertEqual(overlay["again"], "terminal")  # the same one doesn't come back


if __name__ == "__main__":
    unittest.main()
