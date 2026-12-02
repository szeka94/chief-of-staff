"""Recommend: ways the setup could work better, put to the owner one at a time, as asks.

A default source, on the manager's side (in an initiative manager's home it does nothing). It
runs a short list of checks over the manager's initiatives; the first one that applies becomes an
ask in asks/ (origin "recommend"), and the `ask_owner` source brings it to the briefing like any
other question. So a recommendation inherits every limit an ask has: at most two questions a day,
"later" snoozes it, three snoozes ask whether to drop it, and it closes by itself once its check
passes. Not annoying, by construction:

- **One at a time.** While a recommendation is open, no other is made.
- **Never twice.** Each has a fixed id; once it exists, open or closed (done or dropped), the
  same recommendation is never made again.
- **Only where it pays.** Each check waits until it has a reason (see below).

The checks, in order:

    initiative-manager-<i>   <i> has a folder of its own, a charter and a state, its state.md
                             changed in the last ACTIVE_DAYS days, it has no initiative manager,
                             and its charter records no "**Initiative manager:** none". The
                             install skill asks this once per initiative; this asks again for one
                             added later, or one that has grown active since
    initiative-start-<i>     <i>'s initiative manager has worked on START_DAYS days or more and
                             has no start-up rules of its own (overrides/initiative-manager.md).
                             By then its journal holds what it keeps looking up by hand
    <id>                     each file in core/recommendations/ (in file-name order): something a
                             release added that the owner can start using. A pull that brings a new
                             file is all it takes; its done_when skips it for anyone who has it
                             already. The format is in core/recommendations/README.md

It sends no line itself (the ask_owner line is the one the owner sees) and writes only new ask
files, never under `signals.py --try`.
"""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Iterator, List, Optional

import asks
from flat_toml import loads
import initiative
import instance
from watch import Signal, Source

ORIGIN = "recommend"
ACTIVE_DAYS = 14          # an initiative whose state.md is older than this is left alone
START_DAYS = 3            # days an initiative manager works before it is asked to write its rules
DECLINED = re.compile(r"\*\*Initiative manager:\*\*\s*none", re.IGNORECASE)
ENTRY = re.compile(r"(?m)^\s*(?:[-*]\s*)?\d{1,2}:\d{2}\s")   # a journal line: `HH:MM [tag] …`


def days_worked(folder: Path) -> int:
    """The days an initiative manager wrote in its journal: each archived day with a line, and
    today's journal.md if it has one."""
    journals = [*sorted((folder / "archive" / "journal").glob("*.md")), folder / "journal.md"]
    return sum(1 for j in journals
               if j.is_file() and ENTRY.search(j.read_text(encoding="utf-8", errors="replace")))


def wants_a_manager(home: Path, name: str, managers: dict, now: float) -> Optional[dict]:
    ini = initiative.load(home, name)
    notes = ini.notes
    charter, state = notes / "charter.md", notes / "state.md"
    if name in managers or not (charter.is_file() and state.is_file()):
        return None
    if ini.folder == notes or not ini.folder.is_dir():
        return None                                   # no folder of its own: none to run in
    if now - state.stat().st_mtime > ACTIVE_DAYS * 86400:
        return None                                   # dormant: not worth an agent
    if DECLINED.search(charter.read_text(encoding="utf-8", errors="replace")):
        return None                                   # the owner said no
    rel = f"initiatives/{name}"
    return asks.new(
        f"Should {name} get its own initiative manager, an agent that holds it in depth all day?",
        f'Yes: python3 core/bin/new-initiative-manager.py {name} --repo "{ini.folder}" '
        f'--owner "<your name>", then start it as the first tab of its space (docs/GUIDE.md '
        f"section 12). No: write \"- **Initiative manager:** none (<you>, <date>)\" under its "
        f"charter's ## Who decides.",
        f"{rel}/manager.toml (yes), or {rel}/charter.md ## Who decides (no)",
        why=f"{name} has its own folder and its state changed in the last {ACTIVE_DAYS} days, "
            f"but only the manager covers it, between everything else.",
        done_when=f"test -f {rel}/manager.toml || grep -qiE "
                  f"'\\*\\*Initiative manager:\\*\\* *none' {rel}/charter.md",
        origin=ORIGIN, ask_id=f"initiative-manager-{name}")


def wants_start_rules(name: str, folder: Path) -> Optional[dict]:
    if (folder / "overrides" / "initiative-manager.md").exists():
        return None
    days = days_worked(folder)
    if days < START_DAYS:
        return None
    rel = f"initiatives/{name}/overrides/initiative-manager.md"
    return asks.new(
        f"Should {name}'s initiative manager write down its own start-up rules, from its first "
        f"{days} days?",
        f"Yes: send it a task (the hub's send) to draft {rel} from its journal: what it reads "
        f"first, where things are, the checks it runs by hand, your corrections. It reports the "
        f"draft up for you to read.",
        rel,
        why=f"It has worked {days} days on the general Starting steps alone, so each session "
            f"pieces the rest together again.",
        done_when=f"test -f {rel}", origin=ORIGIN, ask_id=f"initiative-start-{name}")


def shipped(folder: Path) -> Iterator[dict]:
    """The release recommendations in folder (core/recommendations/*.toml), in file-name order. A
    broken file raises: it shipped with core, so it fails loudly rather than going unasked."""
    for path in sorted(folder.glob("*.toml")):
        data = loads(path.read_text(encoding="utf-8"))
        if not str(data.get("done_when", "")).strip():
            raise ValueError(f"{path}: done_when is missing (it must pass once the improvement is in use)")
        yield asks.new(data.get("question", ""), data.get("recommended", ""),
                       data.get("record_to", ""), why=data.get("why", ""),
                       done_when=data["done_when"], origin=ORIGIN, ask_id=data.get("id") or path.stem)


class Recommend(Source):
    every = 3600
    home: Optional[Path] = None   # the manager's home; default: $MANAGER_HOME or this repo
    releases: Path = Path(__file__).resolve().parents[1] / "recommendations"   # core/recommendations

    def candidates(self, home: Path) -> Iterator[dict]:
        managers = instance.initiative_managers(home)
        now = time.time()
        for name in initiative.names(home):
            ask = wants_a_manager(home, name, managers, now)
            if ask:
                yield ask
        for name, folder in managers.items():
            ask = wants_start_rules(name, folder)
            if ask:
                yield ask
        yield from shipped(self.releases)

    def poll(self, memory: dict) -> List[Signal]:
        inst = instance.load(self.home)
        if inst.kind != "manager":
            return []
        home = inst.home
        if any(a.get("origin") == ORIGIN for a in asks.open_asks(home)):
            return []                                 # one at a time
        for ask in self.candidates(home):
            if asks.exists(home, ask["id"]) or asks.done_passes(home, ask):
                continue
            if not self.dry_run:
                asks.save(home, ask)
            break
        return []
