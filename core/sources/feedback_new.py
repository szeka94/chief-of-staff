"""New feedback: the owner's words, filed through an agent, reach the manager the same hour.

A default source. It runs in the manager's home and in every initiative manager's home, and reads
the one private feedback history, `<manager home>/.signals/feedback/reports/` (core/lib/feedback.py),
which the hub's `feedback` tool and `cos-mcp.py feedback` both write:

    feedback_new  (important) one line per new record: its id, the agent, role and initiative it
                              came from (and who relayed it), then its words, cut to the line

The manager gets every record; an initiative manager gets its own initiative's. Neither gets the
records it filed itself (it has the words already). Doctor still investigates every record.

Why a source and not a push from the `feedback` handler: the shell path (`cos-mcp.py feedback`)
runs with no hub, the receiver may be down, and the watch already keeps pending lines across
restarts and wakes by level. Reading the history at poll time covers every writer the same way.

- **Once.** `memory["floor"]` is the previous poll's time less WINDOW, and `memory["seen"]` the ids
  (with their times) passed on since the floor. A record created after the floor and not seen is
  new. WINDOW covers a record written a moment after its timestamp; however long the watch was
  down, the floor is where the last poll left it, so nothing in between is lost.
- **First poll.** No memory (a new home, or a lost .signals/): only records from the last WINDOW
  are passed on, so years of history don't flood the manager; Doctor has the older ones. With no
  history at all the floor is 0: the first record ever arrives however late the watch looks.
"""

from __future__ import annotations

import datetime as dt
import json
import time
from pathlib import Path

import instance
from hub import INITIATIVE_MANAGER, MANAGER, ROLE_NAMES
from watch import IMPORTANT, Signal, Source

WINDOW = 3600  # seconds; see the module docstring

MANAGER_ACTION = (
    "act on it or route it within the hour; tell the owner in one line what you did "
    "(Doctor still investigates) · {path}"
)
DELEGATED_ACTION = (
    "the {initiative} initiative manager acts on it (it has this line too): see it is "
    "handled within the hour, yourself if it isn't running; tell the owner in one line · {path}"
)
IM_ACTION = (
    "act on it within the hour, or send it to the manager if it isn't yours to fix; tell the "
    "manager what you did · {path}"
)


def _when(row: dict) -> float | None:
    try:
        return dt.datetime.fromisoformat(row["created"]).timestamp()
    except (KeyError, TypeError, ValueError):
        return None


def _filed_by(row: dict, role: str, initiative: str) -> bool:
    """Whether a session of this role (and initiative) filed the record, itself or as the relay."""
    relay = row.get("relayed_by")
    filer = relay if isinstance(relay, dict) else row.get("reporter")
    if not isinstance(filer, dict) or filer.get("role") != role:
        return False
    return role == MANAGER or filer.get("initiative") == initiative


def _who(reporter: dict, relay: object) -> str:
    """`t3 (specialist, shop; relayed by t1)`, leaving out what the record doesn't know."""
    terminal = reporter.get("terminal") or "an unknown agent"
    role = ROLE_NAMES.get(reporter.get("role") or "", reporter.get("role") or "")
    about = ", ".join(part for part in (role, reporter.get("initiative") or "") if part)
    if isinstance(relay, dict) and relay.get("terminal"):
        about = f"{about}; relayed by {relay['terminal']}" if about else f"relayed by {relay['terminal']}"
    return f"{terminal} ({about})" if about else terminal


def _new_records(files: list[Path], memory: dict, now: float) -> list[tuple[Path, dict]]:
    """The records not passed on yet, oldest first; moves the floor and prunes `seen`."""
    floor = float(memory.get("floor", now - WINDOW))
    seen: dict[str, float] = dict(memory.get("seen", {}))
    new = []
    for path in files:
        # A record is written once, after its timestamp: an older file holds an older record.
        if path.stem in seen or path.stat().st_mtime < floor:
            continue
        try:
            row = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue  # half-written or broken: Doctor's own queue reports it
        when = _when(row) if isinstance(row, dict) else None
        if when is None or when < floor or row.get("id") != path.stem:
            continue
        seen[path.stem] = when
        new.append((when, path, row))
    memory["floor"] = now - WINDOW
    memory["seen"] = {key: when for key, when in seen.items() if when >= memory["floor"]}
    return [(path, row) for _, path, row in sorted(new, key=lambda item: (item[0], item[1].name))]


class FeedbackNew(Source):
    """One important line per new feedback record, to the manager and the initiative's manager."""

    every = 60
    home: Path | None = None  # this home; default: $MANAGER_HOME or this repo
    clock = staticmethod(time.time)

    def poll(self, memory: dict) -> list[Signal]:
        """Pass on each record once; see the module docstring."""
        inst = instance.load(self.home)
        manager_home = inst.parent if inst.kind == "initiative" else inst.home
        if manager_home is None:
            return []
        folder = manager_home / ".signals" / "feedback" / "reports"
        files = sorted(folder.glob("fb-*.json")) if folder.is_dir() else []
        if not files:
            # No history yet: whatever appears from here on is new, however long the watch is away.
            memory.setdefault("floor", 0.0)
            memory.setdefault("seen", {})
            return []
        try:
            managed = set(instance.initiative_managers(manager_home)) if inst.kind == "manager" else set()
        except ValueError:
            managed = set()  # a misconfigured initiative is reported elsewhere; the manager acts itself
        signals = []
        for path, row in _new_records(files, memory, self.clock()):
            reporter = row.get("reporter") if isinstance(row.get("reporter"), dict) else {}
            initiative = reporter.get("initiative") or ""
            if inst.kind == "initiative":
                if initiative != inst.scope or _filed_by(row, INITIATIVE_MANAGER, inst.scope):
                    continue
                action = IM_ACTION
            elif _filed_by(row, MANAGER, ""):
                continue
            else:
                action = DELEGATED_ACTION if initiative in managed else MANAGER_ACTION
            text = f"{row['id']} from {_who(reporter, row.get('relayed_by'))}: {row.get('text', '')}"
            signals.append(
                Signal(
                    "feedback_new",
                    text,
                    action.format(path=path, initiative=initiative),
                    tag=initiative,
                    level=IMPORTANT,
                    key=row["id"],
                )
            )
        return signals
