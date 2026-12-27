"""Restart, stop and cleanup never end what else runs in a part's tab, first of all the owner's command pane."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import still_open
import test_cos
import winddown
from herdr import HerdrError

KEPT = "manager" + still_open.MARK


class StillOpen(test_cos.StackBase):
    """shop's initiative manager in tab `manager`, a pane split below it, and a tab `term`."""

    def setUp(self) -> None:
        super().setUp()
        self.manager_toml()
        self.write('folder = "FOLDER"\nlauncher = "sh"\n[parts]\nmanager = { task = "Start." }\n')
        self.herdr.add_space("shop", "term")
        self.tab = self.herdr._tab("manager", ["claude"])
        self.herdr.spaces[0]["tabs"].insert(0, self.tab)
        self.im = self.tab["terminals"][0]["terminal"]
        self.herdr.labels[self.im] = {"cos": "1", "cos.role": "initiative-manager", "cos.session": "s-1"}
        self.pane = self.split("t-pane")

    def split(self, address: str) -> str:
        self.tab["terminals"].append({"terminal": address, "pane": f"p-{address}", "status": None})
        return address

    def waits(self, command: str = "infisical login") -> None:
        self.herdr.owners[self.pane] = command

    def at(self, tab: str) -> list[str]:
        return [
            t["terminal"]
            for s in self.herdr.spaces
            for one in s["tabs"]
            if one["name"] == tab
            for t in one["terminals"]
        ]

    def commands(self) -> list[str]:
        return [command for command, _ in self.herdr.calls]

    def told(self) -> list[dict]:
        inbox = self.home / "initiatives/shop/.signals/inbox"
        return [json.loads(f.read_text()) for f in sorted(inbox.glob("*.json"))] if inbox.is_dir() else []

    def test_a_restart_leaves_the_owners_pane_and_tells_the_manager_where(self) -> None:
        self.waits("infisical login --password=hunter2hunter2")
        self.assertEqual(self.cos.restart("shop", ["manager"]), 0, self.output())
        self.assertNotIn("tab.close", self.commands())
        self.assertEqual(self.at(KEPT), [self.pane])
        self.assertEqual(self.herdr.tabs("shop"), ["manager", KEPT, "term"])
        self.assertEqual(self.herdr.tab_argv("shop", "manager")[-1], "--resume=s-1")
        self.assertIn(f"left open in tab {KEPT}: the owner's command `infisical login", self.output())
        (line,) = self.told()
        self.assertEqual((line["kind"], line["within"]), ("still_open", 0))
        self.assertIn(KEPT, line["text"])
        self.assertNotIn("hunter2", line["text"] + self.output())

    def test_a_program_in_a_split_stays_and_a_shell_at_its_prompt_goes(self) -> None:
        self.assertEqual(self.cos.restart("shop", ["manager"]), 0)
        self.assertEqual(self.herdr.tabs("shop"), ["manager", "term"])
        self.assertEqual(self.told(), [])
        self.tab = self.herdr.spaces[0]["tabs"][0]
        self.herdr.running[self.split("t-vim")] = "vim"
        self.assertEqual(self.cos.restart("shop", ["manager"], session="s-1"), 0)
        self.assertEqual(self.at(KEPT), ["t-vim"])
        self.assertIn("vim (t-vim)", self.output())

    def test_a_pane_that_cannot_be_read_stays(self) -> None:
        real = self.herdr.get

        def get(address):
            if address == self.pane:
                raise HerdrError("hc get: no")
            return real(address)

        with mock.patch.object(self.herdr, "get", get):
            self.assertEqual(self.cos.restart("shop", ["manager"]), 0)
        self.assertEqual(self.at(KEPT), [self.pane])

    def test_a_manager_that_ended_starts_again_beside_the_owners_pane(self) -> None:
        self.waits()
        self.tab["terminals"].pop(0)  # its own pane went with it
        ini = self.load()
        self.assertTrue(self.cos.start_tab(ini, ini.parts["manager"], self.herdr.snapshot()))
        self.assertEqual(self.at(KEPT), [self.pane])
        self.assertIn("manager", self.herdr.tabs("shop"))

    def test_a_pane_that_does_not_close_leaves_the_manager_findable(self) -> None:
        self.waits()
        real = self.herdr.do

        def do(command, args):
            if command == "pane.close":
                raise HerdrError("no")
            return real(command, args)

        self.herdr.do = do
        self.assertEqual(self.cos.restart("shop", ["manager"]), 1)
        self.assertEqual(self.at("manager"), [self.im, self.pane])

    def test_stop_leaves_it_and_says_so(self) -> None:
        self.waits()
        self.assertEqual(self.cos.stop("shop", ["manager"]), 0)
        self.assertEqual(self.herdr.tabs("shop"), [KEPT, "term"])
        self.assertIn(f"left open in tab {KEPT}: the owner's command `infisical login` (t-pane)", self.output())
        self.assertNotIn("closed tab", self.output())

    def sweep(self) -> None:
        run = winddown.Run(winddown.Options(now=True, close_space=True), True, lambda: None, lambda: 0.0)
        self.assertEqual(winddown.stop(self.cos, "shop", ["manager"], run), 0)

    def test_a_sweep_leaves_it_until_only_a_shell_is_left(self) -> None:
        self.herdr.running[self.pane] = "vim"
        self.sweep()
        self.assertEqual(self.herdr.tabs("shop"), [KEPT])  # `term` is a leftover
        del self.herdr.running[self.pane]
        self.sweep()
        self.assertEqual(self.herdr.spaces, [])

    def test_a_sweep_leaves_a_command_for_the_owner_in_any_tab(self) -> None:
        term = self.at("term")[0]
        self.herdr.owners[term] = "sudo true"
        self.sweep()
        self.assertEqual(self.herdr.tabs("shop"), ["term"])

    def test_a_space_a_stack_built_stays_open_for_it(self) -> None:
        (self.folder / "up").touch()
        self.write(
            'folder = "FOLDER"\nlauncher = "sh"\nspace_by = "services"\n[parts]\n'
            'services = { run = "touch up", up = "test -f up", stop = "rm up" }\nmanager = {}\n'
        )
        self.waits()
        self.assertEqual(self.cos.stop("shop", ["services", "manager"]), 0, self.output())
        self.assertEqual(self.at(KEPT), [self.pane])
        self.assertIn("left space shop open: a command for the owner is in tab", self.output())

    def test_an_agent_the_owner_is_discussing_with_here_is_not_taken_for_the_manager(self) -> None:
        self.herdr.labels[self.im] = {}  # its hub never registered
        self.herdr.labels[self.pane] = {"cos.role": "agent", "attention.tab": "tb-elsewhere"}
        self.herdr.running[self.pane] = "claude"
        self.assertEqual(self.cos.stop("shop", ["manager"], force=True), 0)
        self.assertEqual(self.at(KEPT), [self.pane])

    def restored_shell(self, role: str = "initiative-manager") -> str:
        """A shell Herdr brought back after a reboot, first in the tab, with its dead session's labels."""
        self.herdr.labels[self.pane] = {"cos": "1", "cos.role": role, "cos.session": "s-old", "cos.pid": "999999999"}
        self.tab["terminals"].reverse()
        self.tab["terminals"][1]["app"] = "claude-code"  # the live one, as the layout names it
        return self.pane

    def test_a_restart_closes_the_live_manager_not_a_shell_left_from_before_a_reboot(self) -> None:
        self.restored_shell()
        self.herdr.running[self.im] = "claude"
        self.assertEqual(self.cos.restart("shop", ["manager"], session="s-1"), 0, self.output())
        self.assertEqual(self.herdr.tabs("shop"), ["manager", "term"])  # no "still open" beside it
        self.assertNotIn(self.im, self.at("manager"))
        self.assertEqual(self.herdr.tab_argv("shop", "manager")[-1], "--resume=s-1")
        self.assertEqual(self.told(), [])

    def test_it_closes_the_live_manager_before_its_hub_registers_too(self) -> None:
        self.restored_shell()
        self.herdr.running[self.im] = "claude"
        self.herdr.running[self.pane] = "vim"  # the owner uses the old shell
        self.herdr.labels[self.im] = {}
        self.assertEqual(self.cos.restart("shop", ["manager"], session="s-1"), 0, self.output())
        self.assertEqual(self.at(KEPT), [self.pane])
        self.assertNotIn(self.im, self.at("manager"))
