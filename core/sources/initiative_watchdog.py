"""Initiative watchdog: an initiative manager that has gone quiet, and when it is back.

A default source, on the manager's side, for every initiative that has an initiative manager
(core/lib/instance.py). In an initiative manager's own home, or with none, it does nothing.

    initiative_silent  (important) it has written nothing (no outbox entry, no journal line) for
                       [instance] initiative_silent_after seconds (default 2 h), and its session
                       isn't working: idle, waiting on a person, or not running at all
    initiative_back    (info) it has written again since

How it tells:
- **Written** is the newest modification time of its outbox/ entries and its journal.md. It
  journals every wake (the `signals` skill), so a working initiative manager touches the journal.
- **Its session** comes from Herdr: a live claude-code terminal (`hc ls --json`) that names the
  initiative's folder in the manager's home. An initiative manager runs in the initiative's own
  folder, beside its workers, so the terminal's folder doesn't tell them apart: what does is the
  home among its program's arguments (`--add-dir <home>`; `hc get <t> --json`, `foreground.argv`).
  A terminal whose folder is the home counts too. Its `status` (working, idle, blocked, …) says
  whether it is busy. One that is working but has written nothing is busy, not silent.
- Without Herdr (`hc` missing, or not answering), the session is unknown and the times alone
  decide: silent once nothing was written for initiative_silent_after.

One initiative_silent per silent spell, one initiative_back when it ends: changes, not states.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path
from typing import Dict, List, Optional

import instance
from watch import IMPORTANT, INFO, Signal, Source

HC_TIMEOUT = 10


def written(folder: Path) -> float:
    """When it last wrote: the newest outbox entry or its journal.md (0 if never)."""
    box = folder / "outbox"
    if not box.is_dir():
        raise FileNotFoundError(f"{box} does not exist")
    times = [p.stat().st_mtime for p in box.iterdir() if p.is_file() and not p.name.startswith(".")]
    journal = folder / "journal.md"
    if journal.exists():
        times.append(journal.stat().st_mtime)
    return max(times, default=0.0)


def hc(*args: str) -> dict:
    out = subprocess.run(["hc", *args, "--json"], capture_output=True, text=True,
                         timeout=HC_TIMEOUT, check=True).stdout
    return json.loads(out)


def hc_sessions() -> Optional[Dict[str, dict]]:
    """Live claude-code terminals by every real folder they name (their own, and each folder among
    their program's arguments), or None when Herdr can't be asked."""
    found: Dict[str, dict] = {}
    try:
        for t in hc("ls").get("terminals", []):
            if t.get("state") != "live" or t.get("agent") != "claude-code":
                continue
            argv = (hc("get", t["address"]).get("foreground") or {}).get("argv") or []
            for folder in [t.get("cwd", ""), *argv]:
                if os.path.isabs(folder) and os.path.isdir(folder):
                    found.setdefault(os.path.realpath(folder), t)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        return None
    return found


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
            return []
        now = time.time()
        sessions = self.sessions()
        signals: List[Signal] = []
        for name, folder in managers.items():
            mem = memory.setdefault(name, {})
            last = written(folder)                       # raises when its outbox/ is gone
            if mem.get("silent"):
                if last > mem.get("last", 0):
                    mem["silent"] = False
                    signals.append(Signal("initiative_back", f"{name}'s initiative manager is writing again",
                                          f"{name}'s signals are its own again", tag=name, level=INFO))
                continue
            quiet = now - last
            if quiet < inst.silent_after:
                continue
            terminal = None if sessions is None else sessions.get(os.path.realpath(folder))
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
            never = "nothing written yet" if last == 0 else f"nothing written for {span(quiet)}"
            mem.update(silent=True, last=last)
            signals.append(Signal(
                "initiative_silent", f"{name}'s initiative manager: {never}; {state} · {folder}",
                f"{look}; until it is back, {name}'s signals are yours", tag=name, level=IMPORTANT))
        for gone in set(memory) - set(managers):
            del memory[gone]
        return signals
