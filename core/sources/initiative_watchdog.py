"""Initiative watchdog: an initiative manager that has gone quiet, and when it is back.

A default source, on the manager's side, for every initiative that has an initiative manager
(core/lib/instance.py). In an initiative manager's own home, or with none, it does nothing.

    initiative_silent  (important) it has written nothing (no outbox entry, no journal line) for
                       [instance] initiative_silent_after seconds (default 2 h), and its session
                       isn't working: idle, waiting on a person, or not running at all. Never
                       for one that has not run yet, or that rests while an item its initiative
                       raised in the last day (ASKED_FOR) is open in Attention: the owner has that
                       already. The time counts again from when the last one closes or gets older
    initiative_blocked (important, wakes at once) its session has waited at a prompt for BLOCKED_AFTER:
                       nothing reaches it until somebody answers there
    initiative_back    (info) it has written again since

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

One initiative_silent per silent spell, one initiative_blocked per prompt,
one initiative_back when it ends: changes, not states.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

import attention
import harness
import instance
import place
from herdr import BLOCKED, Herdr, HerdrError, Snapshot
from hubtools.message_activity import latest_writes, report_times
from specialists import standing
from watch import IMPORTANT, INFO, Signal, Source

HC_TIMEOUT = 10
BLOCKED_AFTER = 900.0  # seconds at a prompt
ASKED_FOR = 86400.0  # seconds an open item explains the quiet; an older one could hide a dead manager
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
    mem.update(silent=True, last=last)
    return [Signal(
        "initiative_blocked",
        f"{name}'s initiative manager has waited at a prompt for {span(now - seen['since'])} ({address})",
        f"read its screen (hc read {address}): the prompt is the owner's to answer, so tell them what it asks; "
        f"until it is back, {name}'s signals are yours", tag=name, level=IMPORTANT, within=0)]


def _asking(home: Path) -> set[str]:
    """The initiatives with an open item in Attention that was raised, or raised again, within ASKED_FOR."""
    try:
        found = attention.items(attention.queue_dir(home))
    except OSError:                                      # unreadable: then nobody counts as waiting
        return set()
    return {str(item["initiative"]) for item in found if item.get("initiative") and _recent(item)}


def _recent(item: dict) -> bool:
    try:
        raised = datetime.fromisoformat(item.get("updated") or item.get("created") or "")
    except ValueError:
        return False
    return time.time() - raised.timestamp() < ASKED_FOR


def _quiet_since(mem: dict, terminal: dict | None, last: float, *, asking: bool) -> float:
    """When its silence began: when it last wrote, or last waited on the owner with its session up."""
    if not terminal:
        return last
    if asking and terminal.get("status") in RESTING:
        mem["asked"] = time.time()
    return max(last, mem.get("asked", 0.0))


def span(seconds: float) -> str:
    minutes = int(seconds // 60)
    return f"{minutes // 60} h {minutes % 60:02d} min" if minutes >= 60 else f"{minutes} min"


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
        now = time.time()
        sessions = self.sessions()
        messages = latest_writes(inst.home, time.time) if instance.message_mode(inst.home) == "log" else None
        signals: List[Signal] = []
        asking = _asking(inst.home)
        for name, folder in managers.items():
            mem = memory.setdefault(name, {})
            log_times = _log_times(folder, messages)
            last = written(folder, log_times=log_times)
            terminal = None if sessions is None else sessions.get(os.path.realpath(folder))
            if not mem.get("started"):
                if not (terminal or wrote(folder, log_times=log_times)):
                    continue                             # made, never started: not a silent agent
                mem["started"] = True
            ended = {} if sessions is not None else None   # no session, which ends a wait; or not known
            signals += _blocked(name, mem, terminal or ended, last)
            if mem.get("silent"):
                if last > mem.get("last", 0):
                    mem["silent"] = False
                    signals.append(Signal("initiative_back", f"{name}'s initiative manager is writing again",
                                          f"{name}'s signals are its own again", tag=name, level=INFO))
                continue
            if now - _quiet_since(mem, terminal, last, asking=name in asking) < inst.silent_after:
                continue
            if terminal and terminal.get("status") == "working":
                continue                                 # busy, not silent
            if sessions is None:
                state, look = "session unknown (no answer from hc)", "look for its tab"
            elif terminal is None:
                state, look = "no live session", f"start it again as the first tab of {name}'s space"
            else:
                address = terminal.get("address", "?")
                state = f"session {terminal.get('status', 'unknown')} ({address})"
                look = f"read its screen (hc read {address}): it may be waiting on a person"
            never = "nothing written yet" if last == 0 else f"nothing written for {span(now - last)}"
            mem.update(silent=True, last=last)
            signals.append(Signal(
                "initiative_silent", f"{name}'s initiative manager: {never}; {state} · {folder}",
                f"{look}; until it is back, {name}'s signals are yours", tag=name, level=IMPORTANT))
        for gone in set(memory) - set(managers) - {_STANDING}:
            del memory[gone]
        return signals + self._specialists(inst.home, memory)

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
