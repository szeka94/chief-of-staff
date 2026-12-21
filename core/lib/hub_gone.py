"""Managers and initiative managers whose hub is gone: the agent runs, its cos MCP server doesn't.

The hub (core/bin/cos-mcp.py) labels its terminal with `cos.pid` when it starts and clears the
labels when it ends. Claude Code doesn't always notice when it ends (12-21: the manager's hub ended
twice, and Claude Code kept running for hours with no signals and no hub tools). A live hub can't
see a sibling's hub end, so the check runs from outside: `cos status` shows it, and `cos hub-check`,
which a fleet keeper runs on its timer, raises one Attention item per agent and closes it once
the hub is back.

A hub that runs while the framework is updated under it is flagged the same way, so it is
restarted at a quiet moment rather than on a failure: its terminal's `cos.code.stamp` no longer
matches the checkout, and it refuses whatever needs code it hadn't loaded (core/lib/code_stamp.py).

Nothing is restarted: only the session can reconnect its own MCP server and keep its
conversation, so the item tells the owner how (/mcp, then reconnect cos, in that tab).
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import attention
import code_stamp
import harness
import hub
import initiative as ini_lib
import manager_lifecycle as lifecycle
from herdr import Herdr, Snapshot

KEY = "hub-gone"  # one item per agent: its scope (initiative or manager) and this key
SOURCE = "hub-check"
UPDATED = "the framework was updated"
RECHECK = 3.0  # seconds: a hub that a reconnect is replacing is back by then


@dataclass(frozen=True)
class Gone:
    """One agent that runs without its hub."""

    initiative: str  # "" for the manager
    terminal: str
    space: str
    tab: str
    why: str
    updated: bool = False  # its hub runs, from code that changed under it

    @property
    def label(self) -> str:
        """Who: the initiative, or manager."""
        return self.initiative or "manager"

    @property
    def fix(self) -> str:
        """What the owner does about it."""
        return f"/mcp → reconnect cos in {self.space} / {self.tab}"

    def line(self) -> str:
        """One line for a status or a log."""
        if self.updated:
            return f"{self.label}: updated under it ({self.why}); tools that need new code are refused: {self.fix}"
        return f"{self.label}: hub gone ({self.why}); no signals, no hub tools: {self.fix}"


def watched(home: Path) -> list[tuple[str, str, str]]:
    """(initiative or "" for the manager, space, tab) of every manager this home runs."""
    out = [("", hub.MANAGER_SPACE, hub.MANAGER_TAB)]
    for name in ini_lib.names(home):
        ini = ini_lib.load(home, name)
        part = ini.parts.get(ini_lib.MANAGER)
        if part is not None and part.kind == "agent" and not part.off:  # a toml problem doesn't stop it
            out.append((name, ini.space, part.tab))
    return out


def hubless(
    snap: Snapshot,
    labels: dict[str, dict[str, str]],
    space: str,
    tab: str,
    alive: Callable[[int], bool],
    stamp: Callable[[str], str] = lambda code: code_stamp.digest(Path(code)),
) -> list[tuple[str, str]]:
    """(terminal, why) for each agent in that tab that has finished a turn and has no working hub.

    A session still in its first turn is skipped: its hub may not have registered yet. A hub whose
    checkout changed under it counts, with a why that starts with UPDATED.
    """
    found = []
    for term in lifecycle.agent_terminals(snap, snap.live_terminals(snap.tab(space, tab))):
        address = str(term["terminal"])
        info = snap.live.get(address, {})
        if not harness.is_agent(info.get("agent")) or not info.get("turn", 1):
            continue
        mine = labels.get(address, {})
        pid = mine.get("cos.pid", "")
        if mine.get("cos") != "1" or not pid.isdigit():
            found.append((address, "nothing registered in its terminal"))
        elif not alive(int(pid)):
            found.append((address, f"its hub, pid {pid}, has ended"))
        elif mine.get(hub.CODE_STAMP_LABEL) and stamp(mine.get(hub.CODE_LABEL, "")) != mine[hub.CODE_STAMP_LABEL]:
            found.append((address, f"{UPDATED}: its hub, pid {pid}, started from older code"))
    return found


def find(
    home: Path, herdr: Herdr, sleep: Callable[[float], None], alive: Callable[[int], bool] | None = None
) -> list[Gone]:
    """The managers whose hub is gone, seen twice RECHECK apart. Raises HerdrError."""
    places = watched(home)
    is_alive = alive or hub.pid_alive
    stamps: dict[str, str] = {}  # one stamp per checkout and look

    def stamp(code: str) -> str:
        if code not in stamps:
            stamps[code] = code_stamp.digest(Path(code))
        return stamps[code]

    def look() -> dict[str, Gone]:
        snap, labels = herdr.snapshot(), herdr.labeled()
        stamps.clear()
        return {
            address: Gone(name, address, space, tab, why, why.startswith(UPDATED))
            for name, space, tab in places
            for address, why in hubless(snap, labels, space, tab, is_alive, stamp)
        }

    first = look()
    if not first:
        return []
    sleep(RECHECK)
    return [gone for address, gone in look().items() if address in first]


def _raiser(home: Path, initiative: str) -> dict[str, str]:
    role = attention.IM_ROLE if initiative else attention.MANAGER_ROLE
    return {
        "initiative": initiative,
        "role": role,
        "raised_by_desc": "cos hub-check",
        "source": SOURCE,
        "hub_home": str(home),
    }


def _fields(gone: Gone) -> dict[str, str]:
    if gone.updated:
        return _updated_fields(gone)
    body = "\n\n".join(
        [
            f"The {gone.label} agent runs in {gone.space} / {gone.tab} (terminal {gone.terminal}), but "
            f"its cos hub doesn't: {gone.why}.",
            "Until it reconnects it gets no signals and has no hub tools: no send, journal, "
            "attention or status. Messages to it are still typed in.",
            "To reconnect, in that tab: type /mcp, pick cos, then Reconnect. That keeps the conversation. "
            "This item closes by itself once the hub is back.",
        ]
    )
    return {
        "key": KEY,
        "kind": "error",
        "title": f"{gone.label}: hub gone, no signals or hub tools",
        "about": f"{gone.label}'s cos hub has ended ({gone.why}).",
        "decide": f"Reconnect it: {gone.fix}.",
        "body": body,
    }


def _updated_fields(gone: Gone) -> dict[str, str]:
    body = "\n\n".join(
        [
            f"The {gone.label} agent runs in {gone.space} / {gone.tab} (terminal {gone.terminal}), but "
            f"{gone.why}: the cos framework on disk changed since its hub started.",
            "What it had loaded keeps working, but it refuses to load any framework code it hadn't, "
            "rather than mix old and new: a tool or signal that needs it fails until the hub restarts.",
            "To reconnect, in that tab: type /mcp, pick cos, then Reconnect. That keeps the conversation. "
            "An initiative manager can instead run `cos restart <initiative> manager` at a quiet moment. "
            "This item closes by itself once the hub runs the new code.",
        ]
    )
    return {
        "key": KEY,
        "kind": "error",
        "title": f"{gone.label}: updated under it, reconnect its hub",
        "about": f"The cos framework was updated under {gone.label}'s hub.",
        "decide": f"Updated under it: {gone.fix}.",
        "body": body,
    }


def report(home: Path, gone: list[Gone], now: datetime.datetime) -> tuple[list[str], list[str]]:
    """Raise an item for each agent without a hub, and close those of the ones whose hub is back.

    An item already open is left as it is, so a keeper running every minute raises it once.
    Returns (raised ids, closed ids).
    """
    queue = attention.queue_dir(home)
    stamp = now
    raised, closed = [], []
    down = {g.initiative for g in gone}
    for g in gone:
        ident = attention.item_id(attention.scope_of(_raiser(home, g.initiative)), KEY)
        if not attention.path_of(queue, ident).is_file():
            attention.raise_item(queue, _fields(g), _raiser(home, g.initiative), stamp)
            raised.append(ident)
    for name, _, _ in watched(home):
        ident = attention.item_id(attention.scope_of(_raiser(home, name)), KEY)
        if name in down or not attention.path_of(queue, ident).is_file():
            continue
        item, body = attention.load(queue, ident)
        if item.get("source") != SOURCE:
            continue  # an agent's own item under the same key: not ours to close
        answer = {"choice": "", "answers": {}, "note": "The hub is back."}
        attention.close(queue, item, body, attention.DROPPED, answer, "replaced", "", stamp, decided_by="hub")
        closed.append(ident)
    return raised, closed
