"""One space per initiative: a second space under its name is merged into the initiative's own.

A command part's stack CLI looks its space up its own way. When it misses the one cos or the hub
opened, it builds another under the same name, and its tabs (and the agent its first tab may start)
end up beside the initiative's space. cos never asks a CLI it doesn't own to change: it adopts what
the CLI built. Every live terminal of the extra space moves, one at a time, into the initiative's
space, in a tab of the same name; the emptied space closes. A terminal is moved, never ended: a
shell, a server and an agent all go on running. One at a time, so the labels a CLI finds its space by
stay on at least one terminal of it until the others have arrived.

`cos` merges right after a command part starts (cos.py `start_services`, the one place every start
goes through); `cos hub-check`, which a fleet keeper runs on its timer, merges any it finds. A
second initiative manager such a space starts is refused by the hub (one_manager.py).
"""

from __future__ import annotations

import secrets
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from typing import Any

import attention
import clock
import hub
import hub_spool
from herdr import Herdr, Snapshot

TWINS = 2  # spaces under one name: one too many
SETTLE = 15.0  # s: a space whose newest terminal is younger may still be being built: merged on a later check


@dataclass
class Merged:
    """What one merge did for an initiative."""

    initiative: str
    into: str  # the id of the space it kept
    moved: list[str] = field(default_factory=list)  # the tabs moved in, by their name there
    closed: list[str] = field(default_factory=list)  # the ids of the spaces emptied and closed
    left: list[str] = field(default_factory=list)  # why a space was left open

    def lines(self) -> list[str]:
        """What it did, a line each, for a command's output."""
        out = [f"{self.initiative}: moved tab {name} into space {self.into}" for name in self.moved]
        out += [f"{self.initiative}: closed space {sid}, a second one under its name, now empty" for sid in self.closed]
        return out + [f"{self.initiative}: {why}" for why in self.left]


def twins(snap: Snapshot, name: str) -> list[dict[str, Any]]:
    """The spaces that answer to an initiative's space: by name, or a stack CLI's by its id."""
    return [s for s in snap.spaces if name and name in (s.get("name"), s.get("id"))]


def _space_of(snap: Snapshot, terminal: str) -> str:
    found = attention.locate(snap.spaces, terminal)
    return str(found[0].get("id") or "") if found else ""


def keeper(
    snap: Snapshot,
    labeled: dict[str, dict[str, str]],
    initiative: str,
    spaces: list[dict[str, Any]],
    before: Collection[str] = (),
) -> dict[str, Any]:
    """The initiative's own space among `spaces`.

    The one its live initiative manager is in (where Discuss took it from, while it is away), else
    one that was open before the command that built the others, else the first.
    """
    ids = {str(s.get("id") or ""): s for s in spaces}
    for address, labels in labeled.items():
        pid = labels.get("cos.pid", "")
        if (
            labels.get("cos.role") != hub.INITIATIVE_MANAGER
            or labels.get("cos.initiative") != initiative
            or address not in snap.live
            or not (pid.isdigit() and hub_spool.pid_alive(int(pid)))
        ):
            continue
        home = labels.get("attention.space") or _space_of(snap, address)
        if home in ids:
            return ids[home]
    return next((s for s in spaces if s.get("id") in before), spaces[0])


def _free(snap: Snapshot, space_id: str, name: str) -> str:
    """`name`, or `name-2`, `-3`… when a tab of the space has it already."""
    space = next((s for s in snap.spaces if s.get("id") == space_id), {})
    taken = {t.get("name") for t in space.get("tabs", [])}
    out, n = name, 2
    while out in taken:
        out, n = f"{name}-{n}", n + 1
    return out


@dataclass(frozen=True)
class Timing:
    """How a merge waits: for each move (`sleep`, `ticks`), and for a space to settle (`settle` s on `wall`).

    `settle`: leave an extra space whose newest terminal started less than that many seconds ago (a
    stack CLI may still be adding tabs to it, by its id); a later check merges it. 0: merge it now.
    """

    sleep: Callable[[float], None] = clock.sleep
    ticks: Callable[[], float] = clock.monotonic
    settle: float = 0.0
    wall: Callable[[], float] = clock.now


def merge(
    herdr: Herdr, initiative: str, space: str, *, before: Collection[str] = (), timing: Timing | None = None
) -> Merged | None:
    """Move every live terminal of the extra spaces under `space` into the initiative's own.

    Each extra space closes once nothing runs in it. None when one space (or none) answers to the
    name. `before`: the ids of the spaces open before a command ran, so the one that was there is kept.
    """
    timing = timing or Timing()
    snap = herdr.snapshot()
    spaces = twins(snap, space)
    if len(spaces) < TWINS:
        return None
    keep = keeper(snap, herdr.labeled(), initiative, spaces, before)
    into = str(keep.get("id") or "")
    done = Merged(initiative, into)
    for extra in spaces:
        if extra is keep:
            continue
        young = _young(herdr, snap, extra, timing.wall() - timing.settle) if timing.settle else ""
        if young:
            done.left.append(f"left space {extra.get('id')} for now: {young}")
            continue
        for tab in extra.get("tabs", []):
            terminals = [str(t.get("terminal")) for t in snap.live_terminals(tab)]
            if not terminals:
                continue  # a mod's tab (a chat, a doc): nothing runs; it closes with its space
            moved_to = "tb" + secrets.token_hex(16)  # a tab id Herdr doesn't know: a new tab there
            for terminal in terminals:
                attention.park(herdr, terminal, timing.sleep, timing.ticks)
                herdr.label(terminal, {"herdr.space": into, "herdr.tab": moved_to})
                attention.arrived(herdr, terminal, moved_to, timing.sleep, timing.ticks)
            name = str(tab.get("name") or "")
            if name and not name.isdigit():  # an unnamed tab is called by its place: left unnamed
                name = _free(herdr.snapshot(), into, name)
                herdr.do("tab.rename", {"id": moved_to, "name": name})
            done.moved.append(name or moved_to)
        _close_if_empty(herdr, extra, done)
    return done


def _young(herdr: Herdr, snap: Snapshot, space: dict[str, Any], since: float) -> str:
    """Why the space may still be being built (a terminal started after `since`, epoch s), or ""."""
    for tab in space.get("tabs", []):
        for term in snap.live_terminals(tab):
            created = herdr.get(str(term.get("terminal"))).get("created_ms")
            if isinstance(created, (int, float)) and created / 1000 > since:
                return f"terminal {term.get('terminal')} started less than {SETTLE:.0f} s ago"
    return ""


def _close_if_empty(herdr: Herdr, extra: dict[str, Any], done: Merged) -> None:
    sid = str(extra.get("id") or "")
    snap = herdr.snapshot()
    now = next((s for s in snap.spaces if s.get("id") == sid), None)
    if now is None:
        done.closed.append(sid)  # Herdr closed it with its last tab
        return
    running = [t.get("name") or t.get("id") for t in now.get("tabs", []) if snap.live_terminals(t)]
    if running:
        done.left.append(f"left space {sid} open: tabs {', '.join(map(str, running))} still run in it")
        return
    herdr.do("space.close", {"id": sid, "confirmed": True})
    done.closed.append(sid)


def doubled(herdr: Herdr, spaces: dict[str, str]) -> dict[str, list[str]]:
    """The initiatives (name → its space's name) that more than one space answers to: their ids."""
    snap = herdr.snapshot()
    return {
        ini: ids
        for ini, space in spaces.items()
        if len(ids := [str(s.get("id") or "") for s in twins(snap, space)]) >= TWINS
    }


def merge_all(herdr: Herdr, spaces: dict[str, str], timing: Timing | None = None) -> list[Merged]:
    """Merge every initiative's second space (name → its space's name), each once it has settled.

    What each merge did. `timing` defaults to the machine's clock, waiting SETTLE s.
    """
    out = []
    for ini in doubled(herdr, spaces):
        done = merge(herdr, ini, spaces[ini], timing=timing or Timing(settle=SETTLE))
        if done is not None:
            out.append(done)
    return out
