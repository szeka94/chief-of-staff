"""Initiative watchdog: an initiative manager that has gone quiet, and when it is back.

A default source, on the manager's side, for every initiative that has an initiative manager
(core/lib/instance.py). In an initiative manager's own home, or with none, it does nothing.

    initiative_silent  (important) it has written nothing (no outbox entry, no journal line) for
                       [instance] initiative_silent_after seconds (default 2 h), and its session
                       isn't working: idle, waiting on a person, or not running at all. Never
                       for one that has not run yet, or whose session is at rest with nothing
                       waiting for it (core/lib/owed.py): it has nothing to do
    initiative_blocked (important, wakes at once) its session has waited at a prompt for BLOCKED_AFTER:
                       nothing reaches it until somebody answers there
    initiative_unreadable (important) a file of its home can't be read, so it can't be checked; once per fault
    initiative_back    (info) it has written again since, or rests and nothing waits for it any more

How it tells:
- **Written** is the newest modification time of its outbox/ entries and its journal.md. It
  journals every wake (the `signals` skill), so a working initiative manager touches the journal.
- **Its session** comes from Herdr: a live claude-code or pi terminal (`hc ls --json`) that names the
  initiative's folder in the manager's home. An initiative manager runs in the initiative's own
  folder, beside its workers, so the terminal's folder doesn't tell them apart: what does is the
  home among its program's arguments (`--add-dir <home>` or `--add-dir=<home>`; `hc get <t> --json`,
  `foreground.argv`).
  A terminal whose folder is the home counts too. Its `status` (working, idle, blocked, …) says
  whether it is busy. One that is working but has written nothing is busy, not silent.
- **Has run** (once is enough, and it is remembered in this source's memory): a live session of
  its own was seen, or it wrote something itself: an outbox entry, or a journal line that starts
  with a time (`HH:MM …`, in journal.md or archive/journal/). The files
  core/bin/new-initiative-manager.py creates (the journal's header, outbox/.gitkeep) don't count,
  so a home that was made but not started yet stays quiet however old it is. One that ran and
  then died is reported as before.
- Without Herdr (`hc` missing, or not answering), the session is unknown and the times alone
  decide: silent once nothing was written for initiative_silent_after.

One initiative_silent per silent spell, and another when its session ends in it; one initiative_blocked
per prompt; one initiative_back when it ends: changes, not states.
"""

from __future__ import annotations

import copy
import json
import os
import re
import subprocess
import time
import typing
from pathlib import Path
from typing import Dict, List, Optional

import harness
import instance
import owed
import place
from herdr import BLOCKED, Herdr, HerdrError, Snapshot
from hubtools.message_activity import latest_writes, report_times
from specialists import standing
from watch import IMPORTANT, INFO, Signal, Source

HC_TIMEOUT = 10
BLOCKED_AFTER = 900.0  # seconds at a prompt
DEAD, UNKNOWN, WAITING = "dead", "unknown", "waiting"  # with BLOCKED, what `told` says was reported
UNREADABLE = (OSError, ValueError, TypeError, LookupError, AttributeError, RecursionError)
RESTING = ("idle", "done")  # a session that finished its turn
_STANDING = "specialist.parts"
ENTRY = re.compile(r"(?m)^\s*(?:[-*]\s*)?\d{1,2}:\d{2}\s")   # a journal line: `HH:MM [tag] …`


def written(folder: Path, *, log_times: list[float] | None = None) -> float:
    """When it last wrote: the latest message or mailbox entry, report in log mode, or journal."""
    times = _outbox_times(folder) if log_times is None else list(log_times)
    journal = folder / "journal.md"
    if journal.exists():
        times.append(journal.stat().st_mtime)
    return max(times, default=0.0)


def _outbox_times(folder: Path) -> list[float]:
    box = folder / "outbox"
    if not box.is_dir():
        raise FileNotFoundError(f"{box} does not exist")
    return [p.stat().st_mtime for p in box.iterdir() if p.is_file() and not p.name.startswith(".")]


def wrote(folder: Path, *, log_times: list[float] | None = None) -> bool:
    """Whether the initiative manager itself has written anything: an outbox entry, or a journal
    line. What the creation script puts there (the journal's header, .gitkeep) is not its writing."""
    if _has_output(folder, log_times):
        return True
    journals = [folder / "journal.md", *sorted((folder / "archive" / "journal").glob("*.md"))]
    return any(ENTRY.search(j.read_text(encoding="utf-8", errors="replace")) for j in journals if j.is_file())


def _has_output(folder: Path, log_times: list[float] | None) -> bool:
    if log_times is not None:
        return bool(log_times)
    return any(p.is_file() and not p.name.startswith(".") for p in (folder / "outbox").iterdir())


def _log_times(folder: Path, messages: dict[str, float] | None) -> list[float] | None:
    if messages is None:
        return None
    recent = [messages[folder.name]] if folder.name in messages else []
    return recent + report_times(folder)


def hc(*args: str) -> dict:
    out = subprocess.run(["hc", *args, "--json"], capture_output=True, text=True,
                         timeout=HC_TIMEOUT, check=True).stdout
    return json.loads(out)


def hc_sessions() -> Optional[Dict[str, dict]]:
    """Live agent terminals by every real folder they name (their own, and each folder among
    their program's arguments), or None when Herdr can't be asked."""
    found: Dict[str, dict] = {}
    try:
        for t in hc("ls").get("terminals", []):
            if t.get("state") != "live" or not harness.is_agent(t.get("agent")):
                continue
            argv = (hc("get", t["address"]).get("foreground") or {}).get("argv") or []
            # `--add-dir=<path>` names a folder too: take what follows the `=`.
            joined = [a.split("=", 1)[1] for a in argv if a.startswith("--") and "=" in a]
            for folder in [t.get("cwd", ""), *argv, *joined]:
                if os.path.isabs(folder) and os.path.isdir(folder):
                    found.setdefault(os.path.realpath(folder), t)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        return None
    return found


def _blocked(name: str, mem: dict, terminal: dict | None, last: float) -> list[Signal]:
    """The signal for one that has waited at a prompt for BLOCKED_AFTER, once per prompt.

    It then counts as silent, so it is not told again as that, and is back when it writes.
    """
    if terminal is None:                                 # Herdr doesn't answer
        return []
    if terminal.get("status") != BLOCKED:
        mem.pop("blocked", None)
        return []
    now, address = time.time(), terminal.get("address", "?")
    seen = mem.get("blocked", {})
    if seen.get("at") != address:
        seen = mem["blocked"] = {"at": address, "since": now, "told": False}
    if seen["told"] or now - seen["since"] < BLOCKED_AFTER:
        return []
    seen["told"] = True
    mem.update(told=BLOCKED, last=last)
    return [Signal(
        "initiative_blocked",
        f"{name}'s initiative manager has waited at a prompt for {span(now - seen['since'])} ({address})",
        f"read its screen (hc read {address}): the prompt is the owner's to answer, so tell them what it asks; "
        f"until it is back, {name}'s signals are yours", tag=name, level=IMPORTANT, within=0)]


def _due(home: Path, folder: Path, terminal: dict | None, now: float) -> str | None:
    """What a session at rest should have had by now, "" for nothing; None for one that isn't at rest."""
    if not terminal or terminal.get("status") not in RESTING:
        return None
    return owed.owed(home, folder, terminal.get("address", ""), instance.hub_dir(place.current(home)), now)


def _condition(terminal: dict | None, due: str | None, *, known: bool) -> str:
    """What may be wrong with a manager that has written nothing for long; empty when nothing is."""
    if not known:
        return UNKNOWN
    if not terminal:
        return DEAD
    if terminal.get("status") in ("working", BLOCKED):   # busy; _blocked tells the other
        return ""
    return "" if due == "" else WAITING


def _state(name: str, terminal: dict | None, due: str | None, *, known: bool) -> tuple[str, str]:
    """How its session is, and what to do about it."""
    if not known:
        return "session unknown (no answer from hc)", "look for its tab"
    if not terminal:
        return "no live session", f"start it again as the first tab of {name}'s space"
    address = terminal.get("address", "?")
    state = f"session {terminal.get('status', 'unknown')} ({address})" + (f", but {due}" if due else "")
    return state, f"read its screen (hc read {address}): it may be waiting on a person"


def _back(name: str, mem: dict, terminal: dict | None, last: float, due: str | None) -> list[Signal]:
    """The end of what was told: it wrote again, or its session rests and nothing waits for it any more."""
    if last > mem.get("last", 0):
        said = "is writing again"
    elif terminal and due == "":
        said = "is at rest, and nothing waits for it any more"
    else:
        return []
    del mem["told"]
    return [Signal("initiative_back", f"{name}'s initiative manager {said}",
                   f"{name}'s signals are its own again", tag=name, level=INFO)]


def span(seconds: float) -> str:
    minutes = int(seconds // 60)
    return f"{minutes // 60} h {minutes % 60:02d} min" if minutes >= 60 else f"{minutes} min"


class _Look(typing.NamedTuple):
    """One initiative manager, as this round finds it."""

    inst: instance.Instance
    folder: Path
    terminal: dict | None   # empty when Herdr doesn't answer
    messages: dict[str, float] | None
    known: bool             # whether Herdr answered


def _checked(look: _Look, mem: dict) -> list[Signal]:
    """The lines for one initiative manager; a file of its own that can't be read is one, told once."""
    draft = copy.deepcopy(mem)
    try:
        signals = _changes(look, draft)
    except UNREADABLE as exc:
        why, name = f"{type(exc).__name__}: {exc}", look.folder.name
        if mem.get("unreadable") == why:
            return []
        mem["unreadable"] = why
        return [Signal("initiative_unreadable", f"{name}'s initiative manager can't be checked: {why}",
                       "read the file it names and put it right; until then its silence isn't noticed",
                       tag=name, level=IMPORTANT)]
    draft.pop("unreadable", None)
    mem.clear()
    mem.update(draft)
    return signals


def _changes(look: _Look, mem: dict) -> list[Signal]:
    name, folder, terminal, now = look.folder.name, look.folder, look.terminal, time.time()
    log_times = _log_times(folder, look.messages)
    last = written(folder, log_times=log_times)
    if not mem.get("started"):
        if not (terminal or wrote(folder, log_times=log_times)):
            return []                                    # made, never started: not a silent agent
        mem["started"] = True
    if mem.pop("silent", False):                         # noted by a release before `told`
        mem["told"] = WAITING
    signals = _blocked(name, mem, (terminal or {}) if look.known else None, last)
    due = _due(look.inst.home, folder, terminal, now)
    if "told" in mem and (back := _back(name, mem, terminal, last, due)):
        return signals + back
    condition = _condition(terminal, due, known=look.known)
    if not condition or now - last < look.inst.silent_after:
        return signals
    if "told" in mem and (condition != DEAD or mem["told"] == DEAD):
        return signals                                   # told already; a session that died since is news
    state, act = _state(name, terminal, due, known=look.known)
    never = "nothing written yet" if last == 0 else f"nothing written for {span(now - last)}"
    mem.update(told=condition, last=last)
    return [*signals, Signal(
        "initiative_silent", f"{name}'s initiative manager: {never}; {state} · {folder}",
        f"{act}; until it is back, {name}'s signals are yours", tag=name, level=IMPORTANT)]


class InitiativeWatchdog(Source):
    every = 300
    home: Optional[Path] = None   # the manager's home; default: $MANAGER_HOME or this repo

    def sessions(self) -> Optional[Dict[str, dict]]:
        return hc_sessions()

    def poll(self, memory: dict) -> List[Signal]:
        inst = instance.load(self.home)
        if inst.kind != "manager":
            return []
        managers = instance.initiative_managers(inst.home)
        if not managers:
            return self._specialists(inst.home, memory)
        sessions = self.sessions()
        messages = latest_writes(inst.home, time.time) if instance.message_mode(inst.home) == "log" else None
        signals: List[Signal] = []
        # The watch keeps what a failed poll noted, but not its lines: note nothing before all of them are ready.
        noted = copy.deepcopy(memory)
        for name, folder in managers.items():
            terminal = {} if sessions is None else sessions.get(os.path.realpath(folder))
            look = _Look(inst, folder, terminal, messages, known=sessions is not None)
            signals += _checked(look, noted.setdefault(name, {}))
        for gone in set(noted) - set(managers) - {_STANDING}:
            del noted[gone]
        signals += self._specialists(inst.home, noted)
        memory.clear()
        memory.update(noted)
        return signals

    def _specialists(self, home: Path, memory: dict) -> list[Signal]:
        tracked = standing.tracked(home)
        if not tracked:
            memory.pop(_STANDING, None)
            return []
        herdr = Herdr(place.current(home))
        if not herdr.available():
            return []
        try:
            snap = herdr.snapshot()
        except HerdrError:
            return []
        return _standing_changes(tracked, snap, memory.setdefault(_STANDING, {}))


def _standing_changes(tracked: dict[tuple[str, str], str], snap: Snapshot, memory: dict) -> list[Signal]:
    signals = []
    current = {}
    for (scope, name), terminal in tracked.items():
        label = f"{scope or 'owner'} {name}"
        key = f"{scope}/{name}"
        live = harness.is_agent(snap.live.get(terminal, {}).get("agent"))
        current[key] = live
        if live == memory.get(key, True):
            continue
        if live:
            signals.append(Signal("specialist_up", f"{label}: running again", tag=scope, level=INFO))
        else:
            signals.append(Signal("specialist_down", f"{label}: its standing session ended",
                                  f"Check the specialist and start it with cos run {label}", tag=scope))
    memory.clear()
    memory.update(current)
    return signals
