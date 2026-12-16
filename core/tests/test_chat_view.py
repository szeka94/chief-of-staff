"""`chat.py view`: a file in the viewer beside a thread's chat, as the chat's View button opens it: a
split right of the chat's own pane, replacing the viewer in that tab, never another tab's. Herdr is a
stand-in that keeps each tab's panes."""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import hub
from chat import dock
from herdr import Snapshot


class Window:
    """Spaces, their tabs and each tab's panes; every command is recorded."""

    def __init__(self, spaces: dict[str, dict[str, list[dict]]]) -> None:
        self.spaces = [{"id": f"s-{name}", "name": name, "tabs": [{"id": f"tab-{name}-{t}", "name": t, "terminals": []}
                                                                   for t in tabs]} for name, tabs in spaces.items()]
        self.layout = {f"tab-{name}-{t}": panes for name, tabs in spaces.items() for t, panes in tabs.items()}
        self.done: list[tuple[str, dict]] = []

    def snapshot(self) -> Snapshot:
        return Snapshot(self.spaces, {})

    def panes(self, tab_id: str) -> list[dict]:
        return self.layout.get(tab_id, [])

    def do(self, command: str, args: dict) -> dict:
        self.done.append((command, args))
        return {}


def pane(id: str, mod: str = "", terminal: str = "") -> dict:
    return {"pane": id, "terminal": terminal or None, "mod": mod or None, "props": {}}


class View(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        (self.home / "initiatives" / "shop").mkdir(parents=True)
        (self.home / "initiatives" / "shop" / "initiative.toml").write_text(
            'launcher = "sh -l"\n[parts]\nmanager = { tab = "im" }\n', encoding="utf-8")
        (self.home / "manager.toml").write_text("[chat]\nenabled = true\n", encoding="utf-8")

    def test_it_splits_the_chat_tabs_chat_and_replaces_its_viewer_only(self) -> None:
        window = Window({
            hub.MANAGER_SPACE: {hub.MANAGER_TAB: [pane("p-t", terminal="t1"), pane("p-old", "doc")],
                                "chat": [pane("p-chat", "chat"), pane("p-doc", "doc")]},
            "shop": {"im": [pane("p-s", terminal="t2")], "chat": [pane("p-shop", "chat"), pane("p-shop-doc", "doc")]},
        })
        out = dock.view(self.home, window, "manager", "/srv/plan.md")
        self.assertEqual(out, {"tab": f"tab-{hub.MANAGER_SPACE}-chat", "pane": "p-chat", "path": "/srv/plan.md"})
        self.assertEqual(window.done, [
            ("pane.close", {"pane": "p-doc"}),
            ("pane.split", {"direction": "right", "mod": "doc", "props": {"path": "/srv/plan.md"}, "pane": "p-chat"}),
        ])

    def test_a_chat_docked_as_a_pane_in_the_agents_tab_is_found_and_focus_shows_its_tab(self) -> None:
        window = Window({"shop": {"im": [pane("p-s", terminal="t2"), pane("p-chat", "chat")], "review": []}})
        dock.view(self.home, window, "shop", "/srv/a.png", focus=True)
        self.assertEqual(window.done, [
            ("pane.split", {"direction": "right", "mod": "doc", "props": {"path": "/srv/a.png"}, "pane": "p-chat"}),
            ("tab.select", {"id": "tab-shop-im"}),
        ])

    def test_no_space_or_no_chat_is_refused_and_touches_nothing(self) -> None:
        window = Window({"shop": {"im": [pane("p-s", terminal="t2")]}})
        with self.assertRaisesRegex(ValueError, "has no chat open in 'shop'"):
            dock.view(self.home, window, "shop", "/srv/a.png")
        with self.assertRaisesRegex(ValueError, "has no space"):
            dock.view(self.home, window, "manager", "/srv/a.png")
        self.assertEqual(window.done, [])


if __name__ == "__main__":
    unittest.main()


class FromAnInitiativeManager(unittest.TestCase):
    """An initiative manager's $MANAGER_HOME is its initiative's home: the chat CLI goes to that home's
    [instance] parent, the manager's home, where the threads are."""

    def test_an_initiative_home_resolves_to_its_parent(self) -> None:
        spec = importlib.util.spec_from_file_location(
            "chat_cli", Path(__file__).resolve().parents[1] / "bin" / "chat.py")
        assert spec and spec.loader
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        with tempfile.TemporaryDirectory() as tmp:
            manager = Path(tmp) / "home"
            shop = manager / "initiatives" / "shop"
            shop.mkdir(parents=True)
            (manager / "manager.toml").write_text("[chat]\nenabled = true\n", encoding="utf-8")
            (shop / "manager.toml").write_text(
                f'[instance]\nkind = "initiative"\ninitiative = "shop"\nparent = "{manager}"\n', encoding="utf-8")
            self.assertEqual(cli._manager_home(shop), manager)
            self.assertEqual(cli._manager_home(manager), manager)
            self.assertEqual(cli._manager_home(Path(tmp)), Path(tmp))   # no manager.toml: left as given
