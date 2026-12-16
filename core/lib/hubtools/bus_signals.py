"""Register `signals`: what the signals bus holds for this session, listed or taken."""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Protocol

from bus import claims, waiting
from bus.levels import BusSettings
from bus.log import Log

from .bus_tools import _bus_dir, _refused, bus_listener, bus_settings
from .bus_tools import _Session as BusSession
from .catalog import ToolSpec

STALE = 300.0  # seconds without a tick before the list says the bus service looks stopped
ACTIONS = ("list", "flush")

DESCRIPTION = (
    "The signals bus, for you. list (default): when the bus service last ticked, your sources with "
    "their health (last run, next run, failures, down), the listeners that are up, and the signals "
    "waiting for you, shown without taking them. flush: take the waiting signals now, as read_messages "
    "does (at a briefing, so what waits rides along). Open events stay open until you resolve them."
)


class _Session(BusSession, Protocol):
    def bus_read_messages(self) -> list[str]: ...


def _clock(ts: object) -> str:
    return f"{datetime.fromtimestamp(ts).astimezone():%H:%M}" if isinstance(ts, (int, float)) else "never"


def _status(folder: Path) -> Mapping[str, object]:
    try:
        data = json.loads((folder / "status.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        raise _refused(f"the bus status can't be read: {exc}") from None
    return data if isinstance(data, dict) else {}


def _tick_line(status: Mapping[str, object], now: float) -> str:
    ts = status.get("ts")
    if not isinstance(ts, (int, float)):
        return "bus: no tick yet: start the bus service (python3 core/bin/cos-bus.py run, or its user service)"
    ago = int(max(0.0, now - ts))
    line = f"bus: last tick {_clock(ts)} ({ago // 60} min ago)"
    if now - ts > STALE:
        line += ": the bus service looks stopped; tell the manager"
    problem = status.get("tree_problem")
    return line + (f" · tree problem: {problem}" if problem else "")


def _source_line(name: str, row: Mapping[str, object]) -> str:
    failures = row.get("failures")
    health = "DOWN" if row.get("down") else f"{failures} failures" if failures else "ok"
    if row.get("unapproved"):
        health += " · waiting for approval (cos-bus.py approve)"
    return f"  {name} · ran {_clock(row.get('last_run'))}, next {_clock(row.get('next_run'))} · {health}"


def _sources(status: Mapping[str, object], scope: str) -> list[str]:
    rows = status.get("sources")
    if not isinstance(rows, dict):
        return []
    mine = sorted(name for name in rows if not scope or name.startswith(f"{scope}."))
    return [_source_line(name, rows[name]) for name in mine if isinstance(rows[name], dict)]


def listing(session: _Session, listener: str, settings: BusSettings) -> str:
    """Read the service snapshot and this listener's queue without moving any cursor."""
    folder = _bus_dir(session)
    now = session.now()
    status = _status(folder)
    scope = session.inst.initiative if session.inst.kind == "initiative" else ""
    sources = _sources(status, scope)
    up = status.get("listeners")
    lines = [_tick_line(status, now)]
    lines += [f"sources ({'yours' if scope else 'all'}):", *sources] if sources else ["sources: none listed yet"]
    if isinstance(up, list):
        lines.append("listeners up: " + (", ".join(map(str, up)) or "none"))
    log = Log(folder / "log", session.now)
    view = waiting.waiting(log, folder / "bookmarks", listener, now=now, settings=settings)
    opened = sum(claim.owner == listener for claim in claims.state(log.read()).values())
    shown = [waiting.render_signal(row, view.events.get(str(row["event_id"]))) for row in view.signals]
    lines.append(f"waiting for you: {len(shown)} signals ({view.urgent} urgent) · open events you own: {opened}")
    lines += [f"  {line}" for line in shown]
    if shown:
        lines.append("signals(flush) or read_messages takes them.")
    return "\n".join(lines)


def signals(session: _Session, action: str = "list") -> str:
    """List the bus for this session, or take what waits for it."""
    settings, listener = bus_settings(session), bus_listener(session)
    if settings is None or listener is None:
        raise _refused("this session has no signals bus listener")
    if action not in ACTIONS:
        raise _refused(f"action: one of {', '.join(ACTIONS)}")
    if action == "flush":
        return "\n".join(session.bus_read_messages()) or "nothing waiting"
    return listing(session, listener, settings)


def specs(session: _Session) -> dict[str, ToolSpec]:
    """Offer `signals` to sessions that listen on the bus."""
    if bus_listener(session) is None:
        return {}
    schema: dict[str, object] = {
        "type": "object",
        "properties": {"action": {"type": "string", "enum": list(ACTIONS), "default": "list"}},
        "required": [],
        "additionalProperties": False,
    }
    return {
        "signals": {
            "name": "signals",
            "description": DESCRIPTION,
            "inputSchema": schema,
            "handler": partial(signals, session),
        }
    }
