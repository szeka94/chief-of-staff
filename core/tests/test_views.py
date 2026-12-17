"""One view per agent space (core/lib/views/): `[view]` read and checked, the layout's slot, side panes
and viewer built from every space's view, an initiative's own mod linked, and a file shown in a
space's viewer and taken away."""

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
        self.assertEqual((view.front, view.chat, view.side, view.tab, view.thread), ("chat", True, [], "im", "shop"))
        self.assertEqual(read({}, chat=False), (None, []))

    def test_side_panes_in_order_with_their_widths_and_props(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            board = Path(tmp) / "herdr" / "board"
            board.mkdir(parents=True)
            (board / "main.js").write_text("", encoding="utf-8")
            (board / "mod.json").write_text("{}", encoding="utf-8")
            view, problems = read(
                {
                    "view": {"front": "terminal", "side": ["board", "attention"]},
                    "view.board": {"mod": "herdr/board", "width": 300, "column": "doing"},
                },
                notes=Path(tmp),
            )
        self.assertEqual(problems, [])
        self.assertEqual(view.front, "terminal")
        board_pane, attention = view.side
        self.assertEqual(
            (board_pane.mod, board_pane.px, board_pane.props, board_pane.folder),
            ("shop-board", 300, {"column": "doing"}, board),
        )
        self.assertEqual((attention.mod, attention.px, attention.props), ("attention", 360, {"part": "pane"}))

    def test_the_same_shape_reads_from_manager_tomls_flat_file(self) -> None:
        table = flat_toml.loads('[view]\nside = ["board"]\n\n[view.board]\nmod = "board"\nwidth = 300\n')
        view, problems = read(table)
        self.assertEqual(problems, [])
        self.assertEqual([(p.name, p.mod, p.px) for p in view.side], [("board", "board", 300)])

    def test_mistakes_are_said_and_the_rest_still_shows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            view, problems = read(
                {
                    "view": {"front": "web", "side": ["chat", "board", "attention", "attention", "x y"], "zoom": 1},
                    "view.board": {"mod": "herdr/none", "width": -2},
                    "view.extra": {"mod": "m"},
                },
                mods=Path(tmp),
            )
        self.assertEqual([p.name for p in view.side], ["attention"])
        for said in (
            "view.zoom: unknown key",
            "view.front must be one of chat, terminal",
            "the chat is the slot itself, not a side pane",
            "'attention' is named twice",
            "'x y' is not a pane name",
            "[view.board].width must be a whole number",
            "is not a mod folder",
            "[view.extra]: 'extra' is not in view.side",
        ):
            self.assertTrue(any(said in p for p in problems), (said, problems))
        _, problems = read({"view.board": {"mod": "gone"}, "view": {"side": ["board"]}}, mods=Path("/nowhere"))
        self.assertIn("no mod 'gone'", problems[0])

    def test_with_chat_off_the_slot_is_claude_code_and_a_view_needs_a_side_pane(self) -> None:
        view, _ = read({"view": {"side": ["attention"]}}, chat=False)
        self.assertEqual((view.chat, view.front, [p.name for p in view.side]), (False, "terminal", ["attention"]))
        self.assertEqual(read({"view": {"front": "chat"}}, chat=False), (None, []))


class Layout(unittest.TestCase):
    def views(self) -> list[views.View]:
        owner = views.Owner("manager", Path("/h"), hub.MANAGER_SPACE, hub.MANAGER_TAB, "manager")
        manager, _ = views.read({}, owner, chat=True)
        shop, _ = read({"view": {"side": ["attention"]}, "view.attention": {"width": 320}})
        return [manager, shop]

    def test_the_tab_block_becomes_one_slot_with_the_chats_and_the_side_panes_and_viewer_beside_it(self) -> None:
        tree = json.loads(json.dumps(MAIN))
        manager, shop = self.views()
        self.assertTrue(views.apply(tree, [manager, shop]))
        area, parent = views.find(tree, views.AREA)
        self.assertEqual((parent["id"], area["type"], area["size"]), ("sheet", "row", {"weight": 3}))
        slot, side, viewer = area["children"]
        self.assertEqual((slot["id"], slot["type"], slot["active"]), (views.STACK, "stack", "main"))
        self.assertEqual([c["id"] for c in slot["children"]], ["main", manager.child, shop.child])
        main = slot["children"][0]
        self.assertNotIn("size", main)
        header = main["content"]["pane"]["header"]
        self.assertEqual((header["content"], header["height"]), ({"mod": "space-view"}, 32))
        (body,) = slot["children"][2]["children"]
        self.assertEqual((body["id"], body["type"]), (f"{shop.child}-body", "row"))  # where split panes go
        (column,) = body["children"]
        self.assertEqual(column["id"], f"{shop.child}-main")
        head, chat = column["children"]  # the switch is on the chat's own header, over the chat only
        self.assertEqual((head["size"], head["content"]["props"]), ({"px": 32}, {"role": "chat", "space": "shop"}))
        self.assertEqual(chat["content"], {"mod": "chat", "props": {"thread": "shop", "face": True}})
        self.assertEqual((side["hidden"], side["size"]), (True, {"px": 320}))
        self.assertEqual([b["content"]["mod"] for b in side["children"]], ["attention"])
        self.assertEqual((viewer["id"], viewer["hidden"]), (views.VIEWER, True))
        self.assertEqual(viewer["children"][0]["content"]["props"], {"role": "viewer"})
        self.assertEqual(viewer["children"][1]["content"], {"mod": "doc", "props": {"follow": "space-view"}})

    def test_again_it_changes_nothing_and_a_new_view_only_the_area(self) -> None:
        tree = json.loads(json.dumps(MAIN))
        views.apply(tree, self.views())
        self.assertFalse(views.apply(tree, self.views()))
        self.assertTrue(views.apply(tree, self.views()[:1]))
        area, _ = views.find(tree, views.AREA)
        self.assertEqual([c["id"] for c in area["children"]], [views.STACK, views.VIEWER])
        self.assertEqual(json.dumps(tree).count('"id": "space-view-area"'), 1)  # still one area

    def test_a_build_keeps_the_panes_put_beside_a_chat(self) -> None:
        tree = json.loads(json.dumps(MAIN))
        manager, shop = self.views()
        views.apply(tree, [manager, shop])
        body, _ = views.find(tree, f"{shop.child}-body")
        pane = {"id": f"{shop.child}-pane-t7", "type": "column", "children": []}
        body["children"].append(pane)
        body["children"].append({"id": "someone-else", "type": "block"})
        self.assertTrue(views.apply(tree, [manager, shop]))  # the stray block goes, the pane stays
        body, _ = views.find(tree, f"{shop.child}-body")
        self.assertEqual([c["id"] for c in body["children"]], [f"{shop.child}-main", pane["id"]])
        self.assertFalse(views.apply(tree, [manager, shop]))

    def test_the_chat_face_frames_its_panes_as_herdr_frames_the_tabs(self) -> None:
        tree = json.loads(json.dumps(MAIN))
        main, _ = views.find(tree, "main")
        main["background"] = "border"
        main["content"]["pane"].update({"background": "background", "border": {"width": 1, "color": "background"},
                                        "focus": {"width": 1, "color": "accent"}, "gap": 1})
        corners = {"radii": [11, 11, 11, 11], "outside": "chrome"}
        pane8 = {"gap": 8, "border": {"width": 1, "color": "border"}, "corners": corners}
        eight = {"main": {"background": "chrome", "content": {"pane": pane8}}}
        tree["options"] = {"pane_gaps": {"kind": "choice", "default": "off", "set": {"8": eight}}}
        manager, shop = self.views()
        views.apply(tree, [manager, shop], {"pane_gaps": "8"})  # Settings > Look > Pane gaps: 8
        frame = {"background": "background", "border": {"width": 1, "color": "border"}, "radius": 11,
                 "focus": {"border": {"width": 1, "color": "accent"}}}
        body, _ = views.find(tree, f"{shop.child}-body")
        self.assertEqual((body["gap"], body["background"]), (8, "chrome"))
        column, _ = views.find(tree, f"{shop.child}-main")
        self.assertEqual({k: column[k] for k in views.PAINT}, frame)
        for framed in (views.VIEWER, f"{shop.child}-attention"):
            node, _ = views.find(tree, framed)
            self.assertEqual({k: node.get(k) for k in views.PAINT}, frame, framed)
        area, _ = views.find(tree, views.AREA)
        self.assertEqual((area["gap"], area["background"]), (8, "chrome"))
        pane = {"id": f"{shop.child}-pane-t7", "type": "column", "children": []}  # adopted before the change
        body["children"].append(pane)
        self.assertTrue(views.apply(tree, [manager, shop]))  # Pane gaps back to off: Herdr's 1 px line
        column, _ = views.find(tree, f"{shop.child}-main")
        kept, _ = views.find(tree, pane["id"])
        off = {"background": "background", "border": {"width": 1, "color": "background"}, "radius": None,
               "focus": {"border": {"width": 1, "color": "accent"}}}
        self.assertEqual([{k: n.get(k) for k in views.PAINT} for n in (column, kept)], [off, off])
        body, _ = views.find(tree, f"{shop.child}-body")
        self.assertEqual((body["gap"], body["background"]), (1, "border"))

    def test_someone_elses_pane_header_stays(self) -> None:
        tree = json.loads(json.dumps(MAIN))
        main, _ = views.find(tree, "main")
        main["content"]["pane"]["header"] = {"content": {"mod": "mine"}, "height": 40}
        views.apply(tree, self.views())
        self.assertEqual(main["content"]["pane"]["header"], {"content": {"mod": "mine"}, "height": 40})

    def test_a_layout_without_the_tab_block_is_refused_unchanged(self) -> None:
        tree = {"id": "root", "type": "row", "children": []}
        with self.assertRaisesRegex(ValueError, "no tab block"):
            views.apply(tree, self.views())
        self.assertEqual(tree, {"id": "root", "type": "row", "children": []})

    def test_the_spaces_shown_with_a_view_are_the_ones_the_window_is_told(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            herdr = Path(tmp)
            (herdr / "layouts").mkdir()
            tree = json.loads(json.dumps(MAIN))
            views.apply(tree, self.views())
            (herdr / "layouts" / "attention.json").write_text(json.dumps(tree), encoding="utf-8")
            told = {"views": [{"space": hub.MANAGER_SPACE}, {"space": "shop"}]}
            (herdr / views.CONFIG).write_text(json.dumps(told), encoding="utf-8")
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
            'launcher = "sh -l"\n[parts]\nmanager = { tab = "im" }\n[view]\nside = ["board"]\n'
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
        told = json.loads((self.herdr / views.CONFIG).read_text(encoding="utf-8"))
        listed = [(v["space"], v["tab"], v["side"] is not None) for v in told["views"]]
        self.assertEqual(listed, [(hub.MANAGER_SPACE, hub.MANAGER_TAB, False), ("shop", "im", True)])
        self.assertEqual(told["overlays"], str(self.herdr / views.OVERLAYS))
        kept = self.herdr / "layouts" / "attention.json.before-views"
        self.assertEqual(json.loads(kept.read_text(encoding="utf-8")), MAIN)  # the layout as it was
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

    def test_a_later_build_keeps_the_first_copy_of_the_layout(self) -> None:
        self.layout.write_text(json.dumps(MAIN), encoding="utf-8")
        views.build(self.home, self.herdr)
        (self.home / "manager.toml").write_text("[chat]\nenabled = false\n", encoding="utf-8")
        said = views.build(self.home, self.herdr)
        self.assertFalse(any("is kept in" in s for s in said), said)
        kept = self.herdr / "layouts" / "attention.json.before-views"
        self.assertEqual(json.loads(kept.read_text(encoding="utf-8")), MAIN)


class Viewer(unittest.TestCase):
    def test_a_file_goes_in_one_spaces_viewer_and_is_taken_away(self) -> None:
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
