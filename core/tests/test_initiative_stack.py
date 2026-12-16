"""The initiative_stack source (core/sources/initiative_stack.py): a stack that builds its space
(space_by) running without its initiative manager. Run: python3 -m pytest -q core/tests/test_initiative_stack.py"""

from __future__ import annotations

import unittest
from pathlib import Path

from test_cos import ROOT, Base
from watch import IMPORTANT, INFO, load_sources  # core/lib is on the path once test_cos is imported

SOURCES = {s.name: type(s) for s in load_sources(ROOT / "core" / "sources")}
SHOP = """\
    folder = "FOLDER"
    launcher = "sh"
    space_by = "services"
    [parts]
    services = { run = "touch up", up = "test -f up", stop = "rm up" }
    manager = { needs = ["services"] }
    """


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


class InitiativeStack(Base):
    def setUp(self) -> None:
        super().setUp()
        (self.home / "manager.toml").write_text('[instance]\nkind = "manager"\n', encoding="utf-8")
        self.write(SHOP)
        self.manager_toml()
        self.memory: dict = {}
        self.now = Clock()
        self.src = SOURCES["initiative_stack"]()
        self.src.name, self.src.home, self.src.herdr, self.src.now = "initiative_stack", self.home, self.herdr, self.now

    def poll(self) -> list[tuple[str, str, str]]:
        return [(s.kind, s.level, s.text) for s in self.src.poll(self.memory)]

    def stack(self, up: bool) -> None:
        path = Path(self.folder) / "up"
        path.touch() if up else path.unlink(missing_ok=True)

    def manager(self, running: bool) -> None:
        if running:
            self.herdr.add_space("shop", "services")
            self.herdr.spaces[0]["tabs"].insert(0, self.herdr._tab("manager", ["claude"]))
        else:
            for s in self.herdr.spaces:
                s["tabs"] = [t for t in s["tabs"] if t["name"] != "manager"]

    def test_the_manager_ends_while_the_stack_runs(self) -> None:
        self.stack(True)
        self.manager(True)
        self.assertEqual(self.poll(), [])
        self.manager(False)
        [(kind, level, text)] = self.poll()
        self.assertEqual((kind, level), ("stack_unattended", IMPORTANT))
        self.assertIn("shop's initiative manager ended while its services stack still runs", text)
        self.assertEqual(self.poll(), [])  # once per spell
        self.manager(True)
        self.assertEqual(self.poll(), [("stack_attended", INFO, "shop: its initiative manager runs again")])
        self.assertEqual(self.poll(), [])

    def test_a_stack_alone_long_enough_though_no_manager_was_seen(self) -> None:
        """A session that started and ended between two polls (a Discuss) leaves no trace in Herdr."""
        self.stack(True)
        self.herdr.add_space("shop", "services")
        self.assertEqual(self.poll(), [])
        self.now.t += 9 * 60
        self.assertEqual(self.poll(), [])
        self.now.t += 60
        [(kind, _, text)] = self.poll()
        self.assertEqual(kind, "stack_unattended")
        self.assertIn("services stack has run 10 min without its initiative manager", text)
        self.stack(False)
        self.assertEqual(self.poll(), [("stack_attended", INFO, "shop: services stopped too")])

    def test_both_stopped_or_both_running_is_quiet(self) -> None:
        self.assertEqual(self.poll(), [])
        self.manager(True)
        self.manager(False)  # the space, without a manager, and no stack
        self.now.t += 3600
        self.assertEqual(self.poll(), [])
        self.stack(True)
        self.manager(True)
        self.now.t += 3600
        self.assertEqual(self.poll(), [])

    def test_a_manager_discuss_moved_still_runs(self) -> None:
        self.stack(True)
        self.manager(True)
        self.poll()
        tab = self.herdr.spaces[0]["tabs"].pop(0)  # below an Attention item in another space
        self.herdr.add_space("👑 manager", "manager")
        self.herdr.spaces[-1]["tabs"].append(tab)
        address = tab["terminals"][0]["terminal"]
        self.herdr.labels[address] = {
            "attention.space": "sp-shop",
            "attention.tab": "tb-gone",
            "attention.name": "manager",
            "attention.space_name": "shop",
        }
        self.assertEqual(self.poll(), [])

    def test_only_initiatives_whose_stack_builds_the_space(self) -> None:
        self.write(SHOP.replace('space_by = "services"\n', ""))
        self.stack(True)
        self.now.t += 3600
        self.assertEqual(self.poll(), [])
        self.assertEqual(self.memory, {})

    def test_nothing_in_an_initiative_managers_home(self) -> None:
        (self.home / "manager.toml").write_text(
            '[instance]\nkind = "initiative"\ninitiative = "shop"\nparent = "/nowhere"\n', encoding="utf-8"
        )
        self.stack(True)
        self.now.t += 3600
        self.assertEqual(self.poll(), [])


if __name__ == "__main__":
    unittest.main()
