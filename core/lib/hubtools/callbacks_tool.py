"""Register `notify_when`, and check the session's waits beside its tool calls."""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from functools import partial
from importlib import import_module
from pathlib import Path
from typing import Any, Protocol, cast

import callbacks
from callbacks import AGENT_IDLE, CHECKS_DONE, STACK_RUNNING

from .catalog import ToolSpec

GH_TIMEOUT = 30
WHEN = (CHECKS_DONE, AGENT_IDLE, STACK_RUNNING)

DESCRIPTION = (
    "Be told when something happens instead of polling for it: never sleep or loop in a shell to wait. "
    "checks_done: a pull request's checks have all finished (or it was merged or closed); target "
    "owner/repo#12 or its URL; checked every minute. agent_idle: an agent you may message is idle or "
    "done, or its tab closed; target its id. stack_running: an initiative's default-profile parts all "
    "run; target its name. When it holds, or after `minutes` (default 60) when it never did, one "
    "message comes to you from the hub like any other, carrying your note (what to do then). It lasts "
    "while this session's hub runs. With cancel: drop a wait by id. With nothing: list your waits."
)


class _Session(Protocol):
    manager_home: Path | None
    me: str
    waits: callbacks.Waits
    lock: Any
    spool: Any
    herdr: Any
    now: Callable[[], float]

    @property
    def manages(self) -> bool: ...

    def directory(self) -> Any: ...

    def whoami(self, d: Any) -> Any: ...

    def mine(self, initiative: str) -> str: ...

    def cos(self, run: Callable[[Any], int]) -> str: ...


def _refused(text: str) -> Exception:
    return cast("Callable[[str], Exception]", import_module("hubtools.base").Refused)(text)


def run_gh(argv: list[str]) -> str:
    """Run gh and return its output; RuntimeError with its last line when it fails."""
    try:
        done = subprocess.run(["gh", *argv], capture_output=True, text=True, timeout=GH_TIMEOUT, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"gh: {exc}") from None
    if done.returncode != 0:
        raise RuntimeError("gh: " + ((done.stderr.strip().splitlines() or ["failed"])[-1]))
    return done.stdout


def _checks_done(target: str) -> str | None:
    repo, number = callbacks.pr_target(target)
    view = run_gh(["pr", "view", number, "--repo", repo, "--json", "state,statusCheckRollup"])
    return callbacks.checks_outcome(view)


def _agent_idle(session: _Session, target: str) -> str | None:
    herdr = import_module("herdr")
    try:
        snap = session.herdr.snapshot()
    except herdr.HerdrError as exc:
        raise RuntimeError(f"Herdr: {exc}") from None
    for space in snap.spaces:
        for tab in space.get("tabs", []):
            for term in snap.live_terminals(tab):
                if term.get("terminal") == target:
                    status = term.get("status") or ""
                    return f"Agent {target} is {status}." if status in herdr.AT_REST else None
    return f"Agent {target}'s tab has closed."


def _stack_running(session: _Session, target: str) -> str | None:
    ini_lib = import_module("initiative")
    if session.manager_home is None:
        raise RuntimeError("there is no manager home")
    ini = ini_lib.load(session.manager_home, target)
    if ini.problems:
        raise ValueError(f"{target}'s initiative.toml has problems (check)")
    try:
        names = ini.with_needs(ini.words([]))
    except ValueError:
        names = list(ini.parts)
    names = [n for n in names if n != ini_lib.MANAGER]
    states: dict[str, str] = {}

    def probe(c: Any) -> int:
        snap = c.herdr.snapshot() if c.herdr.available() else None
        states.update({n: c.state(ini, ini.parts[n], snap)[0] for n in names})
        return 0

    session.cos(probe)
    if any(state != "running" for state in states.values()):
        return None
    return f"{target}'s parts run: {', '.join(names) or 'none declared'}."


def checks(session: _Session) -> dict[str, callbacks.Check]:
    """The live checks for each kind of wait."""
    return {
        CHECKS_DONE: _checks_done,
        AGENT_IDLE: partial(_agent_idle, session),
        STACK_RUNNING: partial(_stack_running, session),
    }


def _target(session: _Session, when: str, target: str) -> str:
    """Refuse what this session may not wait on, before anything is registered."""
    if when == CHECKS_DONE:
        repo, number = callbacks.pr_target(target)
        return f"{repo}#{number}"
    if when == AGENT_IDLE:
        d = session.directory()
        if target not in {a.id for a in d.visible_to(session.whoami(d))}:
            raise ValueError(f"no agent {target!r} you may message (list_agents)")
        return target
    return session.mine(target)


def notify_when(
    session: _Session, when: str = "", target: str = "", minutes: int = callbacks.MINUTES, note: str = "",
    cancel: str = "",
) -> str:
    """Register, cancel or list this session's waits."""
    now = session.now()
    try:
        if cancel:
            gone = session.waits.cancel(cancel)
            return f"cancelled {gone.ident} ({gone.when} {gone.target})"
        if not when:
            return "\n".join(session.waits.listing(now)) or "no open waits"
        if when not in WHEN:
            raise ValueError(f"when: one of {', '.join(WHEN)}")
        if not session.me:
            raise ValueError("this isn't a Herdr terminal: the hub has nowhere to deliver the message")
        if isinstance(minutes, bool) or not isinstance(minutes, int) or not 1 <= minutes <= callbacks.MAX_MINUTES:
            raise ValueError(f"minutes: 1 to {callbacks.MAX_MINUTES}")
        wait = session.waits.add(when, _target(session, when, target.strip()), " ".join(note.split()),
                                 now=now, minutes=minutes)
    except ValueError as exc:
        raise _refused(str(exc)) from None
    return (f"waiting ({wait.ident}): {when} {wait.target}. The hub sends you a message when it holds, "
            f"or in {minutes} min if it never does. End your turn; don't poll.")


def deliver(session: _Session, title: str, body: str) -> None:
    """One message from the hub on the session's own queue, delivered like any other."""
    hub = import_module("hub")
    with session.lock:
        session.spool.put(session.me, hub.message(hub.Agent("hub", "hub"), session.me, body, "callback", title))


def run_pass(session: _Session, live: dict[str, callbacks.Check] | None = None) -> int:
    """Check what is due (outside the hub's lock: GitHub can be slow), deliver what settled."""
    messages = callbacks.run_pass(session.waits, live or checks(session), session.now())
    for title, body in messages:
        deliver(session, title, body)
    return len(messages)


def specs(session: _Session) -> dict[str, ToolSpec]:
    """Offer `notify_when` to the manager and initiative managers."""
    if not session.manages:
        return {}
    schema: dict[str, object] = {
        "type": "object",
        "properties": {
            "when": {"type": "string", "enum": list(WHEN)},
            "target": {"type": "string", "description": "owner/repo#12 or a PR URL, an agent id, or an initiative"},
            "minutes": {"type": "integer", "minimum": 1, "maximum": callbacks.MAX_MINUTES,
                        "default": callbacks.MINUTES, "description": "give up after this long"},
            "note": {"type": "string", "description": "what to do then: it comes back in the message"},
            "cancel": {"type": "string", "description": "a wait's id, to drop it"},
        },
        "required": [],
        "additionalProperties": False,
    }
    return {"notify_when": {"name": "notify_when", "description": DESCRIPTION, "inputSchema": schema,
                            "handler": partial(notify_when, session)}}
