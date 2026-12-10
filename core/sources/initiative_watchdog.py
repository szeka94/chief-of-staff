"""Initiative watchdog: an initiative manager that has gone quiet, and when it is back.

A default source, on the manager's side, for every initiative that has an initiative manager
(core/lib/instance.py). In an initiative manager's own home, or with none, it does nothing.

    initiative_silent  (important) it has written nothing (no outbox entry, no journal line) for
                       [instance] initiative_silent_after seconds (default 2 h), and its session
                       isn't working: idle, waiting on a person, or not running at all. Never
                       for one that has not run yet, nor for one whose space isn't open
    initiative_back    (info) it has written again since

How it tells:
- **Written** is the newest modification time of its outbox/ entries and its journal.md. It
  journals every wake (the `signals` skill), so a working initiative manager touches the journal.
- **Its session** comes from Herdr: a live claude-code terminal (`hc ls --json`) that names the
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
- **Its space** (initiative.toml `space`, default the initiative's name) must be open in Herdr
  (`herdr-app ls`). One whose space isn't open is down on purpose: not started yet (after a
  reboot, every space but the manager's is gone) or stopped. It is never silent. Once its space
  opens again, the quiet time counts from the moment this source first saw it open, so a
  manager that is still starting up isn't called silent for the hours it was down.
- Without Herdr (`hc` or `herdr-app` missing, or not answering), the session and the space are
  unknown and the times alone decide: silent once nothing was written for initiative_silent_after.

One initiative_silent per silent spell, one initiative_back when it ends: changes, not states.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Dict, List, Optional, Set

import initiative as ini_lib
import instance
from watch import IMPORTANT, INFO, Signal, Source

HC_TIMEOUT = 10
ENTRY = re.compile(r"(?m)^\s*(?:[-*]\s*)?\d{1,2}:\d{2}\s")   # a journal line: `HH:MM [tag] …`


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


def wrote(folder: Path) -> bool:
    """Whether the initiative manager itself has written anything: an outbox entry, or a journal
    line. What the creation script puts there (the journal's header, .gitkeep) is not its writing."""
    if any(p.is_file() and not p.name.startswith(".") for p in (folder / "outbox").iterdir()):
        return True
    journals = [folder / "journal.md", *sorted((folder / "archive" / "journal").glob("*.md"))]
    return any(ENTRY.search(j.read_text(encoding="utf-8", errors="replace")) for j in journals if j.is_file())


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
            # `--add-dir=<path>` names a folder too: take what follows the `=`.
            joined = [a.split("=", 1)[1] for a in argv if a.startswith("--") and "=" in a]
            for folder in [t.get("cwd", ""), *argv, *joined]:
                if os.path.isabs(folder) and os.path.isdir(folder):
                    found.setdefault(os.path.realpath(folder), t)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        return None
    return found


def open_spaces() -> Optional[Set[str]]:
    """The names of the spaces open in Herdr's window, or None when Herdr can't be asked."""
    try:
        out = subprocess.run(["herdr-app", "ls"], capture_output=True, text=True,
                             timeout=HC_TIMEOUT, check=True).stdout
        return {str(s.get("name", "")) for s in json.loads(out).get("spaces", [])}
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
        return None


def span(seconds: float) -> str:
    minutes = int(seconds // 60)
    return f"{minutes // 60} h {minutes % 60:02d} min" if minutes >= 60 else f"{minutes} min"


class InitiativeWatchdog(Source):
    every = 300
    home: Optional[Path] = None   # the manager's home; default: $MANAGER_HOME or this repo

    def sessions(self) -> Optional[Dict[str, dict]]:
        return hc_sessions()

    def spaces(self) -> Optional[Set[str]]:
        return open_spaces()

    def poll(self, memory: dict) -> List[Signal]:
        inst = instance.load(self.home)
        if inst.kind != "manager":
            return []
        managers = instance.initiative_managers(inst.home)
        if not managers:
            return []
        now = time.time()
        sessions = self.sessions()
        spaces = self.spaces()
        signals: List[Signal] = []
        for name, folder in managers.items():
            mem = memory.setdefault(name, {})
            last = written(folder)                       # raises when its outbox/ is gone
            terminal = None if sessions is None else sessions.get(os.path.realpath(folder))
            if not mem.get("started"):
                if not (terminal or wrote(folder)):
                    continue                             # made, never started: not a silent agent
                mem["started"] = True
            if mem.get("silent"):
                if last > mem.get("last", 0):
                    mem["silent"] = False
                    signals.append(Signal("initiative_back", f"{name}'s initiative manager is writing again",
                                          f"{name}'s signals are its own again", tag=name, level=INFO))
                continue
            if spaces is not None:
                if ini_lib.load(inst.home, name).space not in spaces:
                    mem["closed"] = True                 # not started, or stopped: down on purpose
                    continue
                if mem.pop("closed", False):
                    mem["opened"] = now                  # count from when its space opened again
            since = max(last, mem.get("opened", 0.0))
            quiet = now - since
            if quiet < inst.silent_after:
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
            if since > last:
                never = f"nothing written since its space opened {span(quiet)} ago"
            else:
                never = "nothing written yet" if last == 0 else f"nothing written for {span(quiet)}"
            mem.update(silent=True, last=last)
            signals.append(Signal(
                "initiative_silent", f"{name}'s initiative manager: {never}; {state} · {folder}",
                f"{look}; until it is back, {name}'s signals are yours", tag=name, level=IMPORTANT))
        for gone in set(memory) - set(managers):
            del memory[gone]
        return signals
