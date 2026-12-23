"""Operate initiatives through cos."""

from __future__ import annotations

import io
import os
import signal
import subprocess
import tempfile
import typing
from contextlib import suppress
from functools import partial
from pathlib import Path
from typing import Callable, List, Optional

import initiative as ini_lib
import login_path
import managed_reload
import paths
import space_status
import stack_health
from bus.listeners import im
from herdr import Herdr, HerdrError, Snapshot, clean_env
from hub import MANAGER
from message_queue import MessageQueue
from overview import (
    BusCounts,
    initiative_waiting,
    message_count,
    open_task_lines,
    overview,
    specialist_status,
    worker_messages,
)
from place import Place

from .base import WORDS, HubBase, Refused, S, _schema, _specs, cos_cli
from .bus_tools import bus_settings
from .catalog import ToolSpec
from .specialist_launch import enabled

CHECK_TIMEOUT = 20  # seconds a part's health or logs command may take
KEPT = 65536  # bytes of its output, from the end
STATUS_SPACE = (
    "For one initiative it also says what runs where in its Herdr spaces (its own, and a ticket run's or "
    "worktree's): one line per pane by tab, each agent's role, status and for how long ('needs you': "
    "waiting on a prompt), each shell's folder and what runs in front of it, each viewer's file, with "
    "terminal ids. Look at it before a stop, restart or cleanup."
)


class Initiatives(HubBase):
    """Keep initiative commands within the caller’s scope."""

    def mine(self, initiative: str) -> str:
        if self.inst.kind == "initiative" and initiative != self.inst.initiative:
            raise Refused(f"an initiative manager acts on its own initiative only ({self.inst.initiative})")
        if not ini_lib.NAME.fullmatch(initiative or ""):
            raise Refused(f"{initiative!r} is not an initiative name")
        return initiative

    def cos(self, run: Callable[["cos_cli.Cos"], int]) -> str:
        out = io.StringIO()
        with tempfile.TemporaryFile("w+") as child:      # what the stack CLIs print; never our stdout
            c = cos_cli.Cos(self.manager_home, herdr=self.herdr, out=out, child_out=child,
                            sleep=self.sleep, clock=self.clock, poll=self.poll, me=self.me,
                            spawn=self.spawn)
            rc = run(c)
            text = out.getvalue().rstrip()
            if rc != 0:
                child.seek(0)
                tail = child.read().strip().splitlines()[-20:]
                if tail:
                    text += "\n\nits commands printed (last lines):\n" + "\n".join(tail)
                raise Refused(text or f"exit {rc}")
        return text or "done"

    def status(self, initiative: str = "", *, health: bool = False, lines: int = stack_health.LINES) -> str:
        """Report running parts and initiative.toml problems within the caller's scope."""
        if self.inst.kind == "initiative":
            initiative = initiative or self.inst.initiative
        name = self.mine(initiative) if initiative else None
        if health and name is None:
            raise Refused("health is for one initiative: name it")
        user_home = paths.user_home(os.environ) if enabled(self.manager_home) else None
        settings, home = bus_settings(self), self.manager_home
        queue = self.dispatch.queue
        bus = (partial(initiative_waiting, home, now=self.now(), settings=settings, include_messages=queue is None)
               if settings and home else None)

        def show(c: _StatusReader) -> int:
            result = _status(c, name, user_home=user_home, bus=bus, queue=queue, now=self.now)
            if queue is not None:
                for line in worker_messages(queue, name) + open_task_lines(queue, name):
                    c.say(line)
            return result

        text = self.cos(show)
        if health and name is not None:
            text += "\n" + "\n".join(self.stack_health(name, lines))
        return text

    def stack_health(self, name: str, lines: int) -> list[str]:
        """Run the parts' own health and logs commands, and read the tabs of the others."""
        if self.manager_home is None:
            raise Refused("there is no manager home to read initiative.toml from")
        ini = ini_lib.load(self.manager_home, name)
        if ini.problems:
            return ["health: not checked while initiative.toml has problems (check)"]
        snap: Snapshot | None = None
        try:
            if self.herdr.available():
                snap = self.herdr.snapshot()
        except HerdrError:
            snap = None
        probes = []
        for part in ini.parts.values():
            if part.kind != "command":
                continue
            terms = snap.live_terminals(snap.tab(ini.space, part.tab)) if snap and part.in_tab else []
            probes.append(stack_health.Probe(part.name, part.folder, part.env, part.health, part.logs,
                                             str(terms[0]["terminal"]) if terms else "", part.tab))
        return stack_health.report(probes, partial(_run_check, self.place), partial(_read_tab, self.herdr), lines=lines)

    def start(self, initiative: str, words: Optional[List[str]] = None) -> str:
        name = self.mine(initiative)
        return self.cos(lambda c: c.run(name, list(words or [])))

    def stop(self, initiative: str, words: Optional[List[str]] = None, force: bool = False) -> str:
        name = self.mine(initiative)
        if self.inst.kind == "initiative" and ini_lib.MANAGER in self.load(name).words(list(words or [])):
            raise Refused("an initiative manager doesn't stop itself: ask the manager (send)")
        return self.cos(lambda c: c.stop(name, list(words or []), force))

    def restart_text(self) -> str:
        text = ("Close a tab and open it again on the same conversation (cos restart), so the session "
                "comes back with the hub's new tools and the skills as they are now, and its context: "
                "when a news note says a change needs a restart. It also brings back a manager that is "
                "down, from any state (no tab, a tab holding only a shell, never registered), on its "
                "last conversation, or afresh when it has none (it says which): one call, no stop/start. "
                "Use status to read the managed reload receipt. Managed reload requires owner policy and "
                "an idle target. Force is for legacy launchers. ")
        if self.role == MANAGER:
            return text + ("With an initiative: its initiative manager (not while it is working, unless "
                           "force; ask it to restart itself instead when it can choose the moment). "
                           "Without: yourself, and only after the owner said yes (your tab closes for a "
                           "few seconds): journal first, call it last in your turn, then end the turn; "
                           "it happens once the turn has ended.")
        return text + ("Yourself, at a quiet moment only: no worker waiting on you, nothing mid-flight. "
                       "Journal first, call it last in your turn, then end the turn: it happens once the "
                       "turn has ended, and you come back with a message saying so.")

    def restart(self, initiative: str = "", *, force: bool = False, status: bool = False, new: bool = False) -> str:
        """Reload a manager within the requester's scope or show its receipt."""
        if self.inst.kind == "initiative":
            name: Optional[str] = self.mine(initiative or self.inst.initiative)
        else:
            name = self.mine(initiative) if initiative else None
        if status:
            if force or new:
                raise Refused("restart status takes only the target")
            return self.cos(lambda c: c.reload_status(name))
        managed = new or (self.manager_home is not None and managed_reload.enabled(self.manager_home))
        if managed and not self.me:
            # A managed reload checks who asked by terminal: without one it would pass as the owner's shell.
            raise Refused("managed reload needs the requesting session's Herdr terminal")
        if new:
            return self.cos(lambda c: self._new_reload(c, name, force=force))
        return self.cos(lambda c: c.restart(name, [], force=force))

    def _new_reload(self, command: managed_reload.Runtime, name: str | None, *, force: bool) -> int:
        options = managed_reload.Options(force=force, fresh=True)
        result = managed_reload.dispatch(command, name, [], options, os.environ)
        return 1 if result is None else result

    def check(self, initiative: str = "") -> str:
        if self.inst.kind == "initiative":
            initiative = initiative or self.inst.initiative
        name = self.mine(initiative) if initiative else None
        return self.cos(lambda c: c.check(name))

    def new_initiative(self, name: str, folder: str = "") -> str:
        if not ini_lib.NAME.fullmatch(name or ""):
            raise Refused(f"{name!r}: use letters, digits, - and _")
        return self.cos(lambda c: c.new(name, folder or None))


def _read_tab(herdr: Herdr, terminal: str, lines: int) -> str:
    try:
        return herdr.read(terminal, lines)
    except HerdrError as exc:
        raise RuntimeError(str(exc)) from None


def _run_check(place: Place, command: str, folder: Path, env: dict[str, str]) -> tuple[int | None, str]:
    """Run one of the initiative's read-only checks; its output, stdout and stderr together."""
    try:
        shell = subprocess.Popen(["/bin/sh", "-c", command], cwd=str(folder),
                                 env=clean_env(login_path.part_env(env, os.environ), at=place),
                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 start_new_session=True)
    except OSError as exc:
        return 127, str(exc)
    with shell:
        try:
            out, _ = shell.communicate(timeout=CHECK_TIMEOUT)
        except subprocess.TimeoutExpired:
            with suppress(ProcessLookupError):
                os.killpg(shell.pid, signal.SIGKILL)  # what it started too
            return None, ""
    return shell.returncode, out[-KEPT:].decode("utf-8", errors="replace")


class _StatusReader(typing.Protocol):
    """The part of the lazily loaded Cos instance needed to read status."""

    home: Path
    herdr: Herdr

    def say(self, text: str) -> None:
        """Write a line to the command's captured output."""
        ...

    def state(self, ini: ini_lib.Initiative, part: ini_lib.Part, snap: Snapshot | None) -> tuple[str, str]:
        """Read a part's state and the reason for it."""
        ...


def _window(c: _StatusReader, initiatives: list[ini_lib.Initiative]) -> Snapshot | None:
    """The window, read once, when a part of a sound initiative lives in a tab; None without Herdr."""
    if not any(not ini.problems and any(p.in_tab for p in ini.parts.values()) for ini in initiatives):
        return None
    try:
        if c.herdr.available():
            return c.herdr.snapshot()
    except HerdrError as exc:
        c.say(f"cos: Herdr: {exc}")
    return None


def _status(
    c: _StatusReader, name: str | None, *, user_home: Path | None, bus: Callable[[str], BusCounts] | None,
    queue: MessageQueue | None = None, now: Callable[[], float],
) -> int:
    names = [name] if name else ini_lib.names(c.home)
    if queue is not None and name is None:
        c.say(f"manager · {message_count(queue, MANAGER)} messages waiting")
    if not names:
        c.say(f"cos: no initiative has an initiative.toml yet (in {c.home}/initiatives)")
        return 0
    initiatives = [ini_lib.load(c.home, n) for n in names]
    snap = _window(c, initiatives)
    for ini in initiatives:
        # As with CLI status, do not run up checks from a broken configuration.
        states = {} if ini.problems else {p.name: c.state(ini, p, snap) for p in ini.parts.values()}
        declared = {p.name: p.kind for p in ini.parts.values()}
        space = (space_status.read(c.herdr, c.home, ini, now=now, user=paths.user_home(os.environ))
                 if name and not ini.problems else None)
        sessions = space.sessions if space is not None else []
        specialists = specialist_status(c.home, ini.name, user_home=user_home) if user_home is not None else ()
        view = overview(ini.name, declared, ini.problems, states, sessions=sessions, specialists=specialists)
        if snap is not None and not name and not ini.problems:
            view = view.with_space(space_status.count(snap, ini.space))
        if bus is not None:
            view = view.with_bus(bus(ini.name))
        if queue is not None:
            view = view.with_messages(message_count(queue, im(ini.name)))
        for line in view.lines(detailed=bool(name)) + (space.lines if space is not None else []):
            c.say(line)
    return 0


def specs(session: Initiatives) -> dict[str, ToolSpec]:
    """Describe the initiative tools available to this session."""
    manager = session.role == MANAGER
    mine = "" if manager else f" (yours: {session.inst.initiative})"
    restart_who = ("an initiative's name: restart its initiative manager; none: restart yourself"
                   if manager else "yours, or none: restart yourself")
    out = []
    if session.manages:
        specialists = " Includes recorded specialist interfaces." if enabled(session.manager_home) else ""
        bus = " Includes waiting work and open signal events." if bus_settings(session) is not None else ""
        messages = (
            " Includes waiting message counts, including quiet reports, and lists open document tasks."
            if session.durable_messages else ""
        )
        out += [
            ("status", "Running parts and initiative.toml problems: one line per initiative, "
                "or details for one initiative, including known session ids of live agents" + mine + ". "
                + STATUS_SPACE
                + specialists + bus + messages + " With health (one initiative): each command part's "
                "own health check and the last lines of its logs command, or of its tab, with a count "
                "of error lines.",
                _schema({"initiative": S,
                         "health": {"type": "boolean", "default": False,
                                    "description": "also run the parts' health and logs checks"},
                         "lines": {"type": "integer", "minimum": 1, "maximum": stack_health.MAX_LINES,
                                   "default": stack_health.LINES,
                                   "description": "log lines per part, with health"}}, []),
                session.status),
            ("start", "Start an initiative's parts (cos run): only what isn't running, each part's needs first"
                + mine + ".", _schema({"initiative": S, "words": WORDS}, ["initiative"]), session.start),
            ("stop", "Stop an initiative's parts (cos stop), last first; a working agent only with force"
                + mine + ".", _schema({"initiative": S, "words": WORDS, "force": {"type": "boolean", "default": False}},
                                      ["initiative"]), session.stop),
            ("restart", session.restart_text(),
                _schema({"initiative": {**S, "description": restart_who},
                         "force": {"type": "boolean", "default": False},
                         "status": {"type": "boolean", "default": False},
                         "new": {"type": "boolean", "default": False}}, []), session.restart),
        ]
        if session.dispatch.message_mode != "log":
            out.append(("check", "Validate initiative.toml after you edit it (cos check)" + mine + ".",
                        _schema({"initiative": S}, []), session.check))
    if manager:
        out += [
            ("new_initiative", "Scaffold initiatives/<name>/ (charter, state, initiative.toml) "
                "and open its space (cos new).",
                _schema({"name": S, "folder": {**S, "description": "its own folder, if it has one"}},
                        ["name"]), session.new_initiative),
        ]
    return _specs(out)
