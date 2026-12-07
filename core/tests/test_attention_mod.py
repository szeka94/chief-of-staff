"""The Attention mod's buttons (core/herdr/attention/main.js), clicked under Node with stand-ins for
Herdr's modules (attention_mod/). As in Herdr, the cx a click handler gets goes stale once the
handler returns, so a button whose work awaits must do it in a task (cx.spawn): kept past an await,
the click's cx throws, the answer is never sent and the panel stays busy. Skipped without node.
Run: python3 -m pytest -q core/tests/test_attention_mod.py"""

from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path

HARNESS = Path(__file__).resolve().parent / "attention_mod" / "harness.mjs"
NODE = shutil.which("node")


@unittest.skipUnless(NODE, "node isn't on PATH: the Attention mod's click tests run main.js under Node")
class ModClicks(unittest.TestCase):
    """Items A, B and C; the pane shows A. Each scenario clicks, then reports what the CLI was asked
    to do, what Herdr was asked to run, and the pane's state."""

    def click(self, scenario: str) -> dict:
        r = subprocess.run([NODE, str(HARNESS), scenario], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["errors"], [])
        self.assertFalse(out["busy"], "the pane stayed busy: every button would do nothing from now on")
        return out

    def test_submit_answers_the_item_and_moves_on(self) -> None:
        out = self.click("submit")
        self.assertEqual(len(out["calls"]), 1, out["calls"])
        args = out["calls"][0]
        self.assertEqual(args[:2], ["answer", "A"])
        self.assertEqual(args[-2:], ["--panel-token", "tok"])
        self.assertEqual(out["flash"], {"text": "Sent.", "error": False})
        self.assertEqual(out["selected"], "B")

    def test_submit_clicked_twice_answers_once(self) -> None:
        out = self.click("submit-twice")
        self.assertEqual([a[:2] for a in out["calls"]], [["answer", "A"]])

    def test_drop_drops_the_item(self) -> None:
        out = self.click("drop")
        self.assertEqual([a[:2] for a in out["calls"]], [["drop", "A"]])
        self.assertEqual(out["calls"][0][-2:], ["--panel-token", "tok"])
        self.assertEqual(out["selected"], "B")

    def opened(self, out: dict) -> list:
        return [o for o in out["overlays"] if o[0] == "open"]

    def closed(self, out: dict) -> list:
        return [o[1] for o in out["overlays"] if o[0] == "close"]

    def test_discuss_shows_the_agent_in_a_window_over_the_item(self) -> None:
        out = self.click("discuss")
        self.assertEqual(out["calls"], [["discuss", "A"]])                  # nothing to say where: nothing moves
        ((_, spec, id),) = self.opened(out)
        self.assertEqual((spec["kind"], spec["key"]), ("window", "attention-discuss"))
        bar, term = spec["layout"]["children"]
        self.assertEqual(term["content"], {"terminal": "agent-1"})
        self.assertEqual(bar["content"]["props"]["part"], "titlebar")
        self.assertEqual(bar["content"]["props"]["title"], "shop manager · from shop / im")
        self.assertEqual((bar["content"]["props"]["tab"], bar["content"]["props"]["pane"]), ("t1", "p1"))
        self.assertNotIn("pane.focus", [r[0] for r in out["runs"]])          # it would show the agent's own tab
        self.assertEqual(out["shared"], {"item": "A", "terminal": "agent-1", "tab": "t1", "pane": "p1",
                                         "overlay": id, "open": True, "hidden": False})
        self.assertFalse([r for r in out["runs"] if r[0] in ("terminal.park", "terminal.keep")])

    def test_end_closes_the_window_and_leaves_the_agent_running(self) -> None:
        out = self.click("end")
        self.assertEqual(out["calls"], [["discuss", "A"], ["end", "agent-1"]])
        self.assertEqual(self.closed(out), ["ov1"])
        self.assertIsNone(out["discussing"])
        self.assertIsNone(out["shared"])
        self.assertEqual(out["flash"]["text"], "shop manager keeps running in its tab.")

    def test_end_closes_what_discuss_opened(self) -> None:
        out = self.click("end-opened")
        self.assertEqual(out["calls"], [["discuss", "A"], ["end", "agent-9"]])
        self.assertEqual(self.closed(out), ["ov1"])
        self.assertEqual(out["flash"]["text"], "Closed the assistant: Discuss resumes it.")

    def test_another_item_shown_ends_the_discussion(self) -> None:
        out = self.click("next-shown")
        self.assertEqual(out["calls"], [["discuss", "A"], ["end", "agent-1"]])
        self.assertEqual(self.closed(out), ["ov1"])
        self.assertEqual(out["selected"], "B")
        self.assertIsNone(out["discussing"])

    def test_next_item_ends_the_discussion_and_shows_the_next(self) -> None:
        out = self.click("next-item")
        self.assertEqual([a[0] for a in out["calls"]], ["discuss", "end"])
        self.assertEqual(self.closed(out), ["ov1"])
        self.assertEqual(out["selected"], "B")

    def test_a_window_closed_by_its_x_shows_again_and_ends_with_end_discussion(self) -> None:
        out = self.click("window-closed")
        self.assertEqual(out["calls"], [["discuss", "A"], ["discuss", "A"], ["end", "agent-1"]])
        self.assertEqual(len(self.opened(out)), 2)
        self.assertIsNone(out["discussing"])

    def test_a_window_hidden_by_another_tab_opens_again_when_its_tab_is_shown(self) -> None:
        out = self.click("tab-hidden")
        self.assertEqual(out["calls"], [["discuss", "A"]])                   # the same agent: no CLI call
        self.assertEqual(len(self.opened(out)), 2)
        self.assertEqual((out["shared"]["open"], out["shared"]["hidden"]), (True, False))

    def test_an_agent_in_the_pane_s_own_tab_is_focused_not_windowed(self) -> None:
        out = self.click("here")
        self.assertEqual(self.opened(out), [])
        self.assertIn(["pane.focus", {"terminal": "agent-1"}], out["runs"])

    def test_closing_the_pane_ends_the_discussion(self) -> None:
        out = self.click("close-discussing")
        self.assertEqual(out["calls"], [["discuss", "A"], ["end", "agent-1"]])
        self.assertEqual(self.closed(out), ["ov1"])
        self.assertIn(["pane.close", {"pane": "p1"}], out["runs"])

    def test_the_pane_sends_home_what_an_earlier_release_moved_here(self) -> None:
        out = self.click("start")
        self.assertIn(["back", "--from", "s1:t1"], out["started"] + out["calls"])

    def test_a_starting_initiative_manager_is_asked_for_again_until_it_is_shown(self) -> None:
        out = self.click("starting")
        self.assertEqual([a[:2] for a in out["calls"]], [["discuss", "A"]] * 3)
        self.assertEqual((out["discussing"]["terminal"], out["discussing"]["item"]), ("agent-1", "A"))
        self.assertEqual(len(self.opened(out)), 1)
        self.assertIn("shop manager", out["flash"]["text"])

    def test_moving_on_stops_asking(self) -> None:
        out = self.click("starting-moved-on")
        self.assertEqual([a[:2] for a in out["calls"]], [["discuss", "A"]])
        self.assertEqual(out["selected"], "B")

    def test_close_closes_the_pane(self) -> None:
        out = self.click("close")
        self.assertIn(["pane.close", {"pane": "p1"}], out["runs"])

    def test_the_sections_refresh_reads_the_queue_again(self) -> None:
        out = self.click("refresh")
        self.assertEqual(out["lists"], 1)


if __name__ == "__main__":
    unittest.main()
