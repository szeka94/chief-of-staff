"""notify_when: waits checked by the session's own hub, one message on its queue when they settle.
GitHub, Herdr and cos are stand-ins: nothing real is polled."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import callbacks
import hub
from hubtools import callbacks_tool
from hubtools.base import Refused
from test_cos_mcp import Base


def rollup(*checks: dict, state: str = "OPEN") -> str:
    return json.dumps({"state": state, "statusCheckRollup": list(checks)})


class Outcome(unittest.TestCase):
    def test_pending_until_every_check_completes(self) -> None:
        self.assertIsNone(callbacks.checks_outcome(rollup()))
        self.assertIsNone(
            callbacks.checks_outcome(
                rollup(
                    {"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"},
                    {"name": "lint", "status": "IN_PROGRESS", "conclusion": ""},
                )
            )
        )
        self.assertIsNone(callbacks.checks_outcome(rollup({"context": "ci/legacy", "state": "PENDING"})))

    def test_summary_names_the_failures(self) -> None:
        text = callbacks.checks_outcome(
            rollup(
                {"name": "test", "status": "COMPLETED", "conclusion": "FAILURE"},
                {"name": "lint", "status": "COMPLETED", "conclusion": "SUCCESS"},
                {"context": "deploy", "state": "SUCCESS"},
            )
        )
        self.assertEqual(text, "Its checks finished: 2 passed, 1 failed. Failed: test (failure).")

    def test_merged_or_closed_settles(self) -> None:
        self.assertEqual(callbacks.checks_outcome(rollup(state="MERGED")), "The pull request is merged.")

    def test_pr_targets(self) -> None:
        self.assertEqual(callbacks.pr_target("acme/shop#12"), ("acme/shop", "12"))
        self.assertEqual(callbacks.pr_target("https://github.com/acme/shop/pull/12"), ("acme/shop", "12"))
        with self.assertRaisesRegex(ValueError, "owner/repo#12"):
            callbacks.pr_target("#12")


class WaitsTests(unittest.TestCase):
    def test_retry_then_settle_then_timeout(self) -> None:
        waits = callbacks.Waits()
        waits.add("agent_idle", "t5", "review its PR", now=0, minutes=1)
        answers: list[str | None] = [None, "Agent t5 is idle."]
        live = {"agent_idle": lambda target: answers.pop(0)}
        self.assertEqual(callbacks.run_pass(waits, live, 0), [])
        self.assertEqual(callbacks.run_pass(waits, live, 1), [])  # not due again for 5 s
        self.assertEqual(
            callbacks.run_pass(waits, live, 5),
            [("agent_idle t5", "Agent t5 is idle.\n\nYou asked to be told, then: review its PR")],
        )
        self.assertEqual(waits.listing(5), [])
        waits.add("agent_idle", "t6", "", now=0, minutes=1)
        ((title, _),) = callbacks.run_pass(waits, {"agent_idle": lambda target: None}, 61)
        self.assertEqual(title, "gave up waiting: agent_idle t6")

    def test_three_failed_checks_stop_the_wait(self) -> None:
        waits = callbacks.Waits()
        waits.add("checks_done", "acme/shop#1", "", now=0, minutes=60)

        def broken(target: str) -> str | None:
            raise RuntimeError("gh: not logged in")

        self.assertEqual(callbacks.run_pass(waits, {"checks_done": broken}, 0), [])
        self.assertEqual(callbacks.run_pass(waits, {"checks_done": broken}, 60), [])
        ((title, body),) = callbacks.run_pass(waits, {"checks_done": broken}, 120)
        self.assertEqual(title, "stopped waiting: checks_done acme/shop#1")
        self.assertIn("gh: not logged in", body)

    def test_duplicates_and_limits(self) -> None:
        waits = callbacks.Waits()
        waits.add("agent_idle", "t5", "", now=0, minutes=1)
        with self.assertRaisesRegex(ValueError, "already waiting"):
            waits.add("agent_idle", "t5", "", now=0, minutes=1)
        for n in range(callbacks.MAX_WAITS - 1):
            waits.add("agent_idle", f"x{n}", "", now=0, minutes=1)
        with self.assertRaisesRegex(ValueError, "waits are open"):
            waits.add("agent_idle", "one-more", "", now=0, minutes=1)


class HubWaits(Base):
    def setUp(self) -> None:
        super().setUp()
        env = patch.dict("os.environ", {"HOME": str(self.home)})
        env.start()
        self.addCleanup(env.stop)

    def delivered(self, me: str) -> list[dict]:
        return [json.loads(p.read_text(encoding="utf-8")) for p in self.queued(me)]

    def test_only_the_managers_have_it(self) -> None:
        names = {t["name"] for t in self.hub(self.shop, "t3", agent=True, opened_by="t2").tools()}
        self.assertNotIn("notify_when", names)
        self.assertIn("notify_when", {t["name"] for t in self.hub(self.shop, "t2").tools()})

    def test_agent_idle_is_delivered_as_a_hub_message(self) -> None:
        im = self.hub(self.shop, "t2")
        review = self.term("shop", "review")["terminal"]
        self.herdr.working.add("review")
        out = im.call("notify_when", {"when": "agent_idle", "target": review, "note": "merge it"})
        self.assertIn("waiting (w1): agent_idle", out)
        self.assertIn("w1: agent_idle", im.call("notify_when", {}))
        self.assertEqual(callbacks_tool.run_pass(im), 0)
        self.herdr.working.discard("review")
        self.t[0] += 10
        self.assertEqual(callbacks_tool.run_pass(im), 1)
        (msg,) = self.delivered("t2")
        self.assertEqual((msg["from"], msg["kind"], msg["title"]), ("hub", "callback", f"agent_idle {review}"))
        self.assertIn("is idle", msg["body"])
        self.assertIn("merge it", msg["body"])
        self.assertEqual(im.call("notify_when", {}), "no open waits")

    def test_targets_are_checked_before_registering(self) -> None:
        im = self.hub(self.shop, "t2")
        with self.assertRaisesRegex(Refused, "no agent 't5' you may message"):
            im.call("notify_when", {"when": "agent_idle", "target": "t5"})
        with self.assertRaisesRegex(Refused, "its own initiative only"):
            im.call("notify_when", {"when": "stack_running", "target": "blog"})
        with self.assertRaisesRegex(Refused, "owner/repo#12"):
            im.call("notify_when", {"when": "checks_done", "target": "12"})
        with self.assertRaisesRegex(Refused, "minutes"):
            im.call("notify_when", {"when": "checks_done", "target": "acme/shop#1", "minutes": 0})
        with self.assertRaisesRegex(Refused, "when: one of"):
            im.call("notify_when", {"when": "sometime"})

    def test_checks_done_through_gh(self) -> None:
        im = self.hub(self.shop, "t2")
        im.call("notify_when", {"when": "checks_done", "target": "https://github.com/acme/shop/pull/7"})
        calls: list[list[str]] = []
        views = [
            rollup({"name": "test", "status": "QUEUED"}),
            rollup({"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}),
        ]

        def gh(argv: list[str]) -> str:
            calls.append(argv)
            return views.pop(0)

        with patch.object(callbacks_tool, "run_gh", gh):
            self.assertEqual(callbacks_tool.run_pass(im), 0)
            self.t[0] += 60
            self.assertEqual(callbacks_tool.run_pass(im), 1)
        self.assertEqual(calls[0], ["pr", "view", "7", "--repo", "acme/shop", "--json", "state,statusCheckRollup"])
        self.assertIn("1 passed, 0 failed", self.delivered("t2")[0]["body"])

    def test_stack_running_waits_for_the_default_profile(self) -> None:
        (self.shop / "initiative.toml").write_text(
            f'folder = "{self.folder}"\nlauncher = "sh -l"\n[parts]\nmanager = {{ tab = "im" }}\n'
            'web = "npm start"\nworker = "npm run worker"\n[profiles]\ndefault = ["web", "worker"]\n',
            encoding="utf-8",
        )
        im = self.hub(self.shop, "t2")
        im.call("notify_when", {"when": "stack_running", "target": "shop"})
        self.assertEqual(callbacks_tool.run_pass(im), 0)  # worker has no tab yet
        self.herdr.add_space("shop-extra")
        next(s for s in self.herdr.spaces if s["name"] == "shop")["tabs"].append(self.herdr._tab("worker"))
        self.t[0] += 15
        self.assertEqual(callbacks_tool.run_pass(im), 1)
        self.assertEqual(self.delivered("t2")[0]["body"], "shop's parts run: web, worker.")

    def test_cancel(self) -> None:
        im = self.hub(self.shop, "t2")
        im.call("notify_when", {"when": "checks_done", "target": "acme/shop#1"})
        self.assertEqual(im.call("notify_when", {"cancel": "w1"}), "cancelled w1 (checks_done acme/shop#1)")
        with self.assertRaisesRegex(Refused, "no open wait"):
            im.call("notify_when", {"cancel": "w1"})

    def test_waits_outlive_the_hub_in_the_same_terminal(self) -> None:
        im = self.hub(self.shop, "t2")
        im.call("notify_when", {"when": "checks_done", "target": "acme/shop#1", "note": "merge it"})
        im.call("notify_when", {"when": "checks_done", "target": "acme/shop#2"})
        im.call("notify_when", {"cancel": "w2"})
        again = self.hub(self.shop, "t2")
        self.assertEqual(again.call("notify_when", {}), "w1: checks_done acme/shop#1 · gives up in 60 min")
        out = again.call("notify_when", {"when": "checks_done", "target": "acme/shop#3"})
        self.assertIn("(w2)", out)  # numbering carries on
        with patch.object(callbacks_tool, "run_gh", lambda argv: rollup(state="MERGED")):
            self.assertEqual(callbacks_tool.run_pass(again), 2)
        self.assertIn("merge it", self.delivered("t2")[0]["body"])
        self.assertEqual(self.hub(self.shop, "t2").call("notify_when", {}), "no open waits")
        self.assertEqual(self.hub(self.shop, "t3").call("notify_when", {}), "no open waits")

    def test_waits_survive_cos_restart_into_a_new_terminal(self) -> None:
        """`cos restart` closes the manager's tab and opens it again: a new terminal, a new hub
        (its own pid and registration). The closed terminal's waits are handed over and fire."""
        im = self.hub(self.shop, "t2")
        im.register()
        review = self.term("shop", "review")["terminal"]
        self.herdr.working.add("review")
        im.call("notify_when", {"when": "agent_idle", "target": review, "note": "merge it"})
        im.call("notify_when", {"when": "checks_done", "target": "acme/shop#1"})
        waits = self.spool.root / "waits"
        moved = callbacks.hand_over(waits, "t2", hub.INITIATIVE_MANAGER, self.shop)  # what the restart does
        self.assertEqual(moved, 2)
        self.assertFalse((waits / "t2").exists())
        im.unregister()       # the restart closed its tab: the old hub ended (a live one refuses t9)
        with patch("os.getpid", return_value=im.pid + 1):
            again = self.hub(self.shop, "t9")
        again.register()
        self.assertNotEqual((again.me, again.pid), (im.me, im.pid))
        self.assertEqual(again.call("notify_when", {}),
                         f"w1: agent_idle {review} · gives up in 60 min\n"
                         "w2: checks_done acme/shop#1 · gives up in 60 min")
        self.assertIn("(w3)", again.call("notify_when", {"when": "checks_done", "target": "acme/shop#3"}))
        self.herdr.working.discard("review")
        self.t[0] += 10
        with patch.object(callbacks_tool, "run_gh", lambda argv: rollup({"name": "t", "status": "QUEUED"})):
            self.assertEqual(callbacks_tool.run_pass(again), 1)
        (msg,) = self.delivered("t9")
        self.assertEqual(msg["title"], f"agent_idle {review}")
        self.assertIn("merge it", msg["body"])
        self.assertEqual(self.delivered("t2"), [])

    def test_only_the_same_manager_takes_handed_waits(self) -> None:
        im = self.hub(self.shop, "t2")
        im.call("notify_when", {"when": "checks_done", "target": "acme/shop#1"})
        callbacks.hand_over(self.spool.root / "waits", "t2", hub.INITIATIVE_MANAGER, self.shop)
        worker = self.hub(self.shop, "t3", agent=True, opened_by="t9")  # an agent of the same home
        worker.register()
        self.assertEqual(worker.waits.listing(0), [])
        fresh = self.hub(self.shop, "t9")
        fresh.register()
        self.assertEqual(fresh.call("notify_when", {}), "w1: checks_done acme/shop#1 · gives up in 60 min")
        nothing_left = self.hub(self.shop, "t8")
        nothing_left.register()
        self.assertEqual(nothing_left.call("notify_when", {}), "no open waits")


class HandOver(unittest.TestCase):
    def test_merge_keeps_ids_and_skips_the_same_condition(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "waits"
            old = callbacks.Waits.kept(folder / "t1")
            old.add("agent_idle", "t5", "", now=0, minutes=1)
            old.add("agent_idle", "t6", "", now=0, minutes=1)
            old.cancel("w1")
            home = Path(tmp) / "home"
            self.assertEqual(callbacks.hand_over(folder, "t1", "initiative-manager", home), 1)
            self.assertEqual(callbacks.hand_over(folder, "t1", "initiative-manager", home), 0)  # nothing left
            self.assertEqual(callbacks.hand_over(folder, "../t1", "initiative-manager", home), 0)
            new = callbacks.Waits.kept(folder / "t2")
            new.add("agent_idle", "t7", "", now=0, minutes=1)  # w1 here already
            new.add("agent_idle", "t6", "", now=0, minutes=1)  # the same condition as the handed w2
            other = callbacks.handoff_path(folder, "manager", home)
            self.assertEqual(new.adopt(other), 0)               # another role's place: nothing
            self.assertEqual(new.adopt(callbacks.handoff_path(folder, "initiative-manager", home)), 0)
            self.assertEqual(sorted(new.waits), ["w1", "w2"])
            self.assertFalse(callbacks.handoff_path(folder, "initiative-manager", home).exists())

    def test_a_clashing_id_is_renumbered(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "waits"
            callbacks.Waits.kept(folder / "t1").add("agent_idle", "t5", "", now=0, minutes=1)
            callbacks.hand_over(folder, "t1", "manager", Path(tmp))
            new = callbacks.Waits.kept(folder / "t2")
            new.add("agent_idle", "t7", "", now=0, minutes=1)
            self.assertEqual(new.adopt(callbacks.handoff_path(folder, "manager", Path(tmp))), 1)
            self.assertEqual(new.listing(0), ["w1: agent_idle t7 · gives up in 1 min",
                                              "w2: agent_idle t5 · gives up in 1 min"])
            self.assertEqual(callbacks.Waits.kept(folder / "t2").count, 2)


class KeptWaits(unittest.TestCase):
    def test_an_unreadable_file_is_no_waits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "waits" / "t1"
            path.parent.mkdir()
            path.write_text('[{"ident": 3}]', encoding="utf-8")
            self.assertEqual(callbacks.Waits.kept(path).waits, {})
            path.write_text("not json", encoding="utf-8")
            waits = callbacks.Waits.kept(path)
            waits.add("agent_idle", "t5", "", now=0, minutes=1)
            self.assertEqual(callbacks.Waits.kept(path).listing(0), ["w1: agent_idle t5 · gives up in 1 min"])
