"""The space view's header mod (core/herdr/space-view): which copy leads, the slot's child it shows for
the shown space and tab, the Chat/Terminal switch, the terminal coming up by itself, a pane split into
the agent's tab shown beside the chat in both faces, the face put back after a re-layout, the side
panes, and a file in the viewer until closed.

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
    def test_it_is_put_only_where_the_layout_puts_it_and_runs_only_herdrs_cli(self) -> None:
        mod = json.loads((MOD / "mod.json").read_text(encoding="utf-8"))
        self.assertEqual(mod["place"], "none")
        self.assertEqual(
            {p["command"] for p in mod["palette"]},
            {"space-view.toggle", "space-view.chat", "space-view.terminal", "space-view.close",
             "space-view.next-tab", "space-view.prev-tab"},
        )
        text = (MOD / "main.js").read_text(encoding="utf-8")
        # Two programs: Herdr's own CLI, for a layout.set too deep for run(), and the home's
        # carry-panes.py, which moves the side panes between the two faces.
        self.assertEqual(re.findall(r"exec\((.*?), ", text), ['"env"', '"python3"'])
        self.assertIn("/core/bin/carry-panes.py`, from, to]", text)
        self.assertIn('[`HERDR_APP_HOME=${appHome()}`, "herdr-app", "do", "layout.set",', text)
        self.assertLessEqual(
            set(re.findall(r'^import .* from "([^"]+)";', text, re.MULTILINE)), {"gpui-kit", "gpui-base", "herdr"}
        )

    def test_its_key_is_for_the_views_layout_only(self) -> None:
        keys = json.loads((MOD / "keys.json").read_text(encoding="utf-8"))
        self.assertEqual(keys, {"layout:attention": {
            "ctrl-`": "space-view.toggle", "ctrl-tab": "space-view.next-tab", "ctrl-shift-tab": "space-view.prev-tab",
        }})


@unittest.skipUnless(NODE, "node isn't on PATH: the header runs main.js under Node")
class Header(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        r = subprocess.run([str(NODE), str(HARNESS)], capture_output=True, text=True, timeout=60, check=False)
        if r.returncode != 0:
            raise AssertionError(r.stderr)
        cls.out = json.loads(r.stdout)

    def test_cycling_into_chat_selects_the_layout_before_the_tab(self) -> None:
        out = self.out["cycle"]
        expected = [select("sv-m"), ["tab.select", {"id": "tb-m"}]]
        self.assertEqual(out["backwards"], expected)
        self.assertEqual(out["wrap"], expected)
        self.assertEqual(out["terminal"], [["tab.next", None]])
        self.assertEqual(out["other"], [["tab.next", None]])

    def test_native_switch_opens_once_and_selects_existing_tabs_by_id(self):
        result = self.out["native"]
        self.assertEqual(result["opened"][0], ["tab.new", {"space": f"sp-{MANAGER}", "name": "chat",
                         "mod": "chat", "props": {"thread": "manager", "nativeManager": True}, "focus": True}])
        self.assertEqual(result["reused"], [["tab.select", {"id": "tb-chat"}]])
        self.assertEqual(result["returned"], [["tab.select", {"id": "tb-m"}]])

    def test_a_restart_adopts_the_chat_its_space_has(self) -> None:
        """The agent's tab is new after a restart: its chat is the one there, paired again; no chat 2."""
        restart = self.out["oneChat"]["restart"]
        self.assertEqual(restart["runs"], [])
        self.assertEqual(restart["pair"], {"tab": "tb-chat", "pane": "p-chat"})

    def test_a_chat_pane_with_a_new_id_is_adopted(self) -> None:
        restored = self.out["oneChat"]["restored"]
        self.assertEqual(restored["runs"], [])
        self.assertEqual(restored["pair"], {"tab": "tb-chat", "pane": "p-new"})

    def test_a_space_without_a_chat_gets_one_in_the_background_once(self) -> None:
        missing = self.out["oneChat"]["missing"]
        self.assertEqual(missing["first"], [["tab.new", {"space": "sp-shop", "name": "chat 2", "mod": "chat",
                         "props": {"thread": "shop", "nativeManager": True}, "focus": False}]])
        self.assertEqual(missing["again"], [])                 # asked already: not a second tab
        self.assertEqual(missing["after"], {"runs": [], "pair": {"tab": "tb-new", "pane": "p-new"}})

    def test_two_tabs_with_the_agents_name_open_nothing(self) -> None:
        self.assertEqual(self.out["oneChat"]["ambiguous"], [])

    def test_pairs_for_tabs_that_are_gone_are_dropped_once_every_machine_is_loaded(self) -> None:
        pruned = self.out["oneChat"]["pruned"]
        self.assertIsNone(pruned["gone"])
        self.assertEqual(pruned["live"], {"tab": "tb-chat", "pane": "p-chat"})
        self.assertEqual(pruned["whileLoading"], {"tab": "tb-x", "pane": "p-x"})
        self.assertEqual(self.out["oneChat"]["stale"], ["space-view.pair.a"])

    def test_the_chat_is_the_saved_one_else_the_first_never_in_the_agents_tab(self) -> None:
        self.assertEqual(self.out["oneChat"]["chatIn"], {"saved": "p2", "first": "p2", "notTheAgents": None})

    def test_it_never_closes_settles_or_parks_a_tab_or_terminal(self) -> None:
        """The agent's tab and terminal stay as they are: cos restart, the hub's typed delivery,
        read_agent, Discuss and herdr_space find them by tab name, id and labels."""
        one = self.out["oneChat"]
        runs = [*one["restart"]["runs"], *one["restored"]["runs"], *one["missing"]["first"], *one["missing"]["again"],
                *one["missing"]["after"]["runs"], *one["ambiguous"]]
        self.assertEqual({r[0] for r in runs}, {"tab.new"})
        text = (MOD / "main.js").read_text(encoding="utf-8")
        for command in ("tab.close", "tab.settle", "terminal.park", "terminal.kill", "tab.rename"):
            self.assertNotIn(f'"{command}"', text, command)  # a pane's close stays the owner's own button

    def test_the_agents_tab_shows_its_face_and_anything_else_claude_codes_child(self) -> None:
        def want(child: str, side: str | None = None, viewer: bool = False) -> dict[str, object]:
            return {"child": child, "side": side, "viewer": viewer}

        self.assertEqual(
            self.out["wanted"],
            {
                "managerFront": want("sv-m"),  # the front face, the chat by default
                "managerTerminal": want("main"),
                "anotherTab": want("main"),  # a worker's tab of the same space: plain Herdr, no viewer
                "noView": want("main"),  # a space nobody declared a view for
                "shopFront": want("main", "sv-s-side", viewer=True),  # front = "terminal"; side and viewer stay
                "chatOff": want("main"),  # no chat face: Claude Code, whatever was asked
            },
        )
        self.assertEqual(self.out["faceDefault"], "chat")
        self.assertEqual(self.out["leadPane"], {"first": "p1", "zoomed": "p2"})
        self.assertEqual(self.out["agentPane"], {"agent": "p2", "exited": "p1"})  # where the agent's row goes

    def test_closing_an_agent_discuss_moved_here_sends_it_back_and_never_ends_it(self) -> None:
        close = self.out["paneClose"]                 # an adopted pane's header (beside the chat) too
        self.assertEqual(close["own"], ["pane.close", {"pane": "p1"}, "Close"])
        self.assertEqual(close["moved"][:1], ["attention.close"])          # Attention's End: back to its tab
        self.assertIn("would end it", close["moved"][2])
        self.assertIsNone(close["movedNoAttention"])                       # nothing here can send it back: no close
        self.assertEqual(close["backHome"], ["pane.close", {"pane": "p9"}, "Close"])   # in its own tab: a plain close
        self.assertEqual(close["modPane"], ["pane.close", {"pane": "pa"}, "Close"])

    def test_the_terminal_comes_up_when_the_agent_needs_the_owner_or_its_tab_gains_a_mod_pane(self) -> None:
        self.assertEqual(
            self.out["noticed"],
            {"first": [], "blocked": ["shop"], "split": [], "modPane": ["shop"], "stillBlocked": []},
        )  # a terminal pane split in keeps the face: the chat face shows it

    def test_the_terminal_panes_split_into_the_agents_tab_go_beside_its_chat(self) -> None:
        adopt = self.out["adopt"]
        self.assertEqual(adopt["strays"], [{"pane": "p-b", "terminal": "t2"}])  # not the agent's, a mod, another tab
        self.assertEqual(adopt["body"], ["sv-m-main", "sv-m-pane-t2"])
        head, term = adopt["pane"]
        self.assertEqual(head, {"mod": "space-view", "props": {"pane": "p-b", "terminal": "t2", "adopted": True}})
        self.assertEqual(term, {"terminal": "t2"})
        self.assertIsNone(adopt["again"])  # already shown: no new layout
        self.assertEqual(adopt["gone"], ["sv-m-main"])  # its pane closed
        self.assertIsNone(adopt["nothing"])
        self.assertEqual(adopt["wrapped"], ["sv-m-chat", "sv-m-pane-t2"])  # a layout built before adoption
        frame = {"background": "background", "border": {"width": 1, "color": "border"}, "radius": 11,
                 "focus": {"border": {"width": 1, "color": "accent"}}}
        self.assertEqual(adopt["frame"], frame)  # framed as the chat's column is
        self.assertIsNone(adopt["noChat"])

    def test_a_split_keeps_the_face_and_its_pane_belongs_to_the_view(self) -> None:
        split = self.out["split"]
        from_chat = split["fromChat"]
        self.assertEqual((from_chat["runs"], from_chat["active"]), (["layout.set"], "sv-m"))  # no flip to Terminal
        self.assertEqual(from_chat["body"], ["sv-m-main", "sv-m-pane-t2"])
        self.assertEqual(split["ofSide"]["body"], ["sv-m-main", "sv-m-pane-t2", "sv-m-pane-t3"])  # a split of that pane
        self.assertEqual(split["ofSide"]["active"], "sv-m")
        from_terminal = split["fromTerminal"]
        self.assertEqual((from_terminal["runs"], from_terminal["active"]), (["layout.set"], "main"))
        self.assertEqual(split["back"]["active"], "sv-m")  # the toggle: the chat with all three beside it
        self.assertEqual(split["back"]["body"], ["sv-m-main", "sv-m-pane-t2", "sv-m-pane-t3", "sv-m-pane-t4"])
        closed = split["closed"]
        self.assertEqual((closed["active"], closed["face"]), ("sv-m", "chat"))  # closing it leaves the view as it was
        self.assertEqual(closed["body"], ["sv-m-main", "sv-m-pane-t3", "sv-m-pane-t4"])
        self.assertFalse(split["sideLeads"])  # the header over a pane beside the chat never leads

    def test_in_a_layout_too_deep_for_a_mod_the_split_pane_still_goes_beside_the_chat(self):
        deep = self.out["deep"]
        self.assertTrue(deep["tooDeep"])                     # run() would refuse this tree
        self.assertIsNone(deep["error"])
        self.assertEqual(deep["cli"], [["env", "HERDR_APP_HOME=/herdr", "herdr-app", "do", "layout.set"]])
        self.assertEqual((deep["runs"], deep["active"], deep["viewer"]), (["layout.set"], "sv-m", False))
        self.assertEqual(deep["body"], ["sv-m-main", "sv-m-pane-t2"])

    def test_after_a_re_layout_the_face_is_selected_again(self) -> None:
        relaid = self.out["relaid"]
        self.assertEqual(relaid["first"], "sv-m")
        self.assertEqual(relaid["runs"], [select("sv-m")])
        self.assertEqual(relaid["active"], "sv-m")

    def test_one_copy_leads_the_one_on_screen_in_the_slot(self) -> None:
        lead = self.out["lead"]
        self.assertEqual(lead["before"], {"pane": True, "chat": False, "viewer": False, "shop": False})
        self.assertEqual(lead["after"], {"pane": False, "chat": True})  # the chat came up: its row leads
        self.assertEqual(lead["settled"], [])  # nothing asked twice

    def test_the_switch_moves_the_slot_and_the_keyboard_goes_with_claude_code(self) -> None:
        lead = self.out["lead"]
        self.assertEqual(lead["first"], {"runs": [select("sv-m")], "active": "sv-m"})
        self.assertEqual(lead["toTerminal"]["runs"], [select("main"), ["pane.focus", {"pane": "p-t1"}]])
        self.assertEqual(lead["toTerminal"]["face"], {"space": MANAGER, "face": "terminal"})
        self.assertEqual(lead["back"], {"runs": [select("sv-m")], "active": "sv-m"})  # a click on its row

    def test_from_another_tab_the_agents_tab_comes_first(self) -> None:
        self.assertEqual(self.out["fromAnotherTab"], {"runs": [["tab.select", {"id": "tb-m"}]], "face": "terminal"})

    def test_the_side_panes_show_on_the_agents_tab_only(self) -> None:
        side = self.out["side"]
        self.assertEqual(side["shown"]["runs"], [["layout.show", {"id": "sv-s-side"}]])
        self.assertEqual(side["shown"]["hidden"], {"side": False, "viewer": True})
        self.assertEqual(side["worker"]["runs"], [["layout.hide", {"id": "sv-s-side"}]])

    def test_a_file_in_the_viewer_beside_the_slot_until_its_x(self) -> None:
        viewer = self.out["viewer"]
        shown = viewer["shown"]
        self.assertEqual(shown["runs"], [["layout.show", {"id": "space-view-viewer"}]])
        self.assertEqual((shown["doc"], shown["active"]), ({"space": MANAGER, "path": "/srv/plan.md"}, "main"))
        closed = viewer["closed"]
        self.assertEqual(closed["runs"], [["layout.hide", {"id": "space-view-viewer"}]])  # no pane to close
        self.assertIsNone(closed["doc"])
        self.assertEqual(json.loads(closed["file"]), {})  # gone from the file too, so it doesn't come back

    def test_the_shown_face_gets_the_side_panes_the_other_holds(self) -> None:
        same = self.out["samePanes"]
        self.assertEqual(same["toTerminal"]["calls"], [["carry-panes.py", "tb-chat", "tb-m"]])
        self.assertEqual(same["toTerminal"]["runs"], [])  # no zoom either side: none made
        self.assertEqual(same["toChat"], [["carry-panes.py", "tb-m", "tb-chat"]])
        self.assertEqual(same["nothing"], [])

    def test_a_tab_with_a_discussed_agent_keeps_its_panes(self) -> None:
        self.assertEqual(self.out["samePanes"]["discuss"], [])

    def test_a_hidden_desk_stays_hidden_in_the_other_face(self) -> None:
        self.assertEqual(self.out["samePanes"]["hidden"], [["pane.zoom", {"pane": "p-t1"}]])
        self.assertEqual(self.out["samePanes"]["pure"]["unzoom"], [["pane.zoom", {"pane": "p-chat"}]])
        self.assertEqual(self.out["samePanes"]["pure"]["zoomedOnSide"], [])

    def test_a_failed_carry_is_said_and_not_tried_again_at_once(self) -> None:
        failed = self.out["samePanes"]["failed"]
        self.assertEqual(failed["calls"], 1)
        self.assertEqual(failed["said"], ["space-view: carrying the side panes failed: the layout kept changing"])

    def test_side_panes_are_mod_panes_but_the_chat(self) -> None:
        pure = self.out["samePanes"]["pure"]
        self.assertEqual(pure["side"], ["p-desk"])
        self.assertEqual(pure["main"], ["p-chat", "p-t1"])


if __name__ == "__main__":
    unittest.main()
