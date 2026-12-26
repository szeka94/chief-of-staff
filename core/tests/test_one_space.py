"""One space and one initiative manager per initiative: a stack CLI's second space is merged into
the initiative's own (core/lib/space_merge.py, at cos's start of a command part and at `cos hub-check`),
and the hub refuses a second initiative manager (core/lib/one_manager.py).
Run: python3 -m pytest -q core/tests/test_one_space.py"""

from __future__ import annotations

import io
import os
import sys
import time
from argparse import Namespace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import hub
import one_manager
import space_merge
import test_cos_mcp
from commands import hub_check
from herdr import HerdrError
from test_attention import MovingHerdr
from test_cos import Base

ALIVE = str(os.getppid())  # a live process that isn't this one: another session's hub
SHOP = """\
    folder = "FOLDER"
    launcher = "sh"
    [parts]
    services = { run = "touch up", up = "test -f up", wait = 5 }
    manager = { tab = "agents", needs = ["services"] }
    [profiles]
    default = ["services", "manager"]
    """


class Moving(MovingHerdr):
    """MovingHerdr with each terminal's start time (hc get's created_ms)."""

    def __init__(self) -> None:
        super().__init__()
        self.parked: dict = {}
        self.created: dict = {}

    def get(self, address):
        return {**super().get(address), "created_ms": self.created.get(address, 0)}


class MergeBase(Base):
    def setUp(self) -> None:
        super().setUp()
        self.herdr = Moving()
        self.cos.__init__(
            self.home, herdr=self.herdr, out=self.out, child_out=-3, sleep=self.clock.sleep, clock=self.clock
        )
        self.write(SHOP)
        self.manager_toml()

    def own_space(self) -> None:
        """shop's space, as cos or the hub opened it, with its initiative manager registered in tab agents."""
        self.herdr.add_space("shop", "agents", "chat")
        mine = self.herdr.spaces[-1]
        mine["tabs"][1]["terminals"] = []  # the chat tab: a mod, nothing runs
        self.im = mine["tabs"][0]["terminals"][0]["terminal"]
        self.herdr.labels[self.im] = {
            "cos": "1",
            "cos.role": hub.INITIATIVE_MANAGER,
            "cos.initiative": "shop",
            "cos.pid": ALIVE,
        }

    def cli_space(self, *tabs: str) -> dict:
        """A stack CLI's own space under the same name, its id the name (as one that names it so)."""
        self.herdr.spaces.append(
            {"id": "shop", "name": "shop", "folder": str(self.folder), "tabs": [self.herdr._tab(t) for t in tabs]}
        )
        return self.herdr.spaces[-1]

    def stack_cli(self, *tabs: str) -> None:
        """services' command builds its own space, as a stack CLI that missed shop's does."""
        real = self.cos.start_command

        def run(name, part):
            ok = real(name, part)
            space = self.cli_space(*tabs)
            space["tabs"].append({"id": "shop-chat", "name": "chat", "terminals": []})
            return ok

        self.cos.start_command = run

    def timing(self, wall=None) -> space_merge.Timing:
        """The test's clock; with `wall`, a space settles SETTLE s after its newest terminal started."""
        if wall is None:
            return space_merge.Timing(sleep=self.clock.sleep, ticks=self.clock)
        return space_merge.Timing(sleep=self.clock.sleep, ticks=self.clock, settle=space_merge.SETTLE, wall=wall)

    def spaces(self) -> list[tuple[str, list[str]]]:
        return [(s["id"], [t["name"] for t in s["tabs"]]) for s in self.herdr.spaces]


class StartMerges(MergeBase):
    def test_a_second_space_a_stack_cli_builds_is_merged_into_the_open_one(self) -> None:
        self.own_space()
        self.stack_cli("agents", "term", "stack")
        self.assertEqual(self.cos.run("shop", ["services"]), 0)
        self.assertEqual(self.spaces(), [("sp-shop", ["agents", "chat", "agents-2", "term", "stack"])])
        self.assertIn(("space.close", {"id": "shop", "confirmed": True}), self.herdr.calls)
        self.assertTrue(all(t["terminals"] for t in self.herdr.spaces[0]["tabs"][2:]))  # moved running, never ended
        out = self.output()
        self.assertIn("shop: moved tab term into space sp-shop", out)
        self.assertIn("shop: closed space shop, a second one under its name, now empty", out)
        self.assertNotIn("pane.close", [c for c, _ in self.herdr.calls])

    def test_moving_one_terminal_at_a_time(self) -> None:
        """Each terminal is parked and placed before the next one is touched."""
        self.own_space()
        self.stack_cli("term", "stack")
        self.cos.run("shop", ["services"])
        steps = [c for c, _ in self.herdr.calls if c in ("terminal.park", "tab.rename")]
        self.assertEqual(steps, ["terminal.park", "tab.rename", "terminal.park", "tab.rename"])

    def test_no_space_open_before_the_stack_cli_builds_the_one_space(self) -> None:
        self.stack_cli("agents", "term")
        self.assertEqual(self.cos.run("shop", ["services"]), 0)
        self.assertEqual(self.spaces(), [("shop", ["agents", "term", "chat"])])
        self.assertNotIn("space.close", [c for c, _ in self.herdr.calls])
        self.assertNotIn("terminal.park", [c for c, _ in self.herdr.calls])

    def test_a_merge_that_cannot_finish_leaves_the_space_and_the_start_stands(self) -> None:
        self.own_space()
        self.stack_cli("term")
        self.herdr.stuck = True  # parking never finishes
        self.assertEqual(self.cos.run("shop", ["services"]), 0)
        self.assertNotIn("space.close", [c for c, _ in self.herdr.calls])
        self.assertIn("shop space: could not merge a second space under 'shop'", self.output())
        self.assertEqual(len(self.herdr.spaces), 2)  # nothing closed with anything in it


class Keeper(MergeBase):
    def test_the_space_the_initiative_manager_runs_in_is_kept_wherever_it_is(self) -> None:
        cli = self.cli_space("term")  # first in Herdr's order
        self.own_space()
        done = space_merge.merge(self.herdr, "shop", "shop", timing=self.timing())
        self.assertEqual(done.into, "sp-shop")
        self.assertEqual(self.spaces(), [("sp-shop", ["agents", "chat", "term"])])
        self.assertNotIn(cli, self.herdr.spaces)

    def test_without_a_manager_the_space_open_before_is_kept(self) -> None:
        self.cli_space("term")
        self.herdr.add_space("shop", "notes")
        done = space_merge.merge(self.herdr, "shop", "shop", before=["sp-shop"], timing=self.timing())
        self.assertEqual(done.into, "sp-shop")

    def test_a_space_still_being_built_waits_for_a_later_check(self) -> None:
        self.own_space()
        cli = self.cli_space("term")
        now = time.time()
        self.herdr.created[cli["tabs"][0]["terminals"][0]["terminal"]] = (now - 5) * 1000
        [done] = space_merge.merge_all(self.herdr, {"shop": "shop"}, self.timing(wall=lambda: now))
        self.assertEqual(done.moved, [])
        self.assertIn("left space shop for now", done.lines()[0])
        [done] = space_merge.merge_all(self.herdr, {"shop": "shop"}, self.timing(wall=lambda: now + space_merge.SETTLE))
        self.assertEqual(done.moved, ["term"])
        self.assertEqual(self.spaces(), [("sp-shop", ["agents", "chat", "term"])])

    def test_one_space_is_left_alone(self) -> None:
        self.own_space()
        self.assertEqual(space_merge.merge_all(self.herdr, {"shop": "shop"}), [])
        self.assertEqual(self.herdr.calls, [])

    def run_check(self, dry_run: bool) -> str:
        out = io.StringIO()
        args = Namespace(dry_run=dry_run, json=False)
        with (
            mock.patch.object(hub_check, "Herdr", return_value=self.herdr),
            mock.patch.object(hub_check.hub_gone, "find", return_value=[]),
            mock.patch.object(hub_check.hub_gone, "report", return_value=hub_check.hub_gone.Outcome()),
            mock.patch.object(space_merge, "SETTLE", 0.0),
        ):
            self.assertEqual(hub_check.run(args, self.home, self.home, out, err=io.StringIO()), 0)
        return out.getvalue()

    def test_hub_check_merges_a_second_space(self) -> None:
        self.own_space()
        self.cli_space("term", "stack")
        self.assertIn("shop: 2 spaces answer to its space: sp-shop, shop", self.run_check(dry_run=True))
        self.assertEqual(len(self.herdr.spaces), 2)  # a dry run moves nothing
        out = self.run_check(dry_run=False)
        self.assertIn("shop: moved tab stack into space sp-shop", out)
        self.assertEqual(self.spaces(), [("sp-shop", ["agents", "chat", "term", "stack"])])


class Refuse(test_cos_mcp.Base):
    """shop's initiative manager runs in t2; a second session of it starts in t3."""

    def setUp(self) -> None:
        super().setUp()
        self.herdr.labels["t2"].update({"cos.initiative": "shop", "cos.pid": ALIVE})

    def test_a_second_initiative_manager_is_closed_and_not_registered(self) -> None:
        second = self.hub(self.shop, "t3")
        second.register()
        self.assertEqual(second.refused, "t2")
        self.assertNotIn("cos.role", self.herdr.labels_of("t3"))
        self.assertIn(("pane.close", {"pane": "pt3"}), self.herdr.calls)
        self.assertEqual(list((self.home / "attention").glob("*.md")), [])  # nothing for the owner
        self.assertEqual(self.herdr.labels_of("t2")["cos.pid"], ALIVE)  # the first runs on

    def test_one_with_no_pane_is_ended_by_its_terminal(self) -> None:
        for tab in (t for s in self.herdr.spaces for t in s["tabs"]):
            for term in tab["terminals"]:
                del term["pane"]
        self.hub(self.shop, "t3").register()
        self.assertIn(("terminal.kill", {"terminal": "t3"}), self.herdr.calls)

    def test_one_that_cannot_be_closed_goes_to_the_owner(self) -> None:
        real = self.herdr.do

        def do(command, args):
            if command in ("pane.close", "terminal.kill"):
                raise HerdrError("hc kill: no such terminal")
            return real(command, args)

        self.herdr.do = do
        self.hub(self.shop, "t3").register()
        [item] = (self.home / "attention").glob("*.md")
        text = item.read_text()
        self.assertIn("shop: a second initiative manager could not be closed", text)
        self.assertIn("hc kill t3", text)

    def test_the_first_one_registers_when_the_other_has_ended(self) -> None:
        self.herdr.labels["t2"]["cos.pid"] = "999999"
        with mock.patch.object(one_manager.hub_spool, "pid_alive", return_value=False):
            second = self.hub(self.shop, "t3")
            second.register()
        self.assertEqual(second.refused, "")
        self.assertEqual(self.herdr.labels_of("t3")["cos.role"], hub.INITIATIVE_MANAGER)

    def test_the_same_terminal_registering_again_is_no_duplicate(self) -> None:
        self.herdr.labels["t2"]["cos.pid"] = ALIVE
        again = self.hub(self.shop, "t2")
        again.register()
        self.assertEqual(again.refused, "")

    def test_another_initiatives_manager_is_no_duplicate(self) -> None:
        self.herdr.labels["t2"]["cos.initiative"] = "blog"
        second = self.hub(self.shop, "t3")
        second.register()
        self.assertEqual(second.refused, "")

    def test_agents_are_never_refused(self) -> None:
        agent = self.hub(self.shop, "t3", agent=True)
        agent.register()
        self.assertEqual(agent.refused, "")
        self.assertEqual(self.herdr.labels_of("t3")["cos.role"], hub.AGENT)
