"""`chat.py view`: a file in the viewer beside a thread's chat, as the chat's View button opens it: a
split right of the chat's own pane, replacing the viewer in that tab, never another tab's. Herdr is a
stand-in that keeps each tab's panes."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import hub
import policy
from chat import dock
from herdr import HerdrError, Snapshot

ROOT = Path(__file__).resolve().parents[2]
_spec = spec_from_file_location("chat_cli_view", ROOT / "core" / "bin" / "chat.py")
assert _spec is not None and _spec.loader is not None
chat_cli = module_from_spec(_spec)
_spec.loader.exec_module(chat_cli)


class Window:
    """Spaces, their tabs and each tab's panes; every command is recorded."""

    def __init__(self, spaces: dict[str, dict[str, list[dict]]]) -> None:
        self.spaces = [
            {
                "id": f"s-{name}",
                "name": name,
                "tabs": [{"id": f"tab-{name}-{t}", "name": t, "terminals": []} for t in tabs],
            }
            for name, tabs in spaces.items()
        ]
        self.layout = {f"tab-{name}-{t}": panes for name, tabs in spaces.items() for t, panes in tabs.items()}
        self.done: list[tuple[str, dict]] = []

    def snapshot(self) -> Snapshot:
        return Snapshot(self.spaces, {})

    def panes(self, tab_id: str) -> list[dict]:
        return self.layout.get(tab_id, [])

    def do(self, command: str, args: dict) -> dict:
        self.done.append((command, args))
        return {}


def pane(key: str, mod: str = "", terminal: str = "") -> dict:
    return {"pane": key, "terminal": terminal or None, "mod": mod or None, "props": {}}


class View(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        (self.home / "initiatives" / "shop").mkdir(parents=True)
        (self.home / "initiatives" / "shop" / "initiative.toml").write_text(
            'launcher = "sh -l"\n[parts]\nmanager = { tab = "im" }\n', encoding="utf-8"
        )
        (self.home / "manager.toml").write_text("[chat]\nenabled = true\n", encoding="utf-8")

    def test_it_splits_the_chat_tabs_chat_and_replaces_its_viewer_only(self) -> None:
        window = Window(
            {
                hub.MANAGER_SPACE: {
                    hub.MANAGER_TAB: [pane("p-t", terminal="t1"), pane("p-old", "doc")],
                    "chat": [pane("p-chat", "chat"), pane("p-doc", "doc")],
                },
                "shop": {
                    "im": [pane("p-s", terminal="t2")],
                    "chat": [pane("p-shop", "chat"), pane("p-shop-doc", "doc")],
                },
            }
        )
        out = dock.view(self.home, window, "manager", "/srv/plan.md")
        self.assertEqual(out, {"tab": f"tab-{hub.MANAGER_SPACE}-chat", "pane": "p-chat", "path": "/srv/plan.md"})
        self.assertEqual(
            window.done,
            [
                ("pane.close", {"pane": "p-doc"}),
                (
                    "pane.split",
                    {"direction": "right", "mod": "doc", "props": {"path": "/srv/plan.md"}, "pane": "p-chat"},
                ),
            ],
        )

    def test_a_chat_docked_as_a_pane_in_the_agents_tab_is_found_and_focus_shows_its_tab(self) -> None:
        window = Window({"shop": {"im": [pane("p-s", terminal="t2"), pane("p-chat", "chat")], "review": []}})
        dock.view(self.home, window, "shop", "/srv/a.png", focus=True)
        self.assertEqual(
            window.done,
            [
                ("pane.split", {"direction": "right", "mod": "doc", "props": {"path": "/srv/a.png"}, "pane": "p-chat"}),
                ("tab.select", {"id": "tab-shop-im"}),
            ],
        )

    def test_no_space_or_no_chat_is_refused_and_touches_nothing(self) -> None:
        window = Window({"shop": {"im": [pane("p-s", terminal="t2")]}})
        with self.assertRaisesRegex(ValueError, "has no chat open in 'shop'"):
            dock.view(self.home, window, "shop", "/srv/a.png")
        with self.assertRaisesRegex(ValueError, "has no space"):
            dock.view(self.home, window, "manager", "/srv/a.png")
        self.assertEqual(window.done, [])


class OnTop(unittest.TestCase):
    """`chat.py view --overlay`: on top of the thread's space view (core/lib/views/), until --close."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home, self.herdr = Path(tmp.name) / "home", Path(tmp.name) / "herdr"
        (self.home / "initiatives" / "shop").mkdir(parents=True)
        (self.home / "initiatives" / "shop" / "initiative.toml").write_text(
            'launcher = "sh -l"\n[parts]\nmanager = { tab = "im" }\n', encoding="utf-8"
        )
        (self.home / "manager.toml").write_text("[chat]\nenabled = true\n", encoding="utf-8")
        self.herdr.mkdir()
        self.file = Path(tmp.name) / "plan.md"
        self.file.write_text("# plan\n", encoding="utf-8")
        self.told: list[str] = []

    def chat(self, *argv: str) -> tuple[int, str]:
        def do(_self, command: str, _args: dict) -> dict:
            self.told.append(command)
            raise HerdrError("the window isn't running")  # the overlay waits in the file anyway

        out = io.StringIO()
        with (
            mock.patch.dict(os.environ, {"HERDR_APP_HOME": str(self.herdr)}),
            mock.patch("herdr.Herdr.do", do),
            redirect_stdout(out),
        ):
            code = chat_cli.main(["--home", str(self.home), *argv])
        return code, out.getvalue()

    def on_top(self) -> dict:
        return json.loads((self.herdr / "cos-overlays.json").read_text(encoding="utf-8"))

    def test_a_file_goes_on_top_of_its_threads_space_and_comes_off_again(self) -> None:
        code, said = self.chat("view", str(self.file), "--thread", "shop", "--overlay", "--json")
        self.assertEqual((code, json.loads(said)), (0, {"space": "shop", "path": str(self.file.resolve())}))
        self.assertEqual(self.on_top()["shop"]["path"], str(self.file.resolve()))
        self.assertEqual(self.told, ["space-view.sync"])
        code, said = self.chat("view", "--thread", "shop", "--overlay", "--close", "--json")
        self.assertEqual((code, json.loads(said)), (0, {"space": "shop", "closed": True}))
        self.assertEqual(self.on_top(), {})

    def test_a_secret_or_a_missing_file_is_refused(self) -> None:
        secret = self.file.parent / policy.OWNER_SECRETS[0]  # a stand-in named like the owner's secret
        secret.write_text("x", encoding="utf-8")
        for path in (secret, self.file.parent / "gone.md"):
            code, _ = self.chat("view", str(path), "--thread", "shop", "--overlay")
            self.assertNotEqual(code, 0)
        self.assertFalse((self.herdr / "cos-overlays.json").exists())


class FromAnInitiativeManager(unittest.TestCase):
    """An initiative manager's $MANAGER_HOME is its initiative's home: the chat CLI goes to that home's
    [instance] parent, the manager's home, where the threads are."""

    def test_an_initiative_home_resolves_to_its_parent(self) -> None:
        spec = importlib.util.spec_from_file_location(
            "chat_cli", Path(__file__).resolve().parents[1] / "bin" / "chat.py"
        )
        assert spec and spec.loader
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        with tempfile.TemporaryDirectory() as tmp:
            manager = Path(tmp) / "home"
            shop = manager / "initiatives" / "shop"
            shop.mkdir(parents=True)
            (manager / "manager.toml").write_text("[chat]\nenabled = true\n", encoding="utf-8")
            (shop / "manager.toml").write_text(
                f'[instance]\nkind = "initiative"\ninitiative = "shop"\nparent = "{manager}"\n', encoding="utf-8"
            )
            self.assertEqual(cli._manager_home(shop), manager)
            self.assertEqual(cli._manager_home(manager), manager)
            self.assertEqual(cli._manager_home(Path(tmp)), Path(tmp))  # no manager.toml: left as given


if __name__ == "__main__":
    unittest.main()
