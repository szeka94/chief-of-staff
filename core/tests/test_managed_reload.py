"""Managed reload runs against a synthetic Herdr window and launcher plan."""

from __future__ import annotations

import io
import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from test_cos import FakeHerdr, cos

hub = cos.hub
import callbacks
import reload_receipt
import reload_target


class Window(FakeHerdr):
    """Report a new hub's tools before its native conversation is bound."""

    def __init__(self, home):
        super().__init__()
        self.home = home
        self.add_space(hub.MANAGER_SPACE, hub.MANAGER_TAB)
        self.cwd["t1"] = str(home)
        self.bind("t1", 101, "session-one")
        self.before_open = None
        self.wire = []

    def bind(self, terminal, pid, session):
        self.label(
            terminal,
            {"cos": "1", "cos.role": hub.MANAGER, "cos.hub": "tools", "cos.session": session, "cos.pid": str(pid)},
        )

    def snapshot(self):
        snap = super().snapshot()
        for term in snap.live.values():
            term["agent"] = "codex"
        return snap

    def do(self, command, args):
        result = super().do(command, args)
        if command in {"tab.new", "space.new"}:
            terminal = f"t{self.n}"
            self.cwd[terminal] = args["folder"]
            if self.before_open:
                self.before_open()
            self.bind(terminal, 102, "")
            from hubtools.server import Hub, Server

            session = Hub.session(self.home, False, me=terminal, herdr=self)
            session.pid, session.registered_session = 102, ""
            out = io.StringIO()
            server = Server(session, out=out)
            server.write(server.handle({"id": 1, "method": "tools/list"}))
            self.wire = [tool["name"] for tool in json.loads(out.getvalue())["result"]["tools"]]
        return result


def adapter_plan(*, marker=""):
    plan = {"version": 1, "harness": "codex", "argv": ["fake-codex", "resume", "session-one"], "task": ""}
    if marker:
        plan["verification"] = marker
    return plan


def reply(data):
    return subprocess.CompletedProcess([], 0, stdout=json.dumps(data), stderr="")


class ManagedReload(TestCase):
    """Use only the synthetic launcher and the in-memory Herdr window."""

    def setUp(self):
        self.prepare()

    def enter_patch(self, patch):
        patch.start()
        self.addCleanup(patch.stop)

    def prepare(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        home = Path(temporary.name) / "portfolio"
        adapter = home / reload_target.ADAPTER
        adapter.parent.mkdir(parents=True)
        adapter.touch()
        (home / "manager.toml").write_text("[reload]\nenabled = true\n", encoding="utf-8")
        # never the machine's own hub folder: a reload hands its old terminal's waits over there
        self.enter_patch(
            mock.patch.dict(os.environ, {"HOME": temporary.name, "XDG_RUNTIME_DIR": temporary.name, "COS_HUB_DIR": ""})
        )
        self.enter_patch(mock.patch.object(hub, "pid_alive", side_effect=lambda pid: pid in {101, 102}))
        self.window = Window(home)
        now = [0.0]
        self.cli = cos.Cos(
            home,
            herdr=self.window,
            out=io.StringIO(),
            clock=lambda: now[0],
            sleep=lambda duration: now.__setitem__(0, now[0] + duration),
        )

    def test_preflight_leaves_the_exact_old_tab(self):
        """Refuse each uncertain or prohibited target before any Herdr mutation."""
        for obstacle in ("blocked", "timeout", "replacement", "lock", "force", "invalid-plan"):
            with self.subTest(obstacle=obstacle):
                self.prepare()
                self.check_preflight(obstacle)

    def test_restores_only_tab_and_verifies_real_list_after_native_bind(self):
        cli, window = self.cli, self.window
        calls = []

        def adapter(command, **kwargs):
            data = json.loads(kwargs["input"])
            calls.append(data)
            assert Path(command[1]) == cli.home / reload_target.ADAPTER
            if data.get("action") == "verify":
                assert data["terminal"] == "t2"
                assert data["verification"] == "resume-proof"
                assert "feedback" in window.wire
                return reply({"version": 1, "harness": "codex", "session": "session-one"})
            return reply(adapter_plan(marker="resume-proof"))

        with mock.patch.object(subprocess, "run", side_effect=adapter):
            assert cli.restart(None, []) == 0, cli.out.getvalue()
            assert cli.restart(None, []) == 0
        receipt = reload_receipt.status(cli.home, "")
        assert receipt["state"] == "tools-ready"
        assert receipt["terminal"] == "t2"
        assert receipt["tools"] == sorted(window.wire)
        assert [name for name, _ in window.calls] == ["tab.close", "space.new"]
        assert set(calls[0]) == {
            "version",
            "home",
            "role",
            "initiative",
            "harness",
            "session",
            "cwd",
            "terminal",
            "tab",
            "space",
            "pid",
            "space_name",
            "tab_name",
        }
        assert len(calls) == 2
        assert "resume-proof" not in str(receipt)

    def test_the_old_terminals_waits_go_to_the_reloaded_session(self):
        cli = self.cli
        waits = cli.place.hub_dir / "waits"
        assert waits.is_relative_to(Path(os.environ["HOME"]))
        callbacks.Waits.kept(waits / "t1").add("checks_done", "acme/shop#1", "merge it", now=0, minutes=60)

        def adapter(command, **kwargs):
            data = json.loads(kwargs["input"])
            if data.get("action") == "verify":
                return reply({"version": 1, "harness": "codex", "session": "session-one"})
            return reply(adapter_plan(marker="resume-proof"))

        with mock.patch.object(subprocess, "run", side_effect=adapter):
            assert cli.restart(None, []) == 0, cli.out.getvalue()
        assert not (waits / "t1").exists()
        handed = callbacks.handoff_path(waits, hub.MANAGER, cli.home)
        assert [w.note for w in callbacks.Waits.kept(handed).waits.values()] == ["merge it"]
        assert "carried 1 open wait(s)" in cli.out.getvalue()

    def check_preflight(self, obstacle):
        cli, window = self.cli, self.window
        if obstacle == "blocked":
            window.statuses["t1"] = "blocked"
        if obstacle == "timeout":
            window.working.add(hub.MANAGER_TAB)

        def adapter(*_args, **_kwargs):
            if obstacle == "replacement":
                window.label("t1", {"cos.pid": "102"})
            return reply(adapter_plan() if obstacle != "invalid-plan" else {"version": 1})

        lock = reload_receipt.fleet_lock(Path(os.environ["HOME"]), cli.clock, cli.sleep, handoff=False)
        with mock.patch.object(subprocess, "run", side_effect=adapter):
            if obstacle == "lock":
                with lock:
                    assert cli.restart(None, []) == 1
            else:
                assert cli.restart(None, [], when_idle=True, force=obstacle == "force") == 1
        assert window.calls == []
        assert window.tabs(hub.MANAGER_SPACE) == [hub.MANAGER_TAB]

    def test_registration_alone_is_retained_and_never_relaunched(self):
        cli, window = self.cli, self.window
        self.enter_patch(mock.patch.object(reload_receipt, "report_tools"))
        with mock.patch.object(subprocess, "run", return_value=reply(adapter_plan(marker="proof"))):
            # The verify response will be invalid even if the native label gets copied.
            original = window.bind

            def bind(terminal, pid, _session):
                original(terminal, pid, "session-one")

            window.bind = bind
            assert cli.restart(None, []) == 1
            assert cos.managed_reload.dispatch(cli, None, [], cos.managed_reload.Options(fresh=True), os.environ) == 1
        receipt = reload_receipt.status(cli.home, "")
        assert (receipt["state"], receipt["phase"], receipt["terminal"]) == ("unknown", "registered", "t2")
        assert [name for name, _ in window.calls] == ["tab.close", "space.new"]

    def test_queued_self_reload_cannot_follow_a_changed_registration(self):
        cli, window = self.cli, self.window
        commands = []
        cli.me = "t1"
        cli.spawn = lambda command, _env, _log: commands.append(command)
        assert cli.restart(None, []) == 0
        receipt = reload_receipt.status(cli.home, "")
        assert receipt["state"] == "queued"
        assert commands[0][-2:] == ["--reload-request", receipt["request"]]
        cli.me = ""
        window.label("t1", {"cos.pid": "102"})
        assert (
            cos.managed_reload.dispatch(
                cli, None, [], cos.managed_reload.Options(resume=receipt["request"]), os.environ
            )
            == 1
        )
        assert reload_receipt.status(cli.home, "")["state"] == "refused"
        assert not window.calls

    def test_off_or_absent_config_leaves_the_legacy_restart(self):
        # The window reports Codex and the adapter is installed: neither turns managed reload on.
        cli = self.cli
        config = cli.home / "manager.toml"
        for text in ("[reload]\nenabled = false\nmanager_may_reload_initiatives = true\n", None):
            with self.subTest(config=text):
                if text is None:
                    config.unlink()
                else:
                    config.write_text(text, encoding="utf-8")
                assert not cos.managed_reload.enabled(cli.home)
                assert cos.managed_reload.dispatch(cli, None, [], cos.managed_reload.Options(), os.environ) is None
                assert (
                    cos.managed_reload.dispatch(cli, None, [], cos.managed_reload.Options(force=True), os.environ)
                    is None
                )
        assert not self.window.calls

    def test_a_leftover_receipt_leaves_the_legacy_restart(self):
        cli = self.cli
        (cli.home / "manager.toml").unlink()
        path = reload_receipt.receipt_path(cli.home, "")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"state": "refused", "reason": "managed reload is off"}), encoding="utf-8")
        assert cos.managed_reload.dispatch(cli, None, [], cos.managed_reload.Options(), os.environ) is None
        assert not self.window.calls

    def test_an_explicit_request_still_takes_the_managed_path(self):
        cli = self.cli
        (cli.home / "manager.toml").write_text("[reload]\nenabled = false\n", encoding="utf-8")
        options = cos.managed_reload.Options(fresh=True)
        assert cos.managed_reload.dispatch(cli, None, [], options, os.environ) == 1
        assert "managed reload is off" in cli.out.getvalue()
        assert not self.window.calls
