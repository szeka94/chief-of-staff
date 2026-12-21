"""A manager or initiative manager whose hub is gone is found, raised in Attention once, and closed
when the hub is back (core/lib/hub_gone.py, `cos hub-check`)."""

from __future__ import annotations

import datetime
import io
import sys
import unittest
from argparse import Namespace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import attention
import hub
import hub_gone
from commands import hub_check
from herdr import HerdrError, Snapshot

NOW = datetime.datetime(2026, 12, 21, 14, 7, tzinfo=datetime.timezone.utc).replace(tzinfo=None)
MANAGER_PID, SHOP_PID = 101, 202


def tab(name: str, terminal: str) -> dict:
    return {"name": name, "id": f"tb-{terminal}", "terminals": [{"terminal": terminal, "status": "done"}]}


class FakeHerdr:
    """A window with the manager in t1 and shop's initiative manager in t2."""

    def __init__(self) -> None:
        self.spaces = [
            {"name": hub.MANAGER_SPACE, "tabs": [tab(hub.MANAGER_TAB, "t1")]},
            {"name": "shop", "tabs": [tab("manager", "t2")]},
        ]
        self.live = {"t1": {"agent": "claude-code", "turn": 3}, "t2": {"agent": "claude-code", "turn": 3}}
        self.labels = {"t1": {"cos": "1", "cos.pid": str(MANAGER_PID)}, "t2": {"cos": "1", "cos.pid": str(SHOP_PID)}}
        self.looks = 0

    def available(self) -> bool:
        return True

    def snapshot(self) -> Snapshot:
        self.looks += 1
        return Snapshot(self.spaces, self.live)

    def labeled(self, label: str = "cos=1") -> dict:
        return {t: dict(v) for t, v in self.labels.items() if v.get("cos") == "1"}


class Fixture(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = TemporaryDirectory()
        self.home = Path(self.tmp.name)
        (self.home / "initiatives" / "shop").mkdir(parents=True)
        (self.home / "initiatives" / "shop" / "initiative.toml").write_text(
            '[parts]\nmanager = { launcher = "claude" }\n'
        )
        self.herdr = FakeHerdr()
        self.alive = {MANAGER_PID, SHOP_PID}
        self.queue = attention.queue_dir(self.home)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def find(self) -> list:
        return hub_gone.find(self.home, self.herdr, lambda s: None, alive=self.alive.__contains__)


class HubGoneTests(Fixture):
    def test_every_hub_running_is_nothing_gone(self):
        self.assertEqual(self.find(), [])
        self.assertEqual(self.herdr.looks, 1)  # no second look when the first finds nothing

    def test_an_ended_hub_and_a_cleared_registration_both_count(self):
        self.alive.discard(MANAGER_PID)  # its process ended; its labels stayed
        self.herdr.labels["t2"] = {}  # it unregistered on its way out
        gone = {g.label: g for g in self.find()}
        self.assertEqual(set(gone), {"manager", "shop"})
        self.assertIn(f"pid {MANAGER_PID}", gone["manager"].why)
        self.assertEqual(gone["shop"].why, "nothing registered in its terminal")
        self.assertEqual(gone["shop"].fix, "/mcp → reconnect cos in shop / manager")
        self.assertIn("no signals, no hub tools", gone["manager"].line())

    def test_a_session_still_in_its_first_turn_or_a_shell_is_not_flagged(self):
        self.herdr.labels = {}
        self.herdr.live["t1"]["turn"] = 0
        self.herdr.live["t2"]["agent"] = "zsh"
        self.assertEqual(self.find(), [])

    def test_a_hub_back_by_the_second_look_is_not_flagged(self):
        self.herdr.labels["t2"] = {}
        herdr = self.herdr

        def reconnected(seconds: float) -> None:
            herdr.labels["t2"] = {"cos": "1", "cos.pid": str(SHOP_PID)}

        self.assertEqual(hub_gone.find(self.home, herdr, reconnected, alive=self.alive.__contains__), [])

    def test_an_initiative_whose_manager_is_off_is_not_watched(self):
        (self.home / "initiatives" / "shop" / "initiative.toml").write_text(
            '[parts]\nmanager = { launcher = "claude", off = true }\n'
        )
        self.assertEqual([w[0] for w in hub_gone.watched(self.home)], [""])

    def test_one_item_per_agent_raised_once_and_closed_when_the_hub_is_back(self):
        self.herdr.labels["t2"] = {}
        gone = self.find()
        raised, closed = hub_gone.report(self.home, gone, NOW)
        self.assertEqual((raised, closed), (["shop.hub-gone"], []))
        item, body = attention.load(self.queue, "shop.hub-gone")
        self.assertEqual(item["kind"], "error")
        self.assertEqual(item["initiative"], "shop")
        self.assertIn("/mcp → reconnect cos in shop / manager", item["decide"])
        self.assertIn("closes by itself", body)
        before = attention.path_of(self.queue, "shop.hub-gone").read_text()
        self.assertEqual(hub_gone.report(self.home, gone, NOW + datetime.timedelta(minutes=1)), ([], []))
        self.assertEqual(attention.path_of(self.queue, "shop.hub-gone").read_text(), before)  # untouched
        self.herdr.labels["t2"] = {"cos": "1", "cos.pid": str(SHOP_PID)}
        self.assertEqual(hub_gone.report(self.home, self.find(), NOW), ([], ["shop.hub-gone"]))
        self.assertFalse(attention.path_of(self.queue, "shop.hub-gone").exists())
        (closed_item,) = attention.closed_items(self.queue)
        self.assertEqual(closed_item["status"], attention.DROPPED)

    def test_an_agents_own_item_under_the_key_is_left_alone(self):
        raiser = {"initiative": "shop", "role": attention.IM_ROLE, "raised_by": "t2"}
        attention.raise_item(
            self.queue,
            {"key": hub_gone.KEY, "kind": "question", "title": "mine", "about": "a", "decide": "b"},
            raiser,
            NOW,
        )
        self.assertEqual(hub_gone.report(self.home, [], NOW), ([], []))
        self.assertTrue(attention.path_of(self.queue, "shop.hub-gone").exists())


class HubCheckCommandTests(Fixture):
    def command(self, dry_run: bool = False) -> tuple:
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch.object(hub_check, "Herdr", return_value=self.herdr),
            mock.patch.object(hub_gone.hub, "pid_alive", self.alive.__contains__),
            mock.patch.object(hub_check.clock, "sleep"),
        ):
            code = hub_check.run(Namespace(dry_run=dry_run, json=False), self.home, self.home, out, err=err)
        return code, out.getvalue(), err.getvalue()

    def test_raises_and_says_so(self):
        self.alive.discard(MANAGER_PID)
        code, out, _ = self.command(dry_run=True)
        self.assertEqual(code, 1)
        self.assertIn("manager: hub gone", out)
        self.assertEqual(attention.items(self.queue), [])
        code, out, _ = self.command()
        self.assertIn("raised manager.hub-gone in Attention", out)
        self.alive.add(MANAGER_PID)
        self.assertEqual(self.command()[:2], (0, "closed manager.hub-gone: the hub is back\n"))

    def test_herdr_failing_checks_and_closes_nothing(self):
        self.herdr.snapshot = mock.Mock(side_effect=HerdrError("down"))
        code, _, err = self.command()
        self.assertEqual(code, 2)
        self.assertIn("nothing checked", err)


if __name__ == "__main__":
    unittest.main()
