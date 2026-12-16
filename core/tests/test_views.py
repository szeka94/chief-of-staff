"""One view per agent space (core/lib/views/): `[view]` read and checked, the layout's header and stack
built from every space's view, an initiative's own mod linked, and a file put on top and taken away."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import flat_toml
import hub
import views

MAIN = {
    "id": "root",
    "type": "row",
    "children": [
        {"id": "sidebar", "type": "column", "size": {"px": 268}, "children": []},
        {
            "id": "sheet",
            "type": "row",
            "children": [
                {
                    "id": "main",
                    "type": "block",
                    "size": {"weight": 3},
                    "content": {"tab": "active", "pane": {"header": {"content": {"mod": "chat-pane-header"}}}},
                },
                {"id": "panel", "type": "column", "size": {"px": 368}, "children": []},
            ],
        },
    ],
}


def read(table: dict, chat: bool = True, notes: Path = Path("/notes"), mods: Path | None = None):
    return views.read(table, views.Owner("shop", notes, "shop", "im", "shop"), chat=chat, mods=mods)


class Read(unittest.TestCase):
    def test_no_view_is_the_chat_alone_when_chat_is_on_else_nothing(self) -> None:
        view, problems = read({})
        self.assertEqual(problems, [])
        self.assertEqual(
            [(p.name, p.mod, p.props) for p in view.panes], [("chat", "chat", {"thread": "shop", "face": True})]
        )
        self.assertEqual((view.front, view.arrange, view.tab), ("chat", "row", "im"))
        self.assertEqual(read({}, chat=False), (None, []))

    def test_panes_in_order_with_their_sizes_and_props(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            board = Path(tmp) / "herdr" / "board"
            board.mkdir(parents=True)
            (board / "main.js").write_text("", encoding="utf-8")
            (board / "mod.json").write_text("{}", encoding="utf-8")
            view, problems = read(
                {
                    "view": {"front": "terminal", "panes": ["chat", "board", "attention"]},
                    "view.board": {"mod": "herdr/board", "width": 360, "column": "doing"},
                },
                notes=Path(tmp),
            )
        self.assertEqual(problems, [])
        self.assertEqual(view.front, "terminal")
        board_pane = view.panes[1]
        self.assertEqual(
            (board_pane.mod, board_pane.px, board_pane.props, board_pane.folder),
            ("shop-board", 360, {"column": "doing"}, board),
        )
        self.assertEqual((view.panes[2].mod, view.panes[2].props), ("attention", {"part": "pane"}))

    def test_the_same_shape_reads_from_manager_tomls_flat_file(self) -> None:
        table = flat_toml.loads('[view]\npanes = ["chat", "board"]\n\n[view.board]\nmod = "board"\nwidth = 300\n')
        view, problems = read(table)
        self.assertEqual(problems, [])
        self.assertEqual([(p.name, p.mod, p.px) for p in view.panes], [("chat", "chat", None), ("board", "board", 300)])

    def test_mistakes_are_said_and_the_rest_still_shows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            view, problems = read(
                {
                    "view": {"front": "web", "panes": ["chat", "board", "chat", "x y"], "zoom": 1},
                    "view.board": {"mod": "herdr/none", "height": 20},
                    "view.extra": {"mod": "m"},
                },
                mods=Path(tmp),
            )
        self.assertEqual([p.name for p in view.panes], ["chat"])
        for said in (
            "view.zoom: unknown key",
            "view.front must be one of chat, terminal",
            "'chat' is named twice",
            "'x y' is not a pane name",
            "board].height: the panes sit in a row",
            "is not a mod folder",
            "[view.extra]: 'extra' is not in view.panes",
        ):
            self.assertTrue(any(said in p for p in problems), (said, problems))
        _, problems = read({"view.board": {"mod": "gone"}, "view": {"panes": ["board"]}}, mods=Path("/nowhere"))
        self.assertIn("no mod 'gone'", problems[0])

    def test_the_chat_pane_is_left_out_while_chat_is_off(self) -> None:
        view, _ = read({"view": {"panes": ["chat", "attention"]}}, chat=False)
        self.assertEqual([p.name for p in view.panes], ["attention"])


class Layout(unittest.TestCase):
    def views(self) -> list[views.View]:
        owner = views.Owner("manager", Path("/h"), hub.MANAGER_SPACE, hub.MANAGER_TAB, "manager")
        manager, _ = views.read({}, owner, chat=True)
        shop, _ = read({"view": {"panes": ["chat", "attention"]}, "view.attention": {"width": 320}})
        return [manager, shop]

    def test_the_tab_block_goes_under_a_header_in_a_stack_with_the_overlay_and_each_view(self) -> None:
        tree = json.loads(json.dumps(MAIN))
        self.assertTrue(views.apply(tree, self.views(), "/herdr/cos-overlays.json"))
        area, parent = views.find(tree, views.AREA)
        self.assertEqual((parent["id"], area["size"]), ("sheet", {"weight": 3}))
        header, stack = area["children"]
        self.assertEqual(
            (header["id"], header["size"], header["content"]["mod"]), (views.HEADER, {"px": 36}, "space-view")
        )
        props = header["content"]["props"]
        self.assertEqual([v["space"] for v in props["views"]], [hub.MANAGER_SPACE, "shop"])
        self.assertEqual(props["overlays"], "/herdr/cos-overlays.json")
        self.assertEqual((stack["type"], stack["active"]), ("stack", "main"))
        ids = [c["id"] for c in stack["children"]]
        self.assertEqual(ids[:2], ["main", views.OVERLAY])
        self.assertNotIn("size", stack["children"][0])
        self.assertEqual(stack["children"][0]["content"]["pane"]["header"]["content"]["mod"], "sheet-pane")
        shop = stack["children"][3]
        self.assertEqual(
            [(b["content"]["mod"], b["size"]) for b in shop["children"]],
            [("chat", {"weight": 1}), ("attention", {"px": 320})],
        )
        self.assertEqual(stack["children"][1]["content"], {"mod": "doc", "props": {"follow": "space-view"}})

    def test_again_it_changes_nothing_and_a_new_view_only_the_stack(self) -> None:
        tree = json.loads(json.dumps(MAIN))
        views.apply(tree, self.views(), "/o")
        self.assertFalse(views.apply(tree, self.views(), "/o"))
        self.assertTrue(views.apply(tree, self.views()[:1], "/o"))
        stack, _ = views.find(tree, views.STACK)
        self.assertEqual(len(stack["children"]), 3)
        self.assertEqual(json.dumps(tree).count('"id": "space-view-area"'), 1)  # still one area

    def test_a_layout_without_the_tab_block_is_refused_unchanged(self) -> None:
        tree = {"id": "root", "type": "row", "children": []}
        with self.assertRaisesRegex(ValueError, "no tab block"):
            views.apply(tree, self.views(), "/o")
        self.assertEqual(tree, {"id": "root", "type": "row", "children": []})

    def test_the_spaces_shown_with_a_view_are_read_from_the_layout_on_screen(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            herdr = Path(tmp)
            (herdr / "layouts").mkdir()
            tree = json.loads(json.dumps(MAIN))
            views.apply(tree, self.views(), "/o")
            (herdr / "layouts" / "attention.json").write_text(json.dumps(tree), encoding="utf-8")
            self.assertEqual(views.shown_spaces(herdr), [])  # main is shown
            (herdr / "shared.json").write_text('{"layout": "attention"}', encoding="utf-8")
            self.assertEqual(views.shown_spaces(herdr), [hub.MANAGER_SPACE, "shop"])


class Build(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home, self.herdr = Path(tmp.name) / "home", Path(tmp.name) / "herdr"
        notes = self.home / "initiatives" / "shop"
        (notes / "herdr" / "board").mkdir(parents=True)
        for name in ("main.js", "mod.json"):
            (notes / "herdr" / "board" / name).write_text("{}", encoding="utf-8")
        (notes / "initiative.toml").write_text(
            'launcher = "sh -l"\n[parts]\nmanager = { tab = "im" }\n[view]\npanes = ["chat", "board"]\n'
            '[view.board]\nmod = "herdr/board"\n',
            encoding="utf-8",
        )
        (self.home / "manager.toml").write_text("[chat]\nenabled = true\n", encoding="utf-8")
        (self.herdr / "layouts").mkdir(parents=True)
        self.layout = self.herdr / "layouts" / "attention.json"

    def test_every_space_gets_its_view_and_an_initiatives_own_mod_is_linked(self) -> None:
        self.layout.write_text(json.dumps(MAIN), encoding="utf-8")
        said = views.build(self.home, self.herdr)
        link = self.herdr / "mods" / "shop-board"
        self.assertEqual(link.readlink(), self.home / "initiatives" / "shop" / "herdr" / "board")
        self.assertTrue(any("are in" in s for s in said), said)
        header, _ = views.find(json.loads(self.layout.read_text(encoding="utf-8")), views.HEADER)
        listed = [(v["space"], v["tab"]) for v in header["content"]["props"]["views"]]
        self.assertEqual(listed, [(hub.MANAGER_SPACE, hub.MANAGER_TAB), ("shop", "im")])
        before = self.layout.stat().st_mtime_ns
        self.assertEqual(views.build(self.home, self.herdr), [])  # again: nothing written
        self.assertEqual(self.layout.stat().st_mtime_ns, before)

    def test_without_the_layout_it_says_how_to_make_it(self) -> None:
        self.assertIn("attention.py install-layout", views.build(self.home, self.herdr)[-1])

    def test_a_view_problem_is_said_and_the_rest_is_built(self) -> None:
        self.layout.write_text(json.dumps(MAIN), encoding="utf-8")
        (self.home / "manager.toml").write_text('[chat]\nenabled = true\n[view]\nfront = "web"\n', encoding="utf-8")
        said = views.build(self.home, self.herdr)
        self.assertTrue(any("view.front must be one of" in s for s in said), said)


class OnTop(unittest.TestCase):
    def test_a_file_goes_on_top_of_one_space_and_is_taken_away(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            herdr = Path(tmp)
            views.show(herdr, "shop", "/srv/plan.md", 5.0)
            views.show(herdr, "blog", "/srv/b.pdf", 6.0)
            self.assertEqual(views.overlays(herdr)["shop"], {"path": "/srv/plan.md", "title": "plan.md", "at": 5.0})
            self.assertTrue(views.close(herdr, "shop"))
            self.assertFalse(views.close(herdr, "shop"))
            self.assertEqual(list(views.overlays(herdr)), ["blog"])


if __name__ == "__main__":
    unittest.main()
