"""One chat tab for each manager (core/lib/views/chats.py): which chats a space has, the one kept, and
what --fix closes: an extra chat's tab when it holds no terminal, else that chat pane alone."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from views import chats
from views.declare import View

SHOP = View(space="shop", tab="manager", thread="shop")
CHAT = {"mod": "chat", "props": {"thread": "shop", "nativeManager": True}}


def pane(pane_id: str, *, terminal: str | None = None, **content: object) -> dict:
    return {"pane": pane_id, "terminal": terminal, "mod": content.get("mod"), "props": content.get("props") or {}}


def space(*tabs: str) -> dict:
    return {"id": "sp-shop", "name": "shop", "tabs": [{"id": f"tb-{t}", "name": t} for t in tabs]}


class Plan(unittest.TestCase):
    def test_one_chat_is_left_alone(self) -> None:
        blocks = {"tb-manager": [pane("p1", terminal="t1")], "tb-chat": [pane("pc", **CHAT)]}
        [found] = chats.plan([space("manager", "chat")], blocks, [SHOP], {})
        self.assertEqual(found.actions(), [])
        self.assertEqual(found.said(), "shop: one chat, tab 'chat' (pane pc)")

    def test_the_paired_chat_is_kept_and_the_others_closed_never_a_terminal(self) -> None:
        blocks = {
            "tb-manager": [pane("p1", terminal="t1")],
            "tb-chat": [pane("pa", **CHAT), pane("pd", mod="project-desk")],
            "tb-chat 2": [pane("pb", **CHAT)],
            "tb-work": [pane("pw", terminal="t9"), pane("pc", **CHAT)],
        }
        pairs = {"space-view.pair.tb-manager": {"tab": "tb-chat 2", "pane": "pb"}}
        [found] = chats.plan([space("manager", "chat", "chat 2", "work")], blocks, [SHOP], pairs)
        self.assertEqual(found.keep.pane, "pb")
        self.assertEqual(
            found.actions(), [("tab.close", {"id": "tb-chat", "confirmed": True}), ("pane.close", {"pane": "pc"})]
        )
        said = found.said()
        self.assertIn("3 chats: keeps tab 'chat 2' (pane pb)", said)
        self.assertIn("closes tab 'chat' (pane pa, 2 pane(s), no terminal)", said)
        self.assertIn("closes the chat pane pc in tab 'work' (it has a terminal, which stays)", said)

    def test_without_a_pair_the_first_in_tab_order_is_kept(self) -> None:
        blocks = {"tb-b": [pane("pb", **CHAT)], "tb-a": [pane("pa", **CHAT)]}
        [found] = chats.plan([space("manager", "b", "a")], blocks, [SHOP], {"space-view.pair.tb-gone": {"pane": "pa"}})
        self.assertEqual(found.keep.pane, "pb")

    def test_other_chats_are_not_the_managers(self) -> None:
        blocks = {
            "tb-manager": [pane("pm", **CHAT)],  # in the agent's own tab
            "tb-x": [pane("px", mod="chat", props={"thread": "blog", "nativeManager": True})],
            "tb-y": [pane("py", mod="chat", props={"thread": "shop"})],  # not a manager's chat tab
        }
        [found] = chats.plan([space("manager", "x", "y")], blocks, [SHOP], {})
        self.assertEqual(found.chats, [])
        self.assertEqual(found.actions(), [("space-view.sync", {})])  # the space view opens it
        self.assertIn("no chat: the space view opens one", found.said())

    def test_no_space_and_chat_off_ask_for_nothing(self) -> None:
        off = View(space="blog", tab="manager", thread="blog", chat=False)
        found = chats.plan([], {}, [SHOP, off], {})
        self.assertEqual([f.view.space for f in found], ["shop"])
        self.assertEqual(found[0].actions(), [])
        self.assertEqual(found[0].said(), "shop: no such space in the window")


class Repair(unittest.TestCase):
    def test_a_dry_run_does_nothing_and_fix_says_each_command(self) -> None:
        blocks = {"tb-a": [pane("pa", **CHAT)], "tb-b": [pane("pb", **CHAT)]}
        found = chats.plan([space("manager", "a", "b")], blocks, [SHOP], {})
        done: list[tuple[str, dict]] = []
        self.assertEqual(len(chats.repair(found, None)), 1)
        said = chats.repair(found, lambda c, a: done.append((c, a)) or "")
        self.assertEqual(done, [("tab.close", {"id": "tb-b", "confirmed": True})])
        self.assertEqual(said[1], '  tab.close {"id": "tb-b", "confirmed": true}: done')
        said = chats.repair(found, lambda c, a: "no window")
        self.assertEqual(said[1], '  tab.close {"id": "tb-b", "confirmed": true}: no window')

    def test_pairs_come_from_shared_json(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(chats.pairs(Path(tmp)), {})
            (Path(tmp) / "shared.json").write_text('{"space-view.pair.tb": {"pane": "p"}}', encoding="utf-8")
            self.assertEqual(chats.pairs(Path(tmp)), {"space-view.pair.tb": {"pane": "p"}})


if __name__ == "__main__":
    unittest.main()
