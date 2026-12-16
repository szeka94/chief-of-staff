"""The managers' own-space Herdr tools (core/lib/hubtools/space_tools.py): every id is looked up in
the caller's own space, nothing makes a space, a terminal is never closed, and nothing takes the
screen while another space is shown."""

from __future__ import annotations

import json
import os
from pathlib import Path
from unittest import mock

from test_cos_mcp import Base, cos_mcp

TOOLS = ["herdr_space", "herdr_open", "herdr_arrange", "herdr_close", "herdr_shot"]


class PaneHerdr:
    """Adds panes, the shown space and tab, splits and closes to the test hub's stand-in."""

    def __init__(self, herdr) -> None:
        self.herdr = herdr
        self.mods: dict[str, list[dict]] = {}  # tab id → its mod panes
        self.n = 0
        self.shots: list[str] = []
        self.zoom: dict[str, str] = {}  # tab id → the pane zoomed over it
        herdr.panes = self.panes
        herdr.shot = self.shot
        herdr.zoomed = lambda tab: self.zoom.get(tab, "")
        self.plain = herdr.do
        herdr.do = self.do

    def do(self, command, args):
        handler = {
            "pane.split": self.split,
            "pane.close": self.close,
            "pane.zoom": self.zoom_pane,
            "tab.select": self.select,
        }.get(command)
        if handler is not None:
            self.herdr.calls.append((command, args))
            return handler(args)
        if command == "tab.new" and args.get("mod"):
            return self.new_tab(command, args)
        return self.plain(command, args)

    def split(self, args):
        self.n += 1
        pane = {"pane": f"pm{self.n}", "terminal": None, "mod": args["mod"], "props": args["props"]}
        self.mods.setdefault(self.tab_of(args["pane"]), []).append(pane)
        return {"pane": pane["pane"]}

    def close(self, args):
        for panes in self.mods.values():
            panes[:] = [p for p in panes if p["pane"] != args["pane"]]
        self.zoom = {t: z for t, z in self.zoom.items() if z != args["pane"]}
        return {"ok": True}

    def zoom_pane(self, args):
        tab = self.tab_of(args["pane"])
        self.zoom[tab] = "" if self.zoom.get(tab) == args["pane"] else args["pane"]
        return {"ok": True}

    def select(self, args):
        for space in self.herdr.spaces:
            if any(t["id"] == args["id"] for t in space["tabs"]):
                for t in space["tabs"]:
                    t["active"] = t["id"] == args["id"]
        return {"ok": True}

    def new_tab(self, command, args):
        out = self.plain(command, args)
        tab = next(s for s in self.herdr.spaces if s["id"] == args["space"])["tabs"][-1]
        tab["terminals"] = []
        self.n += 1
        self.mods[tab["id"]] = [{"pane": f"pm{self.n}", "terminal": None, "mod": args["mod"], "props": args["props"]}]
        return out

    def tab_of(self, pane: str) -> str:
        for space in self.herdr.spaces:
            for tab in space["tabs"]:
                if any(p["pane"] == pane for p in self.panes(tab["id"])):
                    return tab["id"]
        raise AssertionError(f"no pane {pane}")

    def panes(self, tab_id: str) -> list[dict]:
        tab = next((t for s in self.herdr.spaces for t in s["tabs"] if t["id"] == tab_id), None)
        if tab is None:
            return []
        terms = [
            {"pane": f"p-{t['terminal']}", "terminal": t["terminal"], "mod": None, "props": {}}
            for t in tab["terminals"]
        ]
        return terms + self.mods.get(tab_id, [])

    def shot(self, path: str) -> str:
        Path(path).write_bytes(b"png")
        self.shots.append(path)
        return path

    def show(self, space: str) -> None:
        for s in self.herdr.spaces:
            s["active"] = s["name"] == space
            for i, t in enumerate(s["tabs"]):
                t["active"] = i == 0


class Window(Base):
    def setUp(self) -> None:
        super().setUp()
        self.window = PaneHerdr(self.herdr)
        self.window.show("shop")
        self.herdr_home = Path(self.tmp.name) / "herdr-app"  # no space has a view until a test gives one
        (self.herdr_home / "layouts").mkdir(parents=True)
        patched = mock.patch.dict(os.environ, {"HERDR_APP_HOME": str(self.herdr_home)})
        patched.start()
        self.addCleanup(patched.stop)
        self.im = self.hub(self.shop, "t2")
        self.manager = self.hub(self.home, "t1")
        self.file = Path(self.tmp.name) / "plan.md"
        self.file.write_text("# plan\n", encoding="utf-8")

    def commands(self) -> list[str]:
        return [c for c, _ in self.herdr.calls]


class SpaceTools(Window):
    def test_only_the_managers_have_them(self) -> None:
        for session in (self.im, self.manager):
            names = [t["name"] for t in session.tools()]
            self.assertEqual([n for n in names if n.startswith("herdr_")], TOOLS)
            for tool in session.tools():
                if tool["name"] in TOOLS:
                    self.assertIn("own space", tool["description"])
                    self.assertNotIn("space", tool["inputSchema"]["properties"])
                    self.assertFalse(tool["inputSchema"]["additionalProperties"])
        worker = self.hub(self.shop, "t3", agent=True, opened_by="t2")
        self.assertFalse([t for t in worker.tools() if t["name"] in TOOLS])

    def test_the_read_shows_only_its_own_space(self) -> None:
        seen = json.loads(self.im.call("herdr_space", {}))
        self.assertEqual(seen["space"], "shop")
        self.assertTrue(seen["on_screen"])
        self.assertEqual([t["name"] for t in seen["tabs"]], ["im", "review", "web"])
        self.assertTrue(seen["tabs"][0]["yours"])
        self.assertEqual(seen["tabs"][0]["panes"][0]["terminal"], "t2")
        self.assertTrue(seen["tabs"][0]["panes"][0]["you"])
        self.assertNotIn("t1", json.dumps(seen))
        self.assertFalse(json.loads(self.manager.call("herdr_space", {}))["on_screen"])

    def test_another_spaces_tab_or_pane_is_refused(self) -> None:
        manager_tab = self.tab_id("manager")
        for name, args in (
            ("herdr_close", {"tab": manager_tab}),
            ("herdr_close", {"pane": "p-t1"}),
            ("herdr_arrange", {"action": "select", "tab": manager_tab}),
            ("herdr_arrange", {"action": "zoom", "pane": "p-t5"}),
            ("herdr_arrange", {"action": "rename", "tab": manager_tab, "name": "x"}),
        ):
            with self.assertRaisesRegex(cos_mcp.Refused, "in your space \\(shop\\)"):
                self.im.call(name, args)
        self.assertEqual(self.herdr.calls, [])

    def test_a_space_argument_is_not_taken_and_no_space_is_made(self) -> None:
        with self.assertRaisesRegex(TypeError, "space"):  # the server answers "bad arguments"
            self.im.call("herdr_open", {"path": str(self.file), "where": "new_tab", "space": "sp-blog"})
        self.im.call("herdr_open", {"path": str(self.file), "where": "new_tab"})
        self.assertNotIn("space.new", self.commands())
        command, args = self.herdr.calls[-1]
        self.assertEqual((command, args["space"], args["name"], args["mod"]), ("tab.new", "sp-shop", "plan.md", "doc"))
        self.assertEqual(args["props"], {"path": str(self.file.resolve()), "cos_back": {"tab": self.tab_id("im")}})
        self.assertTrue(args["focus"])

    def test_a_new_tab_off_screen_does_not_take_the_screen(self) -> None:
        said = self.manager.call("herdr_open", {"path": str(self.file), "where": "new_tab"})
        self.assertFalse(self.herdr.calls[-1][1]["focus"])
        self.assertIn("isn't on screen", said)
        self.assertEqual(self.herdr.calls[-1][1]["space"], f"sp-{cos_mcp.hub.MANAGER_SPACE}")

    def test_here_splits_beside_its_own_terminal_and_replace_swaps_the_viewer(self) -> None:
        self.im.call("herdr_open", {"path": str(self.file), "where": "here"})
        self.assertEqual(
            self.herdr.calls[-1],
            (
                "pane.split",
                {"direction": "right", "pane": "p-t2", "mod": "doc", "props": {"path": str(self.file.resolve())}},
            ),
        )
        other = Path(self.tmp.name) / "b.pdf"
        other.write_bytes(b"%PDF")
        self.im.call("herdr_open", {"path": str(other), "where": "replace"})
        self.assertEqual(self.commands()[-2:], ["pane.close", "pane.split"])
        viewers = [p for p in self.window.panes(self.tab_id("im")) if p["mod"] == "doc"]
        self.assertEqual([p["props"]["path"] for p in viewers], [str(other.resolve())])

    def test_beside_the_chat_when_the_tab_has_one(self) -> None:
        self.window.mods[self.tab_id("im")] = [
            {"pane": "pc", "terminal": None, "mod": "chat", "props": {"thread": "shop"}}
        ]
        self.im.call("herdr_open", {"path": str(self.file), "where": "here"})
        self.assertEqual(self.herdr.calls[-1][1]["pane"], "pc")

    def test_bad_files_and_mods_are_refused(self) -> None:
        for args, why in (
            ({"path": str(Path(self.tmp.name) / "gone.md")}, "no file"),
            ({"mod": "files"}, "no mod"),
            ({"mod": "doc"}, "needs a path"),
            ({"mod": "attention", "where": "new_tab"}, "never a tab"),
            ({"mod": "chat"}, "chat is off"),
        ):
            with self.assertRaisesRegex(cos_mcp.Refused, why):
                self.im.call("herdr_open", args)
        secret = Path(self.tmp.name) / "cos-panel-token"
        secret.write_text("x", encoding="utf-8")
        with self.assertRaisesRegex(cos_mcp.Refused, "secret"):
            self.im.call("herdr_open", {"path": str(secret)})
        self.assertEqual(self.herdr.calls, [])

    def test_its_own_chat_only(self) -> None:
        with (self.home / "manager.toml").open("a", encoding="utf-8") as config:
            config.write("[chat]\nenabled = true\n")
        self.im.call("herdr_open", {"mod": "chat", "where": "here"})
        self.assertEqual(self.herdr.calls[-1][1]["props"], {"thread": "shop"})
        with self.assertRaisesRegex(cos_mcp.Refused, "open in your tab already"):
            self.im.call("herdr_open", {"mod": "chat", "where": "here"})

    def test_a_terminal_is_never_closed(self) -> None:
        for args in ({"tab": self.tab_id("review")}, {"tab": self.tab_id("im")}, {"pane": "p-t2"}, {"pane": "p-t3"}):
            with self.assertRaisesRegex(cos_mcp.Refused, "terminal"):
                self.im.call("herdr_close", args)
        self.assertEqual(self.herdr.calls, [])

    def test_what_it_opened_closes(self) -> None:
        self.im.call("herdr_open", {"path": str(self.file), "where": "new_tab", "name": "plan"})
        tab = next(t["id"] for s in self.herdr.spaces for t in s["tabs"] if t["name"] == "plan")
        self.assertIn("closed", self.im.call("herdr_close", {"tab": tab}))
        self.assertEqual(self.herdr.calls[-1], ("tab.close", {"id": tab, "confirmed": True}))
        said = self.im.call("herdr_open", {"path": str(self.file), "where": "here"})
        pane = said.split("(pane ")[1].rstrip(")")
        self.im.call("herdr_close", {"pane": pane})
        self.assertEqual(self.herdr.calls[-1], ("pane.close", {"pane": pane}))

    def test_the_chat_is_the_owners_to_close(self) -> None:
        self.window.mods[self.tab_id("im")] = [{"pane": "pc", "terminal": None, "mod": "chat", "props": {}}]
        with self.assertRaisesRegex(cos_mcp.Refused, "owner's chat"):
            self.im.call("herdr_close", {"pane": "pc"})

    def test_select_only_while_its_space_is_on_screen(self) -> None:
        self.im.call("herdr_arrange", {"action": "select", "tab": self.tab_id("review")})
        self.assertEqual(self.herdr.calls[-1], ("tab.select", {"id": self.tab_id("review")}))
        with self.assertRaisesRegex(cos_mcp.Refused, "isn't on screen"):
            self.manager.call("herdr_arrange", {"action": "select", "tab": self.tab_id("manager")})

    def test_rename_only_a_tab_without_a_terminal_and_never_to_a_taken_name(self) -> None:
        with self.assertRaisesRegex(cos_mcp.Refused, "terminal"):
            self.im.call("herdr_arrange", {"action": "rename", "tab": self.tab_id("review"), "name": "x"})
        self.im.call("herdr_open", {"path": str(self.file), "where": "new_tab", "name": "plan"})
        tab = next(t["id"] for s in self.herdr.spaces for t in s["tabs"] if t["name"] == "plan")
        for name, why in (("im", "already has a tab"), ("chat", "docked chat")):
            with self.assertRaisesRegex(cos_mcp.Refused, why):
                self.im.call("herdr_arrange", {"action": "rename", "tab": tab, "name": name})
        self.im.call("herdr_arrange", {"action": "rename", "tab": tab, "name": "the plan"})
        self.assertEqual(self.herdr.calls[-1], ("tab.rename", {"id": tab, "name": "the plan"}))

    def test_zoom_any_pane_of_its_own(self) -> None:
        self.im.call("herdr_arrange", {"action": "zoom", "pane": "p-t3"})
        self.assertEqual(self.herdr.calls[-1], ("pane.zoom", {"pane": "p-t3"}))

    def test_a_screenshot_only_while_on_screen(self) -> None:
        said = self.im.call("herdr_shot", {})
        self.assertEqual(len(self.window.shots), 1)
        self.assertIn(self.window.shots[0], said)
        with self.assertRaisesRegex(cos_mcp.Refused, "isn't on screen"):
            self.manager.call("herdr_shot", {})
        self.assertEqual(len(self.window.shots), 1)

    def test_a_session_outside_herdr_is_refused(self) -> None:
        lost = self.hub(self.shop, "t99")
        with self.assertRaisesRegex(cos_mcp.Refused, "isn't in any space"):
            lost.call("herdr_space", {})
        nobody = self.hub(self.shop, "")
        with self.assertRaisesRegex(cos_mcp.Refused, "HC_TERMINAL_ID"):
            nobody.call("herdr_space", {})

    def test_a_split_is_refused_while_its_space_is_off_screen(self) -> None:
        for where in ("here", "overlay", "replace"):
            with self.assertRaisesRegex(cos_mcp.Refused, "use where new_tab"):
                self.manager.call("herdr_open", {"path": str(self.file), "where": where})
        self.assertEqual(self.herdr.calls, [])

    def test_an_overlay_covers_the_tab_and_its_close_brings_back_what_it_covered(self) -> None:
        im = self.tab_id("im")
        self.window.mods[im] = [{"pane": "pc", "terminal": None, "mod": "chat", "props": {"thread": "shop"}}]
        self.window.zoom[im] = "pc"  # the chat docked over the terminal
        said = self.im.call("herdr_open", {"path": str(self.file), "where": "overlay"})
        pane = said.split("(pane ")[1].split(")")[0]
        self.assertEqual(self.herdr.calls[-2][1]["props"]["cos_back"], {"zoom": "pc"})
        self.assertEqual(self.herdr.calls[-1], ("pane.zoom", {"pane": pane}))
        self.assertEqual(self.window.zoom[im], pane)
        self.assertIn("shown again", self.im.call("herdr_close", {"pane": pane}))
        self.assertEqual(self.window.zoom[im], "pc")

    def test_an_overlay_over_an_unzoomed_tab_leaves_it_unzoomed(self) -> None:
        said = self.im.call("herdr_open", {"path": str(self.file), "where": "overlay"})
        pane = said.split("(pane ")[1].split(")")[0]
        self.im.call("herdr_close", {"pane": pane})
        self.assertEqual(self.commands()[-1], "pane.close")
        self.assertEqual(self.window.zoom.get(self.tab_id("im"), ""), "")

    def test_replacing_an_overlay_keeps_what_it_covered(self) -> None:
        im = self.tab_id("im")
        self.window.zoom[im] = "p-t2"
        self.im.call("herdr_open", {"path": str(self.file), "where": "overlay"})
        other = Path(self.tmp.name) / "c.md"
        other.write_text("c", encoding="utf-8")
        self.im.call("herdr_open", {"path": str(other), "where": "replace"})
        self.assertEqual(self.herdr.calls[-1][1]["props"]["cos_back"], {"zoom": "p-t2"})

    def test_closing_a_shown_new_tab_shows_the_tab_it_covered(self) -> None:
        self.im.call("herdr_arrange", {"action": "select", "tab": self.tab_id("review")})
        self.im.call("herdr_open", {"path": str(self.file), "where": "new_tab", "name": "plan"})
        plan = self.tab_id("plan")
        self.window.herdr.do("tab.select", {"id": plan})  # Herdr shows a new tab made with focus
        self.assertIn("shown again", self.im.call("herdr_close", {"tab": plan}))
        self.assertEqual(self.herdr.calls[-1], ("tab.select", {"id": self.tab_id("review")}))


class OnTopOfTheView(Window):
    """A space with its own view (core/lib/views/) gets a file on top of it: no split, off screen too."""

    def setUp(self) -> None:
        super().setUp()
        layout = {
            "id": "root",
            "type": "row",
            "children": [
                {
                    "id": "space-view-header",
                    "type": "block",
                    "content": {"mod": "space-view", "props": {"views": [{"space": "shop"}]}},
                }
            ],
        }
        (self.herdr_home / "layouts" / "attention.json").write_text(json.dumps(layout), encoding="utf-8")
        (self.herdr_home / "shared.json").write_text('{"layout": "attention"}', encoding="utf-8")

    def on_top(self) -> dict:
        path = self.herdr_home / "cos-overlays.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}

    def test_the_default_puts_it_on_top_and_tells_the_header(self) -> None:
        said = self.im.call("herdr_open", {"path": str(self.file)})
        self.assertIn("on top of your space's view (on screen now)", said)
        self.assertEqual(self.on_top()["shop"]["path"], str(self.file.resolve()))
        self.assertEqual(self.herdr.calls, [("space-view.sync", {})])
        self.assertEqual(json.loads(self.im.call("herdr_space", {}))["view"], {"on_top": str(self.file.resolve())})

    def test_off_screen_it_waits_for_the_owner_and_takes_nothing(self) -> None:
        self.window.show("blog")
        said = self.im.call("herdr_open", {"path": str(self.file)})
        self.assertIn("comes up when the owner opens your space", said)
        self.assertNotIn("pane.split", self.commands())
        self.assertNotIn("tab.select", self.commands())

    def test_close_with_nothing_named_takes_it_away(self) -> None:
        self.im.call("herdr_open", {"path": str(self.file)})
        self.assertIn("shows its view again", self.im.call("herdr_close", {}))
        self.assertEqual(self.on_top(), {})
        self.assertIn("nothing was on top", self.im.call("herdr_close", {}))

    def test_another_space_without_a_view_keeps_the_split(self) -> None:
        with self.assertRaisesRegex(cos_mcp.Refused, "use where new_tab"):
            self.manager.call("herdr_open", {"path": str(self.file)})
        self.assertEqual(self.on_top(), {})
