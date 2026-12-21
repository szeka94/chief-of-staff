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

    def test_an_error_item_reads_done_and_dismiss_and_done_sends_an_empty_answer(self) -> None:
        out = self.click("error-done")
        self.assertEqual(out["calls"][0][:4], ["answer", "A", "--data", '{"choice":"","answers":{},"note":""}'])

    def test_submit_clicked_twice_answers_once(self) -> None:
        out = self.click("submit-twice")
        self.assertEqual([a[:2] for a in out["calls"]], [["answer", "A"]])

    def test_a_read_of_the_item_just_answered_shows_no_error(self) -> None:
        # The queue changed while A's answer was on its way, and a read from just before A closed
        # listed it still: the pane read A again, after it closed. That failed read must not end up
        # in red under the next item.
        out = self.click("answered-under-a-read")
        self.assertEqual([a[:2] for a in out["calls"]], [["answer", "A"]])
        self.assertEqual(out["selected"], "B")
        self.assertEqual(out["flash"], {"text": "Sent.", "error": False})

    def test_an_item_closed_while_it_is_read_moves_on(self) -> None:
        out = self.click("closed-while-reading")
        self.assertEqual(out["selected"], "B")
        self.assertFalse((out["flash"] or {}).get("error"), out["flash"])

    def test_drop_drops_the_item(self) -> None:
        out = self.click("drop")
        self.assertEqual([a[:2] for a in out["calls"]], [["drop", "A"]])
        self.assertEqual(out["calls"][0][-2:], ["--panel-token", "tok"])
        self.assertEqual(out["selected"], "B")

    def test_end_sends_the_agent_back(self) -> None:
        out = self.click("end")
        self.assertEqual([a[0] for a in out["calls"]], ["discuss", "back"])
        self.assertEqual(out["calls"][1], ["back", "--from", "s1:t1"])
        self.assertIsNone(out["discussing"])
        self.assertEqual(out["flash"]["text"], "agent-1 is back in its own tab.")

    def test_end_discussion_sends_the_agent_back(self) -> None:
        out = self.click("end-discussion")
        self.assertEqual([a[0] for a in out["calls"]], ["discuss", "back"])
        self.assertIsNone(out["discussing"])

    def test_next_item_sends_the_agent_back_and_shows_the_next(self) -> None:
        out = self.click("next-item")
        self.assertEqual([a[0] for a in out["calls"]], ["discuss", "back"])
        self.assertEqual(out["selected"], "B")

    def test_a_starting_initiative_manager_is_asked_for_again_until_it_is_below(self) -> None:
        out = self.click("starting")
        self.assertEqual([a[:2] for a in out["calls"]], [["discuss", "A"]] * 3)
        self.assertEqual(out["discussing"], {"terminal": "agent-1", "item": "A"})
        self.assertIn("agent-1", out["flash"]["text"])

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
