"""Exercise the stop handoff and cleanup against Herdr and clock stand-ins."""

from __future__ import annotations

import io
import json
import sys
from argparse import Namespace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import hub
import winddown
from herdr import HerdrError
from test_cos_mcp import Base, cos_mcp


class WindDown(Base):
    def setUp(self):
        super().setUp()
        self.out = io.StringIO()
        self.cos = cos_mcp.cos_cli.Cos(
            self.home,
            herdr=self.herdr,
            out=self.out,
            sleep=self.sleep,
            clock=self.clock,
        )
        self.manager = self.home / "manager.toml"
        self.options = winddown.Options()
        self.force = False
        self.steps = {}
        self.stop_order = []
        stop_part = self.cos.stop_part

        def record(ini, part, force):
            self.stop_order.append(part.name)
            return stop_part(ini, part, force)

        self.cos.stop_part = record

    def enable(self, seconds=6):
        self.manager.write_text(f'[cos]\nstop = "wind-down"\nstop_timeout = {seconds}\n', encoding="utf-8")

    def sleep(self, seconds):
        self.clock.sleep(seconds)
        if step := self.steps.pop(self.clock(), None):
            step()

    def run_inputs(self):
        return winddown.Run(self.options, self.force, lambda: self.spool, lambda: self.t[0])

    def stop(self, words=None):
        return winddown.stop(self.cos, "shop", words if words is not None else ["manager", "web"], self.run_inputs())

    def ready(self):
        (task,) = self.queued("t2")
        msg = json.loads(task.read_text(encoding="utf-8"))
        self.assertEqual((msg["kind"], msg["to"], msg["file"]), ("task", "t2", ""))
        self.assertIn("## Now", msg["body"])
        self.assertIn("ready_to_stop(note) last", msg["body"])
        folder = self.spool.root / "winddown" / "shop"
        with self.assertRaisesRegex(ValueError, "already in progress"), winddown._request(folder, "t3", 5):
            self.fail("a second request was started")
        with self.assertRaisesRegex(ValueError, "no active"):
            winddown.acknowledge(folder, winddown.Ready("shop", "wrong", self.t[0], "t3"), self.clock)
        record = winddown.Ready("shop", "Pick up after review", self.t[0], "t2")
        self.assertIn("End your turn", self.hub(self.shop, "t2").call("ready_to_stop", {"note": record.note}))
        with self.assertRaisesRegex(ValueError, "already acknowledged"):
            winddown.acknowledge(folder, record, self.clock)
        self.assertEqual(json.loads((folder / "active" / "ready").read_text(encoding="utf-8")), record._asdict())
        self.assertEqual(self.stop_order, [])

    def test_default_keeps_other_tabs(self):
        self.assertEqual(winddown.settings(self.manager), (False, 600))
        self.assertEqual(self.cos.stop("shop", ["manager", "web"]), 0)
        self.assertEqual(self.stop_order, ["web", "manager"])
        self.assertEqual(self.herdr.tabs("shop"), ["review"])
        self.assertFalse(self.queued("t2"))

    def test_settings_timeout_and_screen(self):
        self.enable(3)
        self.herdr.screens["t2"] = "keep going\nwait here\n"
        self.assertEqual(self.stop(), 1)
        self.assertEqual(self.clock(), 3)
        self.assertIn("wait here", self.out.getvalue())
        self.assertFalse(self.herdr.calls)
        self.assertFalse(self.stop_order)
        self.assertFalse(self.queued("t2"))
        with self.assertRaisesRegex(ValueError, "no active"):
            winddown.acknowledge(
                self.spool.root / "winddown" / "shop",
                winddown.Ready("shop", "late", self.t[0], "t2"),
                self.clock,
            )

    def test_override_covers_wait_for_quiet(self):
        self.enable()
        self.options = winddown.Options(timeout=2)
        self.herdr.working.add("im")
        self.steps[1] = self.ready
        with mock.patch.object(self.herdr, "read", side_effect=HerdrError("terminal ended")):
            self.assertEqual(self.stop(), 1)
        self.assertEqual(self.clock(), 2)
        self.assertIn("terminal ended", self.out.getvalue())
        self.assertEqual(self.stop_order, [])

    def test_ready_sweeps_owned_spaces_and_leaves_protected_tabs(self):
        self.enable()
        self.herdr.working.update({"im", "review"})
        self.herdr.add_space("scratch", "run", "discuss", folder=str(self.folder))
        self.herdr.add_space("worktree", "review", "build", folder=str(self.home / "tree"))
        (self.home / "tree").mkdir()
        self.herdr.spaces[0]["folder"] = str(self.folder)  # the portfolio space is never eligible
        self.herdr.spaces[2]["folder"] = str(self.folder)  # another initiative's configured space wins
        self.herdr.labels["t8"] = {"attention.tab": "elsewhere"}
        self.steps[1] = self.ready
        self.steps[3] = lambda: self.herdr.working.remove("im")
        info = (self.folder / ".git", self.folder)

        def git(path):
            return info if path == self.folder else (info[0], path)

        with mock.patch.object(hub, "Folders", side_effect=lambda roots, *args: self.folders(roots, git)):
            self.assertEqual(self.stop(), 0)
        self.assertEqual(self.clock(), 4)
        self.assertEqual(self.stop_order, ["web", "manager"])
        self.assertEqual(self.herdr.tabs("shop"), ["review"])
        self.assertEqual(self.herdr.tabs("scratch"), ["discuss"])
        self.assertEqual(self.herdr.tabs("worktree"), ["review"])
        self.assertEqual(self.herdr.tabs("blog"), ["draft"])
        self.assertEqual(self.herdr.tabs(hub.MANAGER_SPACE), ["manager"])
        self.assertIn("worktree / review: left a working tab", self.out.getvalue())
        self.assertIn("Pick up after review", self.out.getvalue())

    def test_a_turn_that_ended_unseen_counts_as_quiet(self):
        # Herdr says "done" for an initiative manager whose tab nobody is looking at.
        self.enable()
        self.herdr.statuses["t2"] = "done"
        self.steps[1] = self.ready
        self.assertEqual(self.stop(), 0)
        self.assertIn("shop: ready to stop: Pick up after review", self.out.getvalue())
        self.assertEqual(self.stop_order, ["web", "manager"])

    folders = staticmethod(hub.Folders)

    def test_closes_an_empty_configured_space_by_id(self):
        self.enable()
        self.herdr.spaces[1]["tabs"] = []
        self.options = winddown.Options(now=True, close_space=True)
        self.assertEqual(self.stop(), 0)
        self.assertEqual(self.herdr.calls, [("space.close", {"id": "sp-shop", "confirmed": True})])

    def test_now_only_sweeps_configured_space_when_requested(self):
        self.enable()
        self.herdr.add_space("scratch", "run", folder=str(self.folder))
        self.options = winddown.Options(now=True)
        self.assertEqual(self.stop(["web"]), 0)
        self.assertEqual(self.herdr.tabs("shop"), ["im", "review"])
        self.options = winddown.Options(now=True, close_space=True)
        self.force = True
        self.herdr.working.add("review")
        self.assertEqual(self.stop(["web"]), 0)
        self.assertEqual(self.herdr.tabs("shop"), ["im"])
        self.assertEqual(self.herdr.tabs("scratch"), ["run"])
        self.assertEqual(self.clock(), 0)

    def test_stop_not_selecting_manager_stays_immediate(self):
        self.enable()
        self.assertEqual(self.stop(["web"]), 0)
        self.assertEqual(self.herdr.tabs("shop"), ["im", "review"])
        self.assertEqual(self.clock(), 0)

    def test_configured_foreign_space_is_not_closed(self):
        self.enable()
        self.options = winddown.Options(now=True, close_space=True)
        (self.shop / "initiative.toml").write_text('space = "blog"\n[parts]\nweb = "npm start"\n', encoding="utf-8")
        self.assertEqual(self.stop(["web"]), 1)
        self.assertFalse(self.herdr.calls)

    def test_detached_report_is_one_spool_message(self):
        self.enable(1)
        args = Namespace(initiative="shop", words=["manager"], report_to="t1")
        self.assertEqual(winddown.from_cli(self.cos, args, self.run_inputs()), 1)
        (report,) = self.queued("t1")
        data = json.loads(report.read_text(encoding="utf-8"))
        self.assertEqual(data["kind"], "report")
        self.assertIn("stopped nothing", data["body"])

    def test_cli_dispatches_flags(self):
        self.enable()
        with mock.patch.multiple(cos_mcp.cos_cli, HOME=self.home, Herdr=lambda at: self.herdr):
            self.assertEqual(cos_mcp.cos_cli.main(["stop", "shop", "manager", "--now", "--close-space"]), 0)
        self.assertEqual(self.herdr.tabs("shop"), ["web"])
