"""The chat-toggle mod (core/herdr/chat-toggle): one key or palette command switches the shown space
between its chat tab and its agent's terminal tab, in every thread's space, from the thread list.

Skipped without node. Run: python3 -m pytest -q core/tests/test_chat_toggle.py"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MOD = ROOT / "core/herdr/chat-toggle"
HARNESS = ROOT / "core/tests/chat_mod/toggle.mjs"
NODE = shutil.which("node")


class Shape(unittest.TestCase):
    def test_it_is_an_overlay_opened_by_name_and_runs_only_the_chat_cli(self) -> None:
        mod = json.loads((MOD / "mod.json").read_text(encoding="utf-8"))
        self.assertEqual(mod["place"], "none")
        self.assertIn("overlay", mod)
        self.assertEqual([p["args"] for p in mod["palette"]], [{"name": "chat-toggle"}])
        text = (MOD / "main.js").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"(?<![.\w])exec\(([^,]+),", text), ['"python3"'])
        self.assertLessEqual(set(re.findall(r'^import .* from "([^"]+)";', text, re.MULTILINE)), {"gpui-kit", "herdr"})


@unittest.skipUnless(NODE, "node isn't on PATH: the toggle runs main.js under Node")
class Toggle(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        r = subprocess.run([str(NODE), str(HARNESS)], capture_output=True, text=True, timeout=60, check=False)
        if r.returncode != 0:
            raise AssertionError(r.stderr)
        cls.out = json.loads(r.stdout)

    def test_every_case_reads_the_thread_list_once_and_closes_itself(self) -> None:
        for name, case in self.out.items():
            self.assertEqual(case["calls"], [["chat.py", "--home", "/srv/cos-home", "threads", "--json"]], name)
            self.assertEqual(case["closed"], ["mod-chat-toggle"], name)

    def test_from_the_chat_it_shows_the_agents_tab(self) -> None:
        self.assertEqual(self.out["manager-chat"]["runs"], [["tab.select", {"id": "tb-mgr"}]])
        self.assertEqual(self.out["initiative-chat"]["runs"], [["tab.select", {"id": "tb-shop-agent"}]])

    def test_from_the_agents_tab_it_shows_the_chat_and_settles_the_terminal(self) -> None:
        self.assertEqual(
            self.out["manager-terminal"]["runs"],
            [["tab.select", {"id": "tb-chat"}], ["tab.settle", {"id": "tb-mgr"}]],
        )

    def test_from_another_tab_it_shows_the_chat_and_settles_nothing(self) -> None:
        self.assertEqual(self.out["initiative-other-tab"]["runs"], [["tab.select", {"id": "tb-shop-talk"}]])

    def test_without_a_terminal_or_a_chat_tab_it_says_so_and_changes_nothing(self) -> None:
        self.assertEqual(self.out["not-running"], {**self.out["not-running"], "runs": [],
                                                   "toasts": ["blog isn't running: there is no terminal to show."]})
        self.assertEqual(self.out["no-chat-tab"]["runs"], [])
        self.assertEqual(self.out["no-chat-tab"]["toasts"], ["blog has no chat tab."])

    def test_docked_as_a_pane_it_zooms_the_terminal_or_the_chat_in_the_agents_tab(self) -> None:
        self.assertEqual(self.out["pane-chat-shown"]["runs"], [["pane.zoom", {"pane": "pt9"}]])
        self.assertEqual(self.out["pane-terminal-shown"]["runs"], [["pane.zoom", {"pane": "pc"}]])
        self.assertEqual(self.out["pane-other-tab"]["runs"],
                         [["tab.select", {"id": "tb-d-agent"}], ["pane.zoom", {"pane": "pc"}]])


if __name__ == "__main__":
    unittest.main()
