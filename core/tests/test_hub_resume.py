"""Close and resume workers through the hub and the stand-in for Herdr."""

from __future__ import annotations

import re
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import agent_record
import attention
import harness
from herdr import HerdrError
from overview import overview
from test_cos_mcp import Base, cos_mcp, hub

SESSION = "12345678-1234-1234-1234-123456789abc"
OTHER = "12345678-1234-1234-1234-123456789def"


class ResumeTests(Base):
    def setUp(self):
        super().setUp()
        account = Path(self.tmp.name) / "account"
        account.mkdir()
        env = patch.dict("os.environ", {"HOME": str(account)})
        env.start()
        self.addCleanup(env.stop)
        self.account = account
        self.config = self.shop / "initiative.toml"
        self.session = self.hub(self.shop, "t2")

    def _worker(self, app):
        self.herdr.labels["t3"] = {
            "cos": "1",
            "cos.role": hub.AGENT,
            "cos.session": SESSION,
            "cos.opened_by": "t2",
        }
        self.herdr.cwd["t3"] = str(self.folder)
        snapshot = self.herdr.snapshot

        def with_agent():
            snap = snapshot()
            if "t3" in snap.live:
                snap.live["t3"]["agent"] = app
            for tab in snap.space("shop")["tabs"]:
                if harness.wrapped(tab.get("argv") or []):
                    snap.live[tab["terminals"][0]["terminal"]]["agent"] = "pi"
            return snap

        changed = patch.object(self.herdr, "snapshot", side_effect=with_agent)
        changed.start()
        self.addCleanup(changed.stop)

    def _conversation(self, app):
        key = str(self.folder).replace("/", "-")
        if app == "pi":
            path = self.account / ".pi" / "agent" / "sessions" / f"-{key}--" / f"shop_{SESSION}.jsonl"
        else:
            key = re.sub(r"[^a-zA-Z0-9-]", "-", str(self.folder))
            path = self.account / ".claude" / "projects" / key / f"{SESSION}.jsonl"
        path.parent.mkdir(parents=True)
        path.touch()
        return path

    def _pi_defaults(self):
        (self.home / "manager.toml").write_text('[pi]\nmodel_agent = "shop/review"\n', encoding="utf-8")

    def _round_trip(self, app, selected):
        self._worker(app)
        self._conversation(app)
        old = self.tab_id("review")
        do = self.herdr.do

        def close_erases_labels(command, args):
            result = do(command, args)
            if command == "tab.close":
                del self.herdr.labels["t3"]
            return result

        with patch.object(self.herdr, "do", side_effect=close_erases_labels):
            self.assertEqual(self.session.close_agent("t3").splitlines()[1], f"session id: {SESSION}")
        record = agent_record.load(self.home, SESSION)
        self.assertEqual(
            record,
            {
                "session": SESSION,
                "harness": app,
                "initiative": "shop",
                "role": hub.AGENT,
                "tab": "review",
                "space": "shop",
                "folder": str(self.folder),
                "opened_by": "t2",
                "tab_id": old,
                "position": 2,
                "closed_at": self.t[0],
            },
        )
        expected, folder = attention.resume_argv(
            self.home,
            dict(record, hub_home=str(self.home)),
            harness_override=selected,
        )
        with patch("claude_worker.without_hub", return_value="\nIt probably has no hub"):
            result = self.session.call(
                "open_agent", {"initiative": "shop", "tab": "review", "resume": SESSION, "harness": selected}
            )
        self.assertIn(f"Resumed session: {SESSION}", result)
        self.assertEqual("probably has no hub" in result, selected == "claude")
        _, opened = next((command, args) for command, args in self.herdr.calls if command == "tab.new")
        self.assertEqual(opened["argv"], expected)
        self.assertEqual(opened["folder"], str(folder))
        self.assertNotIn("task", opened)
        self.assertEqual(self.herdr.sent, [])
        self.assertEqual(self.herdr.tabs("shop"), ["im", "review", "web"])

    def test_claude_hub_round_trip(self):
        self._round_trip("claude-code", "claude")

    def test_pi_hub_round_trip(self):
        self._pi_defaults()
        self._round_trip("pi", "pi")

    def test_refusals_do_not_open_any_tab(self):
        self._pi_defaults()
        self._worker("claude-code")
        path = self._conversation("claude-code")
        self.session.close_agent("t3")
        manager = self.hub(self.home, "t1")
        blog = self.home / "initiatives" / "blog" / "initiative.toml"
        blog.write_text('launcher = "sh -l"\n[parts]\nweb = "true"\n', encoding="utf-8")
        for ini, message, options in (
            ("shop", "exactly one", {}),
            ("shop", "exactly one", {"task": "Read the brief", "resume": SESSION}),
            ("shop", "UUID", {"resume": "../shop"}),
            ("shop", "no closed agent record", {"resume": OTHER}),
            ("blog", "does not belong", {"resume": SESSION}),
            ("shop", "does not match", {"resume": SESSION, "harness": "pi"}),
            ("shop", "recorded folder", {"resume": SESSION, "folder": str(self.shop)}),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(cos_mcp.Refused, message):
                manager.open_agent(ini, "review", **options)
        with self.assertRaisesRegex(cos_mcp.Refused, "own initiative only"):
            self.session.open_agent("blog", "review", resume=SESSION)
        path.unlink()
        with self.assertRaisesRegex(cos_mcp.Refused, "conversation was not found"):
            self.session.open_agent("shop", "review", resume=SESSION)
        self.assertEqual([command for command, _ in self.herdr.calls], ["tab.close"])

    def test_refuses_launcher_and_live_copy_even_without_registry_role(self):
        self._worker("claude-code")
        self._conversation("claude-code")
        self.session.close_agent("t3")
        initial = self.config.read_text(encoding="utf-8")
        self.config.write_text(initial + 'worker = { tab = "worker", resume = false }\n', encoding="utf-8")
        with self.assertRaisesRegex(cos_mcp.Refused, "resume = false on parts.worker"):
            self.session.open_agent("shop", "review", resume=SESSION)
        self.config.write_text(initial, encoding="utf-8")
        self.herdr.labels["t5"] = {"cos.session": SESSION}
        with self.assertRaisesRegex(cos_mcp.Refused, "already running"):
            self.session.open_agent("shop", "review", resume=SESSION)
        self.assertEqual([command for command, _ in self.herdr.calls], ["tab.close"])

    def test_polls_for_old_tab_even_when_reopening_under_a_different_name(self):
        self._worker("claude-code")
        self._conversation("claude-code")
        old = self.tab_id("review")
        close = self.herdr.do
        with patch.object(self.herdr, "do", side_effect=lambda *_: self.herdr.dead.add(old)):
            self.session.close_agent("t3")
        with self.assertRaisesRegex(cos_mcp.Refused, "old tab is still closing"):
            self.session.open_agent("shop", "follow-up", resume=SESSION)
        self.assertEqual(self.clock.t, cos_mcp.cos_cli.TAB_TIMEOUT)

        def settle(seconds):
            self.clock.sleep(seconds)
            close("tab.close", {"id": old, "confirmed": True})

        self.session.sleep = settle
        self.herdr.screens["t7"] = "Loading development channels"
        self.session.open_agent("shop", "follow-up", resume=SESSION)
        self.assertEqual([command for command, _ in self.herdr.calls], ["tab.close", "tab.new", "tab.move"])

    def test_shell_left_by_launcher_is_not_a_resumed_session(self):
        self._worker("claude-code")
        self._conversation("claude-code")
        self.session.close_agent("t3")
        self.herdr.shell.add("tb7")
        with self.assertRaisesRegex(cos_mcp.Refused, "did not come back on its conversation"):
            self.session.open_agent("shop", "review", resume=SESSION)
        self.assertNotIn("tab.move", [command for command, _ in self.herdr.calls])

    def test_close_does_not_record_a_shared_busy_or_failed_tab(self):
        self._worker("claude-code")
        self.herdr.statuses["t3"] = "blocked"
        with self.assertRaisesRegex(cos_mcp.Refused, "not idle"):
            self.session.close_agent("t3")
        review = self.herdr.spaces[1]["tabs"][1]
        review["terminals"].append({"terminal": "other"})
        with self.assertRaisesRegex(cos_mcp.Refused, "alone in its tab"):
            self.session.close_agent("t3", force=True)
        review["terminals"].pop()
        with (
            patch.object(self.herdr, "do", side_effect=HerdrError("could not close")),
            self.assertRaisesRegex(cos_mcp.Refused, "could not close"),
        ):
            self.session.close_agent("t3", force=True)
        with self.assertRaisesRegex(ValueError, "no closed agent record"):
            agent_record.load(self.home, SESSION)
        self.assertEqual(self.herdr.calls, [])

    def test_close_records_a_turn_that_finished_unseen(self):
        # Herdr says "done" for a finished turn nobody has looked at yet; it is at rest, not busy.
        self._worker("claude-code")
        self.herdr.statuses["t3"] = "done"
        self.assertIn("closed t3", self.session.close_agent("t3"))
        self.assertEqual(agent_record.load(self.home, SESSION)["session"], SESSION)

    def test_status_reports_only_the_named_initiatives_sessions_after_parts(self):
        self._worker("claude-code")
        self.herdr.labels["t5"] = {"cos": "1", "cos.session": OTHER}
        status = self.session.call("status", {})
        self.assertIn(f"  review: session id: {SESSION}", status)
        self.assertLess(status.index("  web:"), status.index("  review:"))
        self.assertNotIn(OTHER, status)
        self.assertNotIn(SESSION, self.hub(self.home, "t1").status())

    def test_list_agents_shows_only_visible_session_ids(self):
        self._worker("claude-code")
        self.herdr.labels["t5"] = {"cos": "1", "cos.session": OTHER}
        output = self.session.list_agents()
        self.assertIn("t3  agent of shop", output)
        self.assertIn(f"session id: {SESSION}", output)
        self.assertNotIn(OTHER, output)

    def test_overview_does_not_add_sessions_to_the_portfolio_summary(self):
        result = overview("shop", {"web": "command"}, [], {}, sessions=[("review", SESSION)])
        self.assertEqual(result.lines(detailed=False), ["shop · 0/1 running (1 unknown) · ok"])
        self.assertEqual(
            result.lines(detailed=True)[1:],
            ["  web: unknown (command, not checked)", f"  review: session id: {SESSION}"],
        )
