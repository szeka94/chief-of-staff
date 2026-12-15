"""`chat.py dock`: a thread's chat as a tab of its space, made once, right after the agent's tab;
nothing with chat off. Herdr is a stand-in that keeps the spaces' tabs."""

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
        self.spaces = [{"id": f"s-{name}", "name": name, "tabs": [{"id": f"tab-{name}-{t}", "name": t, "terminals": []}
                                                                   for t in tabs]} for name, tabs in spaces.items()]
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
            'launcher = "sh -l"\n[parts]\nmanager = { tab = "im" }\n', encoding="utf-8")
        (self.home / "manager.toml").write_text("[chat]\nenabled = true\n", encoding="utf-8")
        self.window = Window({hub.MANAGER_SPACE: [hub.MANAGER_TAB], "shop": ["im", "review"]})

    def test_it_makes_the_chat_tab_right_after_the_agents_and_only_once(self) -> None:
        tab = dock.dock(self.home, self.window, "shop")
        self.assertEqual(self.window.names("shop"), ["im", "chat", "review"])
        new = [args for command, args in self.window.done if command == "tab.new"]
        self.assertEqual(new, [{"space": "s-shop", "name": "chat", "mod": "chat", "props": {"thread": "shop"},
                                "focus": False}])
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


if __name__ == "__main__":
    unittest.main()
