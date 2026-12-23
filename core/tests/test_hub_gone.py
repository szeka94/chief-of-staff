"""A manager or initiative manager whose hub is gone or updated under it is found. The manager's is
raised in Attention once and closed when its hub is back; an initiative manager is told through the
hub to restart itself, once per update or outage, and reaches the owner only when its hub is still
gone ESCALATE later (core/lib/hub_gone.py, `cos hub-check`)."""

from __future__ import annotations

import datetime
import io
import json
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
        self.spool = hub.Spool(self.home / "run" / "cos-hub")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def find(self) -> list:
        return hub_gone.find(self.home, self.herdr, lambda s: None, alive=self.alive.__contains__)

    def report(self, gone: list, at: datetime.datetime = NOW) -> tuple:
        done = hub_gone.report(self.home, gone, at, self.spool)
        return done.raised, done.closed

    def mail(self, terminal: str) -> list[dict]:
        box = self.spool.root / "mail" / terminal
        return [json.loads(p.read_text()) for p in self.spool.files(box)] if box.is_dir() else []

    def updated(self) -> hub_gone.Gone:
        why = f"{hub_gone.UPDATED}: its hub, pid {SHOP_PID}, started from older code"
        return hub_gone.Gone("shop", "t2", "shop", "manager", why, updated=True)

    def raise_old_item(self, gone: hub_gone.Gone) -> None:
        """What the code before this change raised for an initiative manager."""
        attention.raise_item(self.queue, hub_gone._fields(gone), hub_gone._raiser(self.home, "shop"), NOW)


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

    def test_a_hub_started_from_older_code_is_updated_under_it(self):
        code = self.home / "code"
        (code / "core" / "lib").mkdir(parents=True)
        (code / "core" / "lib" / "a.py").write_text("")
        self.herdr.labels["t2"].update({hub.CODE_LABEL: str(code), hub.CODE_STAMP_LABEL: "older"})
        (gone,) = self.find()
        self.assertTrue(gone.updated)
        self.assertEqual(gone.key, "t2:updated")

    def test_an_initiative_whose_manager_is_off_is_not_watched(self):
        (self.home / "initiatives" / "shop" / "initiative.toml").write_text(
            '[parts]\nmanager = { launcher = "claude", off = true }\n'
        )
        self.assertEqual([w[0] for w in hub_gone.watched(self.home)], [""])

    def test_the_managers_hub_is_one_item_raised_once_and_closed_when_it_is_back(self):
        self.alive.discard(MANAGER_PID)
        gone = self.find()
        self.assertEqual(self.report(gone), (["manager.hub-gone"], []))
        item, body = attention.load(self.queue, "manager.hub-gone")
        self.assertEqual(item["kind"], "error")
        self.assertIn(f"/mcp → reconnect cos in {hub.MANAGER_SPACE} / {hub.MANAGER_TAB}", item["decide"])
        self.assertIn("closes by itself", body)
        before = attention.path_of(self.queue, "manager.hub-gone").read_text()
        self.assertEqual(self.report(gone, NOW + datetime.timedelta(minutes=1)), ([], []))
        self.assertEqual(attention.path_of(self.queue, "manager.hub-gone").read_text(), before)  # untouched
        self.assertEqual(self.mail("t1"), [])  # the manager is never told: only the owner can reconnect it
        self.alive.add(MANAGER_PID)
        self.assertEqual(self.report(self.find()), ([], ["manager.hub-gone"]))
        (closed_item,) = attention.closed_items(self.queue)
        self.assertEqual(closed_item["status"], attention.DROPPED)
        self.assertEqual(closed_item["answer"]["note"], "The hub is back.")

    def test_the_managers_hub_updated_under_it_closes_once_it_runs_the_new_code(self):
        why = f"{hub_gone.UPDATED}: its hub, pid {MANAGER_PID}, started from older code"
        stale = hub_gone.Gone("", "t1", hub.MANAGER_SPACE, hub.MANAGER_TAB, why, updated=True)
        self.assertEqual(self.report([stale]), (["manager.hub-gone"], []))
        self.assertIn("updated under it", attention.load(self.queue, "manager.hub-gone")[0]["title"])
        self.assertEqual(self.report([]), ([], ["manager.hub-gone"]))

    def test_an_initiative_manager_updated_under_it_is_told_once_and_the_owner_never(self):
        self.assertEqual(self.report([self.updated()]), ([], []))
        self.assertEqual(attention.items(self.queue), [])
        (msg,) = self.mail("t2")
        self.assertEqual((msg["from"], msg["to"], msg["kind"]), ("hub", "t2", "task"))
        self.assertIn("restart yourself at a quiet moment", msg["title"])
        self.assertIn("`cos restart shop manager`", msg["body"])
        for minutes in (1, 30, 600):  # the keeper runs every minute: no repeat, and never the owner
            self.assertEqual(self.report([self.updated()], NOW + datetime.timedelta(minutes=minutes)), ([], []))
        self.assertEqual(len(self.mail("t2")), 1)
        self.assertEqual(attention.items(self.queue), [])

    def test_it_is_asked_to_restart_for_an_update_at_most_once_a_day(self):
        self.report([self.updated()])
        for hours in (1, 5, 23):  # it restarts each time, and the framework is updated again
            self.report([], NOW + datetime.timedelta(hours=hours))
            self.report([self.updated()], NOW + datetime.timedelta(hours=hours, minutes=10))
        self.assertEqual(len(self.mail("t2")), 1)
        gone = hub_gone.Gone("shop", "t2", "shop", "manager", "its hub, pid 202, has ended")
        self.report([gone], NOW + datetime.timedelta(hours=23, minutes=20))  # a gone hub is told all the same
        self.assertEqual(len(self.mail("t2")), 2)
        self.report([], NOW + datetime.timedelta(hours=23, minutes=30))
        self.report([self.updated()], NOW + datetime.timedelta(hours=25))
        self.assertEqual(len(self.mail("t2")), 3)

    def signals(self) -> list[dict]:
        return [json.loads(p.read_text()) for p in (self.home / ".signals/inbox").glob("*.json")]

    def test_one_that_does_not_restart_is_asked_twice_then_the_manager_is_told_once(self):
        for hours, asked, told in ((0, 1, 0), (23, 1, 0), (25, 2, 0), (48, 2, 0), (50, 2, 1), (200, 2, 1)):
            with self.subTest(hours):
                self.report([self.updated()], NOW + datetime.timedelta(hours=hours))
                self.assertEqual((len(self.mail("t2")), len(self.signals())), (asked, told))
        (signal,) = self.signals()
        self.assertEqual((signal["kind"], signal["tag"]), ("hub_outdated", "shop"))
        self.assertIn("still runs older hub code (t2): asked twice", signal["text"])
        self.report([], NOW + datetime.timedelta(hours=201))  # it restarts; a later update is asked for anew
        self.report([self.updated()], NOW + datetime.timedelta(hours=230))
        self.assertEqual((len(self.mail("t2")), len(self.signals())), (3, 1))

    def test_a_clock_set_back_or_a_broken_entry_stops_nothing(self):
        self.report([self.updated()], NOW + datetime.timedelta(days=30))
        self.report([self.updated()])
        self.assertEqual(len(self.mail("t2")), 2)
        for broken in ('{"asked:shop": {}, "t2": 5}', '{"asked:shop": {"since": "soon"}}', '{"asked:shop": 1}'):
            with self.subTest(broken):
                (self.spool.root / hub_gone.TOLD).write_text(broken)
                before = len(self.mail("t2"))
                self.report([self.updated()])
                self.assertEqual(len(self.mail("t2")), before + 1)

    def test_a_request_of_an_older_release_counts_as_the_first(self):
        old = {"key": "t2:updated:0123456789abcdef", "initiative": "shop", "since": NOW.isoformat()}
        self.spool.root.mkdir(parents=True)
        (self.spool.root / hub_gone.TOLD).write_text(json.dumps({"t2": old}))
        self.report([self.updated()], NOW + datetime.timedelta(hours=23))
        self.assertEqual(self.mail("t2"), [])
        self.report([self.updated()], NOW + datetime.timedelta(hours=25))
        self.assertEqual(len(self.mail("t2")), 1)

    def test_an_initiative_manager_whose_hub_is_gone_is_told_first_then_the_owner(self):
        self.herdr.labels["t2"] = {}
        gone = self.find()
        self.assertEqual(self.report(gone), ([], []))
        (msg,) = self.mail("t2")
        self.assertIn("your hub is gone", msg["title"])
        self.assertIn("`cos restart shop manager`", msg["body"])
        self.herdr.labels["t2"] = {"cos": "1", "cos.pid": "999"}  # a why that changes is the same outage
        self.assertEqual(self.report(self.find(), NOW + datetime.timedelta(minutes=4)), ([], []))
        later = NOW + hub_gone.ESCALATE
        self.assertEqual(self.report(gone, later), (["shop.hub-gone"], []))
        item, body = attention.load(self.queue, "shop.hub-gone")
        self.assertEqual(item["initiative"], "shop")
        self.assertIn("told to restart itself", body)
        self.assertEqual(len(self.mail("t2")), 1)
        self.herdr.labels["t2"] = {"cos": "1", "cos.pid": str(SHOP_PID)}
        self.assertEqual(self.report(self.find(), later), ([], ["shop.hub-gone"]))

    def test_first_run_closes_the_items_the_old_code_raised_for_initiative_managers(self):
        self.raise_old_item(self.updated())  # still updated under it: its own work now
        self.assertEqual(self.report([self.updated()]), ([], ["shop.hub-gone"]))
        (closed_item,) = attention.closed_items(self.queue)
        self.assertIn("told to restart its own hub", closed_item["answer"]["note"])
        self.assertEqual(len(self.mail("t2")), 1)

    def test_first_run_closes_an_old_item_whose_hub_is_back(self):
        self.raise_old_item(self.updated())
        self.assertEqual(self.report([]), ([], ["shop.hub-gone"]))
        self.assertEqual(attention.closed_items(self.queue)[0]["answer"]["note"], "The hub is back.")

    def test_an_agents_own_item_under_the_key_is_left_alone(self):
        raiser = {"initiative": "shop", "role": attention.IM_ROLE, "raised_by": "t2"}
        attention.raise_item(
            self.queue,
            {"key": hub_gone.KEY, "kind": "question", "title": "mine", "about": "a", "decide": "b"},
            raiser,
            NOW,
        )
        self.assertEqual(self.report([]), ([], []))
        self.assertTrue(attention.path_of(self.queue, "shop.hub-gone").exists())


class HubCheckCommandTests(Fixture):
    def command(self, dry_run: bool = False) -> tuple:
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch.object(hub_check, "Herdr", return_value=self.herdr),
            mock.patch.object(hub_gone.hub, "pid_alive", self.alive.__contains__),
            mock.patch.object(hub_check.clock, "sleep"),
            mock.patch.object(hub_check, "spool", return_value=self.spool),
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
        self.assertEqual(self.command()[:2], (0, "closed manager.hub-gone in Attention\n"))

    def test_an_initiative_manager_is_told_and_says_so(self):
        self.herdr.labels["t2"] = {}
        code, out, _ = self.command()
        self.assertEqual(code, 1)
        self.assertIn("told shop (t2) to restart itself", out)
        self.assertEqual(attention.items(self.queue), [])

    def test_herdr_failing_checks_and_closes_nothing(self):
        self.herdr.snapshot = mock.Mock(side_effect=HerdrError("down"))
        code, _, err = self.command()
        self.assertEqual(code, 2)
        self.assertIn("no hub checked", err)


if __name__ == "__main__":
    unittest.main()
