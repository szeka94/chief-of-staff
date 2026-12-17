"""What runs where in one initiative's Herdr spaces, for `status` (the hub tool and `cos status <name>`).

One line per pane, grouped by tab, for the initiative's own space and every other space the hub
counts as its (a ticket run's, a worktree's: hub.space_owners):

    space shop · on screen · tab im shown
      tab im
        t2 claude-code · initiative manager · idle 4m · session 0f3c… · part manager
      tab web
        t5 shell ~/work/shop · runs npm · part web
      tab notes
        viewer: docs/plan.md

An agent says its harness, its role, its status (working, idle, or "needs you": Herdr's `blocked`,
an agent waiting on a prompt in its terminal) and how long it has been so, and its session id when
known. A shell says its folder and what runs in front of it (herdr.in_front). A mod pane says what
it is. An agent of the initiative outside these spaces (Discuss moved it below an Attention item)
is listed last, with where it is.

Read-only, and bounded: everything is read in a thread given SPACE_TIMEOUT seconds, so a Herdr that
is down or slow makes the section say "unknown" and never holds `status` up.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import attention
import harness
import hub
import views
from herdr import AT_REST, BLOCKED, Herdr, HerdrError, Snapshot, in_front
from initiative import Initiative

SPACE_TIMEOUT = 8.0  # seconds the whole space section may take
ROLES = {**hub.ROLE_NAMES, hub.AGENT: "worker", hub.TICKET_AGENT: "ticket run"}
MODS = {"chat": "chat", "attention": "Attention"}

Json = dict[str, Any]


@dataclass
class SpaceRead:
    """The section's lines, and the session ids of the initiative's agents, by tab."""

    lines: list[str] = field(default_factory=list)
    sessions: list[tuple[str, str]] = field(default_factory=list)


def read(
    herdr: Herdr,
    home: Path,
    ini: Initiative,
    *,
    now: Callable[[], float],
    user: Path | None = None,
    timeout: float = SPACE_TIMEOUT,
) -> SpaceRead:
    """The space section for one initiative; "unknown" when Herdr is down or doesn't answer in time.

    `user`: the owner's home folder, written ~ in a shell's folder. An error that isn't Herdr's is
    a bug: its traceback goes to stderr from the thread, and this raises.
    """
    if not herdr.available():
        return SpaceRead(["  space: unknown (herdr-app and hc aren't on PATH)"])
    box: dict[str, Any] = {}

    def run() -> None:
        try:
            box["read"] = _Reader(herdr, now(), user).read(home, ini)
        except HerdrError as exc:
            box["herdr"] = exc

    worker = threading.Thread(target=run, name="space-status", daemon=True)
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        return SpaceRead([f"  space: unknown (Herdr didn't answer in {timeout:g} s)"])
    if "herdr" in box:
        return SpaceRead([f"  space: unknown (Herdr: {box['herdr']})"])
    if "read" not in box:
        raise RuntimeError("status: reading the initiative's spaces failed (its traceback is on stderr)")
    result: SpaceRead = box["read"]
    return result


def count(snap: Snapshot, space_name: str) -> str:
    """For the one-line overview: "3 tabs, 1 needs you", from a snapshot already read; "" with no space."""
    space = snap.space(space_name)
    if space is None:
        return ""
    tabs = space.get("tabs") or []
    blocked = sum(t.get("status") == BLOCKED for tab in tabs for t in snap.live_terminals(tab))
    text = f"{len(tabs)} tab" + ("" if len(tabs) == 1 else "s")
    return text + (f", {blocked} need{'s' if blocked == 1 else ''} you" if blocked else "")


def state(status: str) -> str:
    """An agent's Herdr status in the owner's words."""
    if status == BLOCKED:
        return "needs you"
    return "idle" if status in AT_REST else (status or "status unknown")


def since(ms: object, now: float) -> str:
    """How long ago `ms` (Herdr's epoch milliseconds) was: "40s", "4m", "2h", "3d"; "" unknown."""
    if not isinstance(ms, (int, float)) or isinstance(ms, bool) or ms <= 0:
        return ""
    seconds = max(0, int(now - ms / 1000))
    for size, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if seconds >= size:
            return f"{seconds // size}{unit}"
    return f"{seconds}s"


def folder(path: str, user: Path | None) -> str:
    """A folder as the owner would type it: ~ for their home folder."""
    if user is None:
        return path
    home = str(user)
    return "~" + path[len(home) :] if path == home or path.startswith(home + os.sep) else path


def mod_line(pane: Json) -> str:
    """What a mod pane shows."""
    mod = str(pane.get("mod") or "?")
    props = pane.get("props") or {}
    if mod == "doc":
        return f"viewer: {props.get('path') or 'empty'}"
    return MODS.get(mod, f"mod {mod}")


def viewer(space_name: str) -> str:
    """What the space's own view shows in its viewer (core/lib/views/), when it has a view."""
    if space_name not in views.shown_spaces(attention.herdr_home()):
        return ""
    shown = views.overlays(attention.herdr_home()).get(space_name)
    path = shown.get("path") if isinstance(shown, dict) else None
    return f"viewer: {path}" if path else "viewer: empty"


class _Reader:
    """One read of the window: its spaces, its agents, and the time, shared by every line."""

    def __init__(self, herdr: Herdr, now: float, user: Path | None) -> None:
        self.herdr, self.now, self.user = herdr, now, user
        self.snap = herdr.snapshot()
        self.agents = hub.Directory([])

    def read(self, home: Path, ini: Initiative) -> SpaceRead:
        self.agents = hub.discover(self.herdr, home)
        mine = [a for a in self.agents.agents.values() if a.initiative == ini.name and a.role != hub.MANAGER]
        out = SpaceRead(sessions=[(a.tab, a.session) for a in mine if a.session])
        ours = {r["id"]: r["own"] for r in hub.space_owners(self.herdr, home) if r["initiative"] == ini.name}
        spaces = sorted((s for s in self.snap.spaces if s.get("id") in ours), key=lambda s: not ours[s.get("id")])
        configured = self.snap.space(ini.space)
        if configured is None or configured not in spaces:
            out.lines.append(f"  space {ini.space}: not open")
        parts = {p.tab: p.name for p in ini.parts.values()}  # a stack's own tab, of its part's name, too
        for space in spaces:
            out.lines += self.space(space, parts if space is configured else None)
        seen = {str(s.get("id") or "") for s in spaces}
        for a in mine:
            if a.space_id not in seen:
                out.lines.append(f"  elsewhere: {self.agent(a, a.status, {})} · in {a.space} / {a.tab}")
        return out

    def space(self, space: Json, parts: dict[str, str] | None) -> list[str]:
        """The space's lines; `parts` (tab → part) for the initiative's own space, None for another."""
        tabs = space.get("tabs") or []
        shown = next((t.get("name") or "?" for t in tabs if t.get("active")), "")
        head = f"  space {space.get('name')}"
        if parts is None:
            where = self.snap.folders(space)
            head += f" ({folder(where[0], self.user)})" if where else ""
        head += " · on screen" if space.get("active") else " · not on screen"
        head += f" · tab {shown} shown" if shown else ""
        lines = [head]
        shows = viewer(str(space.get("name") or ""))
        if shows:
            lines.append(f"    {shows}")
        for tab in tabs:
            lines.append(f"    tab {tab.get('name') or '?'}")
            part = (parts or {}).get(tab.get("name") or "")
            lines += [f"      {line}" for line in self.tab(tab, part)]
        return lines

    def tab(self, tab: Json, part: str | None) -> list[str]:
        """One line per pane, in layout order; terminals the layout doesn't list come after."""
        live = {str(t.get("terminal")): t for t in self.snap.live_terminals(tab)}
        try:
            panes = self.herdr.panes(str(tab.get("id") or ""))
        except HerdrError:
            panes = []
        out, done = [], set()
        for pane in panes:
            terminal = str(pane.get("terminal") or "")
            if not terminal:
                out.append(mod_line(pane))
            elif terminal in live:
                out.append(self.terminal(live[terminal], part))
                done.add(terminal)
        out += [self.terminal(t, part) for a, t in live.items() if a not in done]
        return out or ["nothing running"]

    def terminal(self, term: Json, part: str | None) -> str:
        """An agent's or a shell's line, marked with the part whose tab it is in."""
        address = str(term.get("terminal") or "")
        got = self.herdr.get(address)
        found = self.agents.get(address)
        owner = f" · part {part}" if part else ""
        program = str(self.snap.live[address].get("agent") or "")
        if found is not None or term.get("app") or harness.is_agent(program):
            app = str(term.get("app") or program)
            return self.agent(found, str(term.get("status") or ""), got, app=app, address=address) + owner
        running = in_front(got)
        doing = "at prompt" if running == "" else f"runs {running}"
        where = folder(str(self.snap.live[address].get("cwd") or got.get("cwd") or "?"), self.user)
        return f"{address} shell {where} · {doing}{owner}"

    def agent(self, agent: hub.Agent | None, status: str, got: Json, *, app: str = "", address: str = "") -> str:
        """An agent's line: its harness, role, status and for how long, and its session id."""
        address = agent.id if agent is not None else address
        app = app or (agent.app if agent is not None else "") or "agent"
        role = ROLES.get(agent.role, agent.role) if agent is not None else "agent"
        if agent is not None and agent.opened_by:
            role += f", opened by {agent.opened_by}"
        took = since(got.get("status_ms"), self.now)
        text = f"{address} {app} · {role} · {state(status)}" + (f" {took}" if took else "")
        return text + (f" · session {agent.session}" if agent is not None and agent.session else "")
