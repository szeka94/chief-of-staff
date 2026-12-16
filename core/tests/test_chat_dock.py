"""`chat.py dock`: a thread's chat as a tab of its space, made once, right after the agent's tab; nothing
with chat off. `--undock` takes away a docked chat (its tab, a chat pane beside the agent's terminal),
never a terminal. Herdr is a stand-in that keeps the spaces' tabs (and, for undock, each tab's panes)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import hub
from chat import dock
from herdr import Snapshot


class Window:
    """Spaces and their tabs; tab.new adds last, tab.move and tab.select are recorded."""

    def __init__(self, spaces: dict[str, list[str]]) -> None:
        self.spaces = [
            {
                "id": f"s-{name}",
                "name": name,
                "tabs": [{"id": f"tab-{name}-{t}", "name": t, "terminals": []} for t in tabs],
            }
            for name, tabs in spaces.items()
        ]
        self.done: list[tuple[str, dict]] = []

    def snapshot(self) -> Snapshot:
        return Snapshot(self.spaces, {})

    def do(self, command: str, args: dict) -> dict:
        self.done.append((command, args))
        if command == "tab.new":
            space = next(s for s in self.spaces if s["id"] == args["space"])
            space["tabs"].append({"id": f"tab-new-{len(self.done)}", "name": args["name"], "terminals": []})
        if command == "tab.move":
            space = next(s for s in self.spaces if any(t["id"] == args["id"] for t in s["tabs"]))
            tab = next(t for t in space["tabs"] if t["id"] == args["id"])
            space["tabs"].remove(tab)
            space["tabs"].insert(args["index"] - 1, tab)
        return {}

    def names(self, space: str) -> list[str]:
        return [t["name"] for t in next(s for s in self.spaces if s["name"] == space)["tabs"]]


class Dock(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        (self.home / "initiatives" / "shop").mkdir(parents=True)
        (self.home / "initiatives" / "shop" / "initiative.toml").write_text(
            'launcher = "sh -l"\n[parts]\nmanager = { tab = "im" }\n', encoding="utf-8"
        )
        (self.home / "manager.toml").write_text("[chat]\nenabled = true\n", encoding="utf-8")
        self.window = Window({hub.MANAGER_SPACE: [hub.MANAGER_TAB], "shop": ["im", "review"]})

    def test_it_makes_the_chat_tab_right_after_the_agents_and_only_once(self) -> None:
        tab = dock.dock(self.home, self.window, "shop")
        self.assertEqual(self.window.names("shop"), ["im", "chat", "review"])
        new = [args for command, args in self.window.done if command == "tab.new"]
        self.assertEqual(
            new, [{"space": "s-shop", "name": "chat", "mod": "chat", "props": {"thread": "shop"}, "focus": False}]
        )
        self.assertEqual(dock.dock(self.home, self.window, "shop"), tab)
        self.assertEqual(self.window.names("shop"), ["im", "chat", "review"])
        self.assertNotIn("tab.select", [command for command, _ in self.window.done])

    def test_the_manager_shows_its_chat_when_asked(self) -> None:
        tab = dock.dock(self.home, self.window, dock.thread_of("👑"), focus=True)
        self.assertEqual(self.window.names(hub.MANAGER_SPACE), [hub.MANAGER_TAB, "chat"])
        self.assertEqual(self.window.done[-1], ("tab.select", {"id": tab}))

    def test_chat_off_touches_nothing(self) -> None:
        (self.home / "manager.toml").write_text("", encoding="utf-8")
        self.assertIsNone(dock.dock(self.home, self.window, "shop"))
        self.assertEqual(self.window.done, [])

    def test_an_unknown_thread_or_a_missing_space_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "no thread 'blog'"):
            dock.dock(self.home, self.window, "blog")
        self.window.spaces = [s for s in self.window.spaces if s["name"] != "shop"]
        with self.assertRaisesRegex(ValueError, "has no space 'shop' yet"):
            dock.dock(self.home, self.window, "shop")
        self.assertEqual(self.window.done, [])


class PaneWindow(Window):
    """Window, with live agents in the named tabs and each tab's panes; pane.split adds a mod pane."""

    def __init__(self, spaces: dict[str, list[str]], agents: dict[str, str]) -> None:
        super().__init__(spaces)
        self.live: dict[str, dict] = {}
        self.layout: dict[str, list[dict]] = {}
        for space in self.spaces:
            for tab in space["tabs"]:
                address = agents.get(f"{space['name']}/{tab['name']}")
                if address:
                    tab["terminals"] = [
                        {"terminal": address, "pane": f"p-{address}", "status": "working", "app": "claude-code"}
                    ]
                    self.live[address] = {"address": address}
                self.layout[tab["id"]] = [
                    {"pane": t["pane"], "terminal": t["terminal"], "mod": None, "props": {}} for t in tab["terminals"]
                ]

    def snapshot(self) -> Snapshot:
        return Snapshot(self.spaces, self.live)

    def labeled(self, label: str = "cos=1") -> dict:
        return {}

    def panes(self, tab_id: str) -> list[dict]:
        return list(self.layout.get(tab_id, [{"pane": f"p-{tab_id}", "terminal": None, "mod": "chat", "props": {}}]))

    def do(self, command: str, args: dict) -> dict:
        out = super().do(command, args)
        if command == "pane.split":
            tab = next(t for t, panes in self.layout.items() if any(p["pane"] == args["pane"] for p in panes))
            self.layout[tab].append(
                {"pane": f"p-chat-{len(self.done)}", "terminal": None, "mod": args["mod"], "props": args["props"]}
            )
            return {"pane": f"p-chat-{len(self.done)}"}
        if command == "tab.close":
            for space in self.spaces:
                space["tabs"] = [t for t in space["tabs"] if t["id"] != args["id"]]
        return out


class Undock(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        (self.home / "initiatives" / "shop").mkdir(parents=True)
        (self.home / "initiatives" / "shop" / "initiative.toml").write_text(
            'launcher = "sh -l"\n[parts]\nmanager = { tab = "im" }\n', encoding="utf-8"
        )
        (self.home / "manager.toml").write_text("[chat]\nenabled = true\n", encoding="utf-8")
        self.window = PaneWindow(
            {hub.MANAGER_SPACE: [hub.MANAGER_TAB], "shop": ["im", "chat", "review"]},
            {"shop/im": "t7", "shop/review": "t8", f"{hub.MANAGER_SPACE}/{hub.MANAGER_TAB}": "t1"},
        )

    def test_the_chat_tab_and_a_chat_pane_beside_the_terminal_go_and_no_terminal_does(self) -> None:
        self.window.layout["tab-shop-im"].append({"pane": "p-c", "terminal": None, "mod": "chat", "props": {}})
        self.window.layout["tab-shop-chat"] = [{"pane": "p-ct", "terminal": None, "mod": "chat", "props": {}}]
        said = dock.undock(self.home, self.window, "shop")
        self.assertEqual(self.window.done, [("pane.close", {"pane": "p-c"}), ("tab.close", {"id": "tab-shop-chat"})])
        self.assertEqual(len(said), 2)
        self.assertEqual(self.window.names("shop"), ["im", "review"])

    def test_nothing_docked_closes_nothing(self) -> None:
        self.window.spaces[1]["tabs"] = [t for t in self.window.spaces[1]["tabs"] if t["name"] != "chat"]
        self.assertEqual(dock.undock(self.home, self.window, "shop"), [])
        self.assertEqual(self.window.done, [])


if __name__ == "__main__":
    unittest.main()
