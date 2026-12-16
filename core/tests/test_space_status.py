"""status's space section (core/lib/space_status.py): what runs where in an initiative's spaces,
read from a stand-in Herdr. Run: python3 -m pytest -q core/tests/test_space_status.py"""

from __future__ import annotations

import sys
import tempfile
import textwrap
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import attention
import hub
import initiative as ini_lib
import space_status
import views
from herdr import HerdrError
from test_cos import FakeHerdr

NOW = 1_800_000_000.0
SESSION = "0f3c9a2e-1b4d-4c6e-8f00-123456789abc"


class SpaceStatusTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.home, self.work = root / "home", root / "work" / "shop"
        self.work.mkdir(parents=True)
        (self.home / "initiatives" / "shop").mkdir(parents=True)
        (self.home / "initiatives" / "shop" / "initiative.toml").write_text(
            textwrap.dedent(f"""\
            folder = "{self.work}"
            [parts]
            manager = {{ tab = "im" }}
            web = "npm start"
            """),
            encoding="utf-8",
        )
        self.herdr = FakeHerdr()
        self.herdr.add_space(hub.MANAGER_SPACE, "manager")
        self.herdr.add_space("shop", "im", "web", "notes", folder=str(self.work))
        self.space = self.herdr.spaces[1]
        self.tab = {t["name"]: t for t in self.space["tabs"]}
        self.space["active"] = True
        self.tab["web"]["active"] = True
        for name in ("im",):
            self.tab[name]["argv"] = ["claude"]
        self.herdr.labels = {
            "t2": {"cos": "1", "cos.role": "initiative-manager", "cos.initiative": "shop", "cos.session": SESSION}
        }

    def ini(self) -> ini_lib.Initiative:
        return ini_lib.load(self.home, "shop")

    def read(self, **kw) -> list[str]:
        return space_status.read(self.herdr, self.home, self.ini(), now=lambda: NOW, **kw).lines

    def test_agents_say_their_role_status_how_long_and_session(self) -> None:
        self.herdr.since["t2"] = int((NOW - 240) * 1000)
        for status, said in (
            ("idle", "idle 4m"),
            ("done", "idle 4m"),
            ("working", "working 4m"),
            ("blocked", "needs you 4m"),
        ):
            with self.subTest(status=status):
                self.herdr.statuses["t2"] = status
                lines = self.read()
                self.assertEqual(
                    lines[:3],
                    [
                        "  space shop · on screen · tab web shown",
                        "    tab im",
                        f"      t2 claude-code · initiative manager · {said} · session {SESSION} · part manager",
                    ],
                )

    def test_a_worker_and_a_ticket_run_by_role(self) -> None:
        for name in ("pricing", "loop"):
            self.space["tabs"].append(self.herdr._tab(name, ["claude"]))
            self.space["tabs"][-1]["terminals"][0]["app"] = "claude-code"
        self.herdr.labels["t5"] = {"cos": "1", "cos.role": "agent", "cos.initiative": "shop", "cos.opened_by": "t2"}
        lines = self.read()
        self.assertIn("    tab pricing\n      t5 claude-code · worker, opened by t2 · idle", "\n".join(lines))
        self.assertIn("    tab loop\n      t6 claude-code · ticket run · idle", "\n".join(lines))

    def test_a_shell_says_its_folder_and_what_runs_in_front(self) -> None:
        self.herdr.cwd["t3"] = str(self.work)
        self.herdr.running["t3"] = "node"
        lines = self.read()
        self.assertIn(f"    tab web\n      t3 shell {self.work} · runs node · part web", "\n".join(lines))
        del self.herdr.running["t3"]
        self.assertIn(f"      t3 shell {self.work} · at prompt · part web", self.read())
        self.assertIn("      t3 shell ~/shop · at prompt · part web", self.read(user=self.work.parent))

    def test_mod_panes_say_what_they_show(self) -> None:
        notes = self.tab["notes"]
        notes["terminals"] = []
        self.herdr.mods[notes["id"]] = [
            {"mod": "doc", "props": {"path": "docs/plan.md"}},
            {"mod": "chat", "props": {}},
            {"mod": "attention", "props": {}},
            {"mod": "board", "props": {}},
        ]
        lines = self.read()
        self.assertEqual(
            lines[-5:],
            ["    tab notes", "      viewer: docs/plan.md", "      chat", "      Attention", "      mod board"],
        )

    def test_a_space_view_says_what_its_viewer_shows(self) -> None:
        views.show(attention.herdr_home(), "shop", "reports/q3.pdf", 0)
        with mock.patch.object(views, "shown_spaces", return_value=["shop"]):
            self.assertEqual(self.read()[1], "    viewer: reports/q3.pdf")
            views.close(attention.herdr_home(), "shop")
            self.assertEqual(self.read()[1], "    viewer: empty")

    def test_a_ticket_runs_space_is_listed_under_its_initiative(self) -> None:
        self.herdr.add_space("blog", "draft", folder=str(self.work.parent / "blog"))
        self.herdr.add_space("ticket 42", "1", folder=str(self.work / "wt" / "t42"))
        self.herdr.spaces[-1]["tabs"][0]["argv"] = ["claude"]
        self.herdr.spaces[-1]["tabs"][0]["terminals"][0]["app"] = "claude-code"
        lines = self.read()
        self.assertIn(f"  space ticket 42 ({self.work}/wt/t42) · not on screen", lines)
        self.assertIn("      t6 claude-code · ticket run · idle", lines)
        self.assertNotIn("blog", "\n".join(lines))
        self.assertLess(
            lines.index("  space shop · on screen · tab web shown"),
            lines.index(f"  space ticket 42 ({self.work}/wt/t42) · not on screen"),
        )

    def test_an_agent_moved_out_of_its_space_is_said_elsewhere(self) -> None:
        self.herdr.spaces[0]["tabs"].append(self.herdr._tab("review"))  # below an item in the manager's space
        moved = self.herdr.spaces[0]["tabs"][-1]
        moved["argv"] = ["claude"]
        self.herdr.labels[moved["terminals"][0]["terminal"]] = {
            "cos": "1",
            "cos.role": "agent",
            "cos.initiative": "shop",
        }
        self.assertEqual(
            self.read()[-1], f"  elsewhere: t5 claude-code · worker · idle · in {hub.MANAGER_SPACE} / review"
        )

    def test_sessions_come_from_the_same_read(self) -> None:
        got = space_status.read(self.herdr, self.home, self.ini(), now=lambda: NOW)
        self.assertEqual(got.sessions, [("im", SESSION)])

    def test_a_closed_space_says_so(self) -> None:
        self.herdr.spaces.remove(self.space)
        self.assertEqual(self.read(), ["  space shop: not open"])

    def test_herdr_down_or_slow_says_unknown(self) -> None:
        with mock.patch.object(self.herdr, "available", return_value=False):
            self.assertEqual(self.read(), ["  space: unknown (herdr-app and hc aren't on PATH)"])
        with mock.patch.object(self.herdr, "snapshot", side_effect=HerdrError("hc ls: no server")):
            self.assertEqual(self.read(), ["  space: unknown (Herdr: hc ls: no server)"])
        gate = threading.Event()
        self.addCleanup(gate.set)
        real = self.herdr.get

        def slow(address: str) -> dict:
            gate.wait(5)
            return real(address)

        with mock.patch.object(self.herdr, "get", side_effect=slow):
            started = time.monotonic()
            self.assertEqual(self.read(timeout=0.2), ["  space: unknown (Herdr didn't answer in 0.2 s)"])
            self.assertLess(time.monotonic() - started, 2)

    def test_a_bug_is_not_hidden_as_unknown(self) -> None:
        with (
            mock.patch.object(self.herdr, "get", side_effect=KeyError("x")),
            mock.patch.object(threading, "excepthook") as hook,
            self.assertRaisesRegex(RuntimeError, "traceback is on stderr"),
        ):
            self.read()
        self.assertIs(hook.call_args.args[0].exc_type, KeyError)

    def test_count_for_the_overview(self) -> None:
        self.herdr.statuses["t2"] = "blocked"
        snap = self.herdr.snapshot()
        self.assertEqual(space_status.count(snap, "shop"), "3 tabs, 1 needs you")
        self.herdr.statuses["t2"] = "idle"
        self.assertEqual(space_status.count(self.herdr.snapshot(), "shop"), "3 tabs")
        self.assertEqual(space_status.count(snap, "blog"), "")

    def test_since_in_plain_units(self) -> None:
        for ago, said in ((5, "5s"), (90, "1m"), (7300, "2h"), (3 * 86400, "3d")):
            self.assertEqual(space_status.since((NOW - ago) * 1000, NOW), said)
        self.assertEqual(space_status.since(None, NOW), "")


if __name__ == "__main__":
    unittest.main()
