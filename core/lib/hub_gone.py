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

Who hears about it: an initiative manager can restart itself (`cos restart <initiative> manager`),
so it is told, through the hub, once per outage. For an update it is asked at most once in ASK_AGAIN, and
never again while it hasn't restarted: 12-23, twelve installs asked an idle one to restart ten times. What
can't wait says so in its news note (`restart: true`), and a tool that is refused says how to fix it.
Nothing reaches the owner for a hub updated under it, and a gone hub reaches the owner only when it is
still gone ESCALATE after the initiative manager was told (12-21: one item per hub flooded the owner).
Only the manager's own hub needs the owner (/mcp, then reconnect cos, in its tab): one item, closed
once its hub is back.

Nothing is restarted here: only the session can restart or reconnect its own MCP server.
"""

from __future__ import annotations

import datetime
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import attention
import code_stamp
import harness
import hub
import initiative as ini_lib
import manager_lifecycle as lifecycle
from herdr import Herdr, Snapshot

ASKED = "asked:"  # in TOLD, before an initiative's name: its last request to restart for an update
KEY = "hub-gone"  # one item per agent: its scope (initiative or manager) and this key
SOURCE = "hub-check"
UPDATED = "the framework was updated"
RECHECK = 3.0  # seconds: a hub that a reconnect is replacing is back by then
ESCALATE = datetime.timedelta(minutes=5)  # an initiative manager told its hub is gone, still gone: the owner
ASK_AGAIN = datetime.timedelta(days=1)  # between two requests to restart for an update
TOLD = "hub-check.json"  # beside the spool: whom it told, about what, since when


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
    def key(self) -> str:
        """What it is told about once: this outage (whatever its why becomes), or updates since it started."""
        return f"{self.terminal}:{'updated' if self.updated else 'gone'}"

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
        found = {}
        for name, space, tab in places:
            for address, why in hubless(snap, labels, space, tab, is_alive, stamp):
                found[address] = Gone(name, address, space, tab, why, why.startswith(UPDATED))
        return found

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
            *(
                [
                    f"It was told to restart itself (`cos restart {gone.initiative} manager`) and its hub is "
                    f"still gone {int(ESCALATE.total_seconds() // 60)} minutes later."
                ]
                if gone.initiative
                else []
            ),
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


@dataclass
class Outcome:
    """What one check did: items raised and closed, initiative managers told."""

    raised: list[str] = field(default_factory=list)
    closed: list[str] = field(default_factory=list)
    told: list[Gone] = field(default_factory=list)


def _message(gone: Gone) -> dict[str, str]:
    restart = f"`cos restart {gone.initiative} manager`"
    if gone.updated:
        title = "your hub was updated under it: restart yourself at a quiet moment"
        body = (
            f"The cos framework was updated under your hub ({gone.why}). What it loaded still works; "
            "a tool or signal that needs new code is refused until it restarts. At a quiet moment: "
            f"journal, then run {restart} from your shell as the last thing in your turn. "
            "You are asked at most once a day; a news note says so when a change can't wait. "
            "Nothing was raised to the owner."
        )
    else:
        title = "your hub is gone: restart yourself"
        minutes = int(ESCALATE.total_seconds() // 60)
        body = (
            f"Your cos hub is gone ({gone.why}): no signals and no hub tools; this message was typed in. "
            f"Journal, then run {restart} from your shell as the last thing in your turn. "
            f"If it is still gone in {minutes} minutes, the owner is asked to reconnect it."
        )
    return hub.message(hub.Agent("hub", "hub"), gone.terminal, body, "task", title)


def _load_told(path: Path) -> dict[str, dict[str, str]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_told(path: Path, told: dict[str, dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".tmp-{path.name}")
    tmp.write_text(json.dumps(told, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def _since(entry: dict[str, str]) -> datetime.datetime:
    return datetime.datetime.fromisoformat(entry["since"])


def _tell(gone: list[Gone], spool: hub.Spool, now: datetime.datetime, out: Outcome) -> set[str]:
    """Tell each initiative manager without a working hub, once per key, and of an update not twice in ASK_AGAIN.

    Returns the initiatives whose gone hub has outlasted ESCALATE since they were told.
    """
    path = spool.root / TOLD
    before = _load_told(path)
    # When each was last asked to restart for an update: kept over its restart, unlike the rest.
    told = {k: v for k, v in before.items() if k.startswith(ASKED) and _since(v) > now - ASK_AGAIN}
    late = set()
    for g in gone:
        if not g.initiative:
            continue
        entry = before.get(g.terminal, {})
        if not entry.get("key", "").startswith(g.key):  # an older release wrote more after it
            if g.updated and ASKED + g.initiative in told:
                continue
            spool.put(g.terminal, _message(g))
            out.told.append(g)
            entry = {"key": g.key, "initiative": g.initiative, "since": now.isoformat(timespec="seconds")}
            if g.updated:
                told[ASKED + g.initiative] = entry
        told[g.terminal] = entry  # a terminal whose hub is back drops out
        if not g.updated and now - _since(entry) >= ESCALATE:
            late.add(g.initiative)
    if told != before:
        _save_told(path, told)
    return late


def report(home: Path, gone: list[Gone], now: datetime.datetime, spool: hub.Spool) -> Outcome:
    """Tell initiative managers, raise the owner's items, and close those no longer the owner's.

    The owner gets an item for the manager, and for an initiative manager whose hub is still gone
    ESCALATE after it was told; never for one updated under it. An item already open is left as
    it is, so a keeper running every minute raises it once. Any other item of ours closes: its hub
    is back, or the initiative manager restarts its own.
    """
    queue = attention.queue_dir(home)
    out = Outcome()
    late = _tell(gone, spool, now, out)
    owners = {g.initiative: g for g in gone if not g.initiative or g.initiative in late}
    for name, g in owners.items():
        ident = attention.item_id(attention.scope_of(_raiser(home, name)), KEY)
        if not attention.path_of(queue, ident).is_file():
            attention.raise_item(queue, _fields(g), _raiser(home, name), now)
            out.raised.append(ident)
    down = {g.initiative for g in gone}
    for name, _, _ in watched(home):
        ident = attention.item_id(attention.scope_of(_raiser(home, name)), KEY)
        if name in owners or not attention.path_of(queue, ident).is_file():
            continue
        item, body = attention.load(queue, ident)
        if item.get("source") != SOURCE:
            continue  # an agent's own item under the same key: not ours to close
        note = "The initiative manager was told to restart its own hub." if name in down else "The hub is back."
        answer = {"choice": "", "answers": {}, "note": note}
        attention.close(queue, item, body, attention.DROPPED, answer, "replaced", "", now, decided_by="hub")
        out.closed.append(ident)
    return out
