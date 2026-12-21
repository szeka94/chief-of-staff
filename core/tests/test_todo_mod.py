"""The TODO pane (core/herdr/todo: list.js reads TODO.md, main.js draws Now and ticks a line) under
Node, with stand-ins for Herdr's modules (todo_mod/harness.mjs). Skipped without node.
Run: python3 -m pytest -q core/tests/test_todo_mod.py"""

from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path

HARNESS = Path(__file__).resolve().parent / "todo_mod" / "harness.mjs"
NODE = shutil.which("node")


@unittest.skipUnless(NODE, "node isn't on PATH: the TODO pane's tests run its JavaScript under Node")
class Todo(unittest.TestCase):
    seen: dict

    @classmethod
    def setUpClass(cls) -> None:
        r = subprocess.run([NODE, str(HARNESS)], capture_output=True, text=True, timeout=120, check=False)
        if r.returncode != 0:
            raise AssertionError(r.stderr)
        cls.seen = json.loads(r.stdout)

    def test_no_task_failed(self) -> None:
        self.assertEqual(self.seen["errors"], [])

    def test_now_is_the_items_under_its_heading_in_order_and_a_number_is_not_a_tag(self) -> None:
        parse = self.seen["parse"]
        self.assertEqual(parse["lines"], [8, 9, 10, 11, 12])
        self.assertEqual(parse["done"], [True, False, False, False, False])
        self.assertEqual(parse["tags"], [["shop"], ["shop"], ["blog"], ["shop"], []])
        self.assertEqual(parse["untagged"], "Worker on #309 for blog")
        self.assertEqual(parse["next"], 9)

    def test_an_initiative_sees_its_own_tagged_lines(self) -> None:
        self.assertEqual(self.seen["parse"]["shop"], [8, 9, 11])
        self.assertEqual(self.seen["parse"]["blog"], [10])  # the tag is matched whatever its case
        self.assertEqual(self.seen["shop"], {"rows": [8, 9, 11], "next": 9})

    def test_no_now_heading_or_no_item_under_it_is_nothing(self) -> None:
        self.assertEqual(self.seen["parse"]["none"], [])
        self.assertEqual(self.seen["parse"]["empty"], [])
        self.assertEqual(self.seen["noNow"], ["todo", "todo-body"])  # no heading, no placeholder
        self.assertEqual(self.seen["notMine"], ["todo", "todo-body"])
        self.assertEqual(self.seen["listOnly"], ["todo-list-head"])  # the list without a Now block

    def test_a_tick_changes_that_one_box_and_keeps_every_other_byte(self) -> None:
        self.assertTrue(self.seen["tick"]["crlf"])
        self.assertTrue(self.seen["manager"]["onlyThatLine"])
        self.assertEqual(self.seen["manager"]["writes"], 1)

    def test_a_tick_is_refused_when_the_line_moved_changed_or_is_done(self) -> None:
        tick = self.seen["tick"]
        self.assertIn("moved or changed", tick["moved"])
        self.assertIn("moved or changed", tick["changed"])
        self.assertIn("not an open item", tick["ticked"])

    def test_the_manager_sees_every_line_and_next_moves_on_after_a_tick(self) -> None:
        manager = self.seen["manager"]
        self.assertEqual(manager["rows"], [8, 9, 10, 11, 12])
        self.assertEqual(manager["next"], 9)
        self.assertEqual(manager["nextAfter"], 10)
        self.assertFalse(manager["doneClickable"])

    def test_a_click_on_a_line_that_moved_writes_nothing_and_shows_the_file_again(self) -> None:
        moved = self.seen["moved"]
        self.assertEqual(moved["writes"], 0)
        self.assertTrue(moved["same"])
        self.assertIn("Not ticked", moved["note"])
        self.assertEqual(moved["rows"][0], 5)  # the new first step is shown, and is Next
        self.assertEqual(moved["next"], 5)

    def test_a_change_between_the_read_and_the_write_is_kept_and_the_tick_refused(self) -> None:
        race = self.seen["race"]
        self.assertEqual((race["writes"], race["refused"]), (0, 1))
        self.assertTrue(race["kept"])
        self.assertIn("changed while it was being written", race["note"])

    def test_a_moved_now_line_trades_places_with_its_neighbour_and_next_follows(self) -> None:
        move = self.seen["move"]
        self.assertFalse(move["topUp"])
        self.assertFalse(move["lastDown"])
        self.assertTrue(move["down"])  # only those two lines changed places
        self.assertEqual(move["next"], 9)
        self.assertEqual(move["nextText"], "Worker on #309 for blog #blog")

    def test_in_an_initiative_s_space_a_line_moves_past_the_lines_it_does_not_show(self) -> None:
        self.assertTrue(self.seen["move"]["mine"])
        self.assertEqual(self.seen["move"]["mineNext"], "Second shop thing #shop")

    def test_a_move_is_refused_when_the_file_changed_since_it_was_shown(self) -> None:
        refused = self.seen["move"]["refused"]
        self.assertEqual(refused["writes"], 0)
        self.assertIn("Not moved", refused["note"])
        self.assertIn("moved or changed", self.seen["move"]["pure"])

    def test_the_list_is_every_open_item_outside_now_and_done_today_sub_items_left_out(self) -> None:
        listed = self.seen["open"]
        self.assertEqual(listed["lines"], [17, 21, 22, 24, 27])
        self.assertEqual(listed["under"], ["Shop", "Blog", "Blog", "Garden", "Agents"])
        self.assertEqual(listed["agents"], [False, False, False, False, True])

    def test_the_manager_s_groups_are_by_first_tag_else_by_heading_in_file_order(self) -> None:
        self.assertEqual(self.seen["open"]["groups"], [["shop", [17, 22, 27]], ["blog", [21]], ["Garden", [24]]])

    def test_an_initiative_lists_its_own_items_wherever_they_are_filed(self) -> None:
        self.assertEqual(self.seen["shopList"], [17, 22, 27])

    def test_groups_start_folded_a_click_opens_one_and_it_is_remembered(self) -> None:
        self.assertEqual(self.seen["folded"]["groups"], ["todo-group-shop", "todo-group-blog", "todo-group-Garden"])
        self.assertEqual(self.seen["folded"]["items"], [])
        self.assertEqual(self.seen["opened"], [21])
        self.assertEqual(self.seen["remembered"], [21])  # a new copy of the pane
        self.assertEqual(self.seen["foldedAgain"], [])

    def test_no_todo_file_says_so(self) -> None:
        self.assertEqual(self.seen["missing"], "No TODO.md in /srv/m.")


if __name__ == "__main__":
    unittest.main()
