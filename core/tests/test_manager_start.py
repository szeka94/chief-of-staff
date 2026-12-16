"""`cos start --manager` (core/lib/manager_start.py): the one path that starts a manager that isn't
running, always a fresh session, in a process of its own. With test_cos's stand-in for Herdr.
Run: python3 -m pytest -q core/tests/test_manager_start.py"""

from __future__ import annotations

import io
import json
import os
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from test_cos import Base, cos

manager_start = cos.manager_start


class ManagerStart(Base):
    """No manager runs; the spawn stand-in records what would start in the background."""

    def setUp(self) -> None:
        super().setUp()
        self.hub_dir = Path(self.tmp.name) / "hub"  # never the machine's own hub
        self.cos.place = self.cos.place._replace(hub_dir=self.hub_dir)
        self.where = self.hub_dir / "restart"
        self.spawned = []
        self.cos.spawn = lambda cmd, env, log: self.spawned.append((cmd, env, log)) or 4242
        self.cos.proc = Path(self.tmp.name) / "proc"

    def manager_tab(self, *, claude: bool) -> str:
        """The manager's tab, with Claude Code in it, or only the shell left when it ended."""
        self.herdr.add_space(cos.hub.MANAGER_SPACE, "manager")
        tab = self.herdr.spaces[-1]["tabs"][0]
        if claude:
            tab["argv"] = ["claude"]
        return tab["terminals"][0]["terminal"]

    def status(self) -> dict:
        return manager_start.status(self.cos)

    def start_here(self) -> int:
        self.cos.detached = True
        return manager_start.start(self.cos, ["python3", "cos.py"])

    def test_it_starts_in_the_background_and_says_where_the_log_is(self) -> None:
        self.assertEqual(manager_start.start(self.cos, ["python3", "cos.py"]), 0)
        [(cmd, env, log)] = self.spawned
        self.assertEqual(cmd, ["python3", "cos.py", "start", "--manager", "--detached"])
        self.assertEqual(env["MANAGER_HOME"], str(self.home))
        self.assertEqual(log, self.where / "manager.log")
        self.assertEqual((self.where / "manager.pid").read_text(), "4242\n")  # a second click finds it
        self.assertEqual(self.herdr.calls, [])
        self.assertIn(f"log: {log}", self.output())

    def test_a_running_manager_is_left_alone(self) -> None:
        term = self.manager_tab(claude=True)
        self.assertEqual(manager_start.start(self.cos, ["python3", "cos.py"]), 0)
        self.assertEqual(self.spawned, [])
        self.assertIn(f"running already (terminal {term})", self.output())
        self.assertEqual(self.status()["state"], "running")

    def test_a_start_under_way_is_not_started_twice(self) -> None:
        self.where.mkdir(parents=True)
        (self.where / "manager.pid").write_text(f"{os.getpid()}\n")
        self.assertEqual(manager_start.start(self.cos, ["python3", "cos.py"]), 0)
        self.assertEqual(self.spawned, [])
        self.assertIn("a start is under way already", self.output())
        self.assertEqual(self.status()["state"], "starting")

    def test_a_pid_left_by_an_ended_start_does_not_count(self) -> None:
        self.where.mkdir(parents=True)
        (self.where / "manager.pid").write_text("4242\n")
        self.assertEqual(manager_start.in_flight(self.where, alive=lambda pid: False), 0)
        self.assertEqual(manager_start.in_flight(self.where, alive=lambda pid: pid == 4242), 4242)

    def test_the_detached_start_opens_a_fresh_manager_in_its_space(self) -> None:
        self.assertEqual(self.start_here(), 0)
        opened = [a for c, a in self.herdr.calls if c == "space.new"][-1]
        self.assertEqual(
            (opened["name"], opened["tab"], opened["folder"]), (cos.hub.MANAGER_SPACE, "manager", str(self.home))
        )
        self.assertEqual(opened["argv"][0], "claude")
        self.assertEqual(opened["argv"][-1], cos.hub.CHANNELS)  # fresh: no --resume
        self.assertEqual(opened["task"], cos.MANAGER_TASK)
        self.assertEqual(json.loads((self.where / "manager.json").read_text()), {"ok": True, "why": ""})
        self.assertFalse((self.where / "manager.pid").exists())
        self.assertEqual(self.status()["state"], "running")

    def test_a_tab_whose_claude_code_ended_is_replaced(self) -> None:
        self.manager_tab(claude=False)  # a shell left in the tab
        self.assertEqual(self.status()["state"], "down")
        self.assertEqual(self.start_here(), 0)
        self.assertIn("tab.close", [c for c, _ in self.herdr.calls])
        self.assertEqual(self.herdr.tabs(cos.hub.MANAGER_SPACE), ["manager"])
        self.assertEqual(self.status()["state"], "running")

    def test_a_failed_start_says_why_to_the_chip(self) -> None:
        real = self.herdr.do

        def do(command, args):  # Claude Code never comes up: only its shell
            out = real(command, args)
            self.herdr.shell.update(t["id"] for sp in self.herdr.spaces for t in sp["tabs"] if t["argv"])
            return out

        self.herdr.do = do
        self.assertEqual(self.start_here(), 1)
        st = self.status()
        self.assertEqual((st["state"], st["failed"]), ("down", True))
        self.assertIn("its terminal runs zsh", st["why"])
        self.assertIn("not started", self.output())

    def test_a_new_start_forgets_the_last_failure(self) -> None:
        self.where.mkdir(parents=True)
        (self.where / "manager.json").write_text('{"ok": false, "why": "no"}\n')
        self.assertTrue(self.status()["failed"])
        manager_start.start(self.cos, ["python3", "cos.py"])
        self.assertFalse((self.where / "manager.json").exists())

    def test_status_shows_the_last_line_of_the_newest_run(self) -> None:
        self.where.mkdir(parents=True)
        log = self.where / "manager.log"
        log.write_text(
            "--- 2026-01-01T10:00:00: old\nold line\n--- 2026-01-02T10:00:00: new\n"
            "👑 manager: starting a fresh session\n"
        )
        self.assertEqual(self.status()["line"], "👑 manager: starting a fresh session")
        log.write_text(log.read_text() + "--- 2026-01-03T10:00:00: newest\n")
        self.assertEqual(self.status()["line"], "")
        self.assertEqual(manager_start.last_line(self.where / "none.log"), "")

    def test_the_marker_names_its_own_process_only_while_it_runs(self) -> None:
        with manager_start.marked(self.where, 77):
            self.assertEqual((self.where / "manager.pid").read_text(), "77\n")
            (self.where / "manager.pid").write_text("78\n")  # another start took over
        self.assertEqual((self.where / "manager.pid").read_text(), "78\n")

    def test_the_command_line(self) -> None:
        env = {"MANAGER_HOME": str(self.home)}
        with (
            mock.patch.object(cos.manager_start, "status", return_value={"state": "down"}),
            mock.patch.dict(os.environ, env),
            redirect_stdout(io.StringIO()) as out,
        ):
            self.assertEqual(cos.main(["start", "--manager", "--status"]), 0)
        self.assertEqual(json.loads(out.getvalue()), {"state": "down"})
        seen = []
        with (
            mock.patch.object(cos.manager_start, "start", lambda c, command: seen.append(c.detached) or 0),
            mock.patch.dict(os.environ, env),
        ):
            self.assertEqual(cos.main(["start", "--manager"]), 0)
            self.assertEqual(cos.main(["start", "--manager", "--detached"]), 0)
        self.assertEqual(seen, [False, True])

    def test_a_restart_of_the_manager_names_itself_while_it_runs(self) -> None:
        seen = []

        def restart(c, *args, **kwargs):
            seen.append(manager_start.in_flight(manager_start.folder(c.place)))
            return 0

        with (
            mock.patch.object(cos.Cos, "restart", restart),
            mock.patch.dict(os.environ, {"MANAGER_HOME": str(self.home), "COS_HUB_DIR": str(self.hub_dir)}),
        ):
            cos.main(["restart", "--manager", "--detached"])
            cos.main(["restart", "--manager"])
        self.assertEqual(seen[0], os.getpid())
        self.assertEqual(seen[1], 0)
        self.assertFalse((self.where / "manager.pid").exists())
