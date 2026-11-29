"""PM watchdog: an initiative PM that has gone quiet, and when it is back.

A default source, on the manager's side, for every PM listed in manager.toml [pms]. In a PM's own
home, or with no PMs listed, it does nothing.

    pm_silent  (important) the PM has written nothing (no outbox entry, no journal line) for
               [instance] pm_silent_after seconds (default 2 h), and its session isn't working:
               idle, waiting on a person, or not running at all
    pm_back    (info) it has written again since

How it tells:
- **Written** is the newest modification time of the PM's outbox/ entries and its journal.md. A PM
  journals every wake (the `signals` skill), so a working PM touches the journal.
- **Its session** comes from `hc ls --json`, the way bin/manager finds the running manager: a live
  claude-code terminal whose folder is the PM's home. Its `status` (working, idle, blocked, …)
  says whether it is busy. A PM that is working but has written nothing is busy, not silent.
- Without Herdr (`hc` missing, or not answering), the session is unknown and the times alone
  decide: silent once nothing was written for pm_silent_after.

One pm_silent per silent spell, one pm_back when it ends: changes, not states.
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


def written(pm_home: Path) -> float:
    """When the PM last wrote: the newest outbox entry or its journal.md (0 if never)."""
    box = pm_home / "outbox"
    if not box.is_dir():
        raise FileNotFoundError(f"{box} does not exist")
    times = [p.stat().st_mtime for p in box.iterdir() if p.is_file() and not p.name.startswith(".")]
    journal = pm_home / "journal.md"
    if journal.exists():
        times.append(journal.stat().st_mtime)
    return max(times, default=0.0)


def hc_sessions() -> Optional[Dict[str, dict]]:
    """Live claude-code terminals by their real folder, or None when Herdr can't be asked."""
    try:
        out = subprocess.run(["hc", "ls", "--json"], capture_output=True, text=True,
                             timeout=HC_TIMEOUT, check=True).stdout
        terminals = json.loads(out).get("terminals", [])
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return {os.path.realpath(t.get("cwd", "")): t for t in terminals
            if t.get("state") == "live" and t.get("agent") == "claude-code"}


def span(seconds: float) -> str:
    minutes = int(seconds // 60)
    return f"{minutes // 60} h {minutes % 60:02d} min" if minutes >= 60 else f"{minutes} min"


class PmWatchdog(Source):
    every = 300
    home: Optional[Path] = None   # the manager's home; default: $MANAGER_HOME or this repo

    def sessions(self) -> Optional[Dict[str, dict]]:
        return hc_sessions()

    def poll(self, memory: dict) -> List[Signal]:
        inst = instance.load(self.home)
        if inst.kind != "manager" or not inst.pms:
            return []
        now = time.time()
        sessions = self.sessions()
        signals: List[Signal] = []
        for name, pm_home in sorted(inst.pms.items()):
            mem = memory.setdefault(name, {})
            last = written(pm_home)                      # raises when the PM's home is gone
            if mem.get("silent"):
                if last > mem.get("last", 0):
                    mem["silent"] = False
                    signals.append(Signal("pm_back", f"{name} PM is writing again",
                                          f"its {name} signals are the PM's again", tag=name, level=INFO))
                continue
            quiet = now - last
            if quiet < inst.pm_silent_after:
                continue
            terminal = None if sessions is None else sessions.get(os.path.realpath(pm_home))
            if terminal and terminal.get("status") == "working":
                continue                                 # busy, not silent
            if sessions is None:
                state, look = "session unknown (no answer from hc)", "look for its tab"
            elif terminal is None:
                state, look = "no live session", "start it again the way its charter says"
            else:
                address = terminal.get("address", "?")
                state = f"session {terminal.get('status', 'unknown')} ({address})"
                look = f"read its screen (hc read {address}): it may be waiting on a person"
            never = "nothing written yet" if last == 0 else f"nothing written for {span(quiet)}"
            mem.update(silent=True, last=last)
            signals.append(Signal(
                "pm_silent", f"{name} PM: {never}; {state} · {pm_home}",
                f"{look}; until it is back, {name}'s signals are yours", tag=name, level=IMPORTANT))
        for gone in set(memory) - set(inst.pms):
            del memory[gone]
        return signals
