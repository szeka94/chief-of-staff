"""Feedback waits and Doctor isn't investigating it: say so, so it can't go quiet again.

12-21: a manager's home was split, its store had no doctor class, and 38 reports waited three days
with nobody told. Doctor runs inside the manager's hub, so it can't report its own absence: the
check runs from outside. `cos status` shows the line, and `cos hub-check`, which a fleet keeper runs
on its timer, raises one Attention item for the owner and closes it once Doctor runs again (or
nothing waits).

Doctor is silent while a report waits and
- `[specialists] background_claude` is not set in manager.toml, or
- no owner instance of the doctor class is ready (class not approved, or its check not passed), or
- no investigation has finished in SILENT_HOURS, counted from the last investigation or, if later,
  the oldest waiting report. A day's cap reached since an investigation that finished within the
  day is pacing, not silence.
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass
from pathlib import Path

import attention
import doctor_pace
import feedback
from specialists import background, registry, store

SILENT_HOURS = 6
CLASS = "doctor"
KEY = "doctor-silent"
SOURCE = "hub-check"


@dataclass(frozen=True)
class Silence:
    """Reports wait and Doctor isn't working them off: why, and what to do."""

    waiting: int
    why: str
    fix: str

    def line(self) -> str:
        """One line for `cos status` and `cos hub-check`."""
        return f"doctor: {self.waiting} feedback report(s) wait and Doctor is silent: {self.why}. Fix: {self.fix}"


def _epoch(iso: str) -> float:
    return datetime.datetime.fromisoformat(iso).timestamp()


def _clock(at: float) -> str:
    return datetime.datetime.fromtimestamp(at, tz=datetime.timezone.utc).astimezone().strftime("%m-%d %H:%M")


def find(home: Path, now: float) -> Silence | None:
    """None while nothing waits or Doctor is working it off."""
    history = feedback.History(home, lambda: now)
    waiting = history.pending()
    if not waiting:
        return None
    count = len(waiting)
    try:
        command = background.executable(home)
    except (OSError, ValueError):
        command = ""
    if not command:
        return Silence(
            count,
            "manager.toml [specialists] background_claude is not set, so the hub runs no investigation",
            'set background_claude = "claude" (GUIDE section 19)',
        )
    ready = registry.availability(home, store.HomeRef.owner(), CLASS)
    if not ready.ok:
        return Silence(
            count,
            f"no doctor is ready for the owner ({ready.reason})",
            "approve the doctor class in Attention, then run `python3 core/bin/specialist.py check doctor owner` "
            "(GUIDE section 19)",
        )
    latest = history.latest_investigation()
    since = max(_epoch(latest) if latest else 0.0, _epoch(waiting[0]["created"]))
    if now - since < SILENT_HOURS * 3600:
        return None
    pace = doctor_pace.read(history.folder)
    if (
        latest
        and now - _epoch(latest) < doctor_pace.DAY
        and doctor_pace.today(pace, now) >= doctor_pace.caps(home).per_day
    ):
        return None
    notes = [f"no investigation has finished in {SILENT_HOURS} hours"]
    if pace.held_until > now:
        notes.append(f"runs are held by a usage limit of the Claude subscription until {_clock(pace.held_until)}")
    stuck = sum(1 for row in waiting if history.attempts(row["id"]).get("count", 0) >= feedback.MAX_ATTEMPTS)
    if stuck:
        notes.append(f"{stuck} stopped after {feedback.MAX_ATTEMPTS} failed attempts")
    return Silence(
        count,
        "; ".join(notes),
        'is the manager running with its hub? `cos logs` and DEBUGGING.md, "Feedback waits and Doctor is silent"',
    )


def _raiser(home: Path) -> dict[str, str]:
    return {
        "initiative": "",
        "role": attention.MANAGER_ROLE,
        "raised_by_desc": "cos hub-check",
        "source": SOURCE,
        "hub_home": str(home),
    }


def _fields(silence: Silence) -> dict[str, str]:
    body = "\n\n".join(
        [
            f"{silence.waiting} feedback report(s) wait for Doctor, and it isn't investigating them: {silence.why}.",
            "Doctor reads what agents report going wrong and proposes fixes. Until it runs, the reports "
            "wait: nothing is lost, but nothing is learned from them either.",
            f"What to do: {silence.fix}.",
            "This item closes by itself once Doctor finishes an investigation, or nothing waits.",
        ]
    )
    return {
        "key": KEY,
        "kind": "error",
        "title": f"Doctor is silent: {silence.waiting} feedback report(s) wait",
        "about": f"Feedback waits and Doctor isn't investigating it ({silence.why}).",
        "decide": f"Get Doctor running: {silence.fix}.",
        "body": body,
    }


def report(home: Path, silence: Silence | None, now: datetime.datetime) -> tuple[list[str], list[str]]:
    """Raise the owner's one item while Doctor is silent, close ours once it isn't: (raised, closed)."""
    queue = attention.queue_dir(home)
    raiser = _raiser(home)
    ident = attention.item_id(attention.scope_of(raiser), KEY)
    present = attention.path_of(queue, ident).is_file()
    if silence is not None:
        if present:
            return [], []
        attention.raise_item(queue, _fields(silence), raiser, now)
        return [ident], []
    if not present:
        return [], []
    item, body = attention.load(queue, ident)
    if item.get("source") != SOURCE:
        return [], []  # someone else's item under the same key: not ours to close
    answer = {"choice": "", "answers": {}, "note": "Doctor is investigating again, or no feedback waits."}
    attention.close(queue, item, body, attention.DROPPED, answer, "replaced", "", now, decided_by="hub")
    return [], [ident]
