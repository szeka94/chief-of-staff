"""Asks: questions the manager keeps for the owner until they are answered.

One file per question, `asks/<id>.toml` in the fork (git-tracked, so an ask survives restarts and
follows the fork to another machine). `core/bin/ask.py` is how the manager changes them; the
`ask_owner` source (core/sources/ask_owner.py) is how they reach the briefing.

    id             the file's name, lowercase-with-dashes
    question       the question, in one line
    why            why the manager needs the answer
    recommended    the answer the manager recommends
    record_to      where the answer is saved once given (a file and section, in words)
    done_when      optional shell check, run from the repo root: exit 0 means the answer is
                   recorded, and the ask closes itself
    origin         who asked: core (a default ask), install (a question the setup skipped), manager
    created        YYYY-MM-DD
    snoozed_until  YYYY-MM-DD, or "": not to be asked again before that day
    snoozes        how many times the owner said "later"
    surfaced       YYYY-MM-DD the question last went to the briefing, or "" if never

A closed ask moves to `asks/closed/<id>.toml` with three more fields: `closed` (the day),
`outcome` (done | dropped) and `answer` (what the owner said, when given).

Python 3.9+, standard library only.
"""

from __future__ import annotations

import datetime
import os
import re
import subprocess
from pathlib import Path
from typing import List, Optional

from flat_toml import dumps, loads

FIELDS = ("id", "question", "why", "recommended", "record_to", "done_when", "origin",
          "created", "snoozed_until", "snoozes", "surfaced")
CLOSED_FIELDS = ("closed", "outcome", "answer")
REQUIRED = ("id", "question", "recommended", "record_to")
SNOOZE_DAYS = 3
DROP_AFTER = 3            # snoozes before the reminder asks whether to drop it
CHECK_TIMEOUT = 30        # seconds a done_when check may take
_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def default_home() -> Path:
    return Path(os.environ.get("MANAGER_HOME") or Path(os.path.abspath(__file__)).parents[2])


def today() -> str:
    return datetime.date.today().isoformat()


def folder(home: Path) -> Path:
    return home / "asks"


def closed_folder(home: Path) -> Path:
    return home / "asks" / "closed"


def make_id(question: str) -> str:
    words = re.findall(r"[a-z0-9]+", question.lower())
    out = ""
    for word in words:
        if len(out) + len(word) + 1 > 40:
            break
        out = f"{out}-{word}" if out else word
    return out or "ask"


def new(question: str, recommended: str, record_to: str, why: str = "", done_when: str = "",
        origin: str = "manager", ask_id: str = "", on: str = "") -> dict:
    ask = {"id": ask_id or make_id(question), "question": question, "why": why,
           "recommended": recommended, "record_to": record_to, "done_when": done_when,
           "origin": origin, "created": on or today(), "snoozed_until": "", "snoozes": 0,
           "surfaced": ""}
    validate(ask)
    return ask


def validate(ask: dict, path: Optional[Path] = None) -> dict:
    where = f"{path}: " if path else ""
    for key in REQUIRED:
        if not str(ask.get(key, "")).strip():
            raise ValueError(f"{where}{key} is missing")
    if not _ID.fullmatch(ask["id"]):
        raise ValueError(f"{where}id must be lowercase letters, digits and dashes, not {ask['id']!r}")
    if path is not None and path.stem != ask["id"]:
        raise ValueError(f"{where}id {ask['id']!r} does not match the file's name")
    for key in ("created", "snoozed_until", "surfaced", "closed"):
        if ask.get(key) and not _DATE.fullmatch(str(ask[key])):
            raise ValueError(f"{where}{key} must be YYYY-MM-DD, not {ask[key]!r}")
    if not isinstance(ask.get("snoozes", 0), int) or isinstance(ask.get("snoozes", 0), bool):
        raise ValueError(f"{where}snoozes must be a number")
    return ask


def read(path: Path) -> dict:
    data = loads(path.read_text(encoding="utf-8"))
    ask = {key: data.get(key, 0 if key == "snoozes" else "") for key in FIELDS}
    ask.update({key: data[key] for key in CLOSED_FIELDS if key in data})
    return validate(ask, path)


def _write(path: Path, ask: dict, fields) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(dumps({key: ask.get(key, 0 if key == "snoozes" else "") for key in fields}),
                   encoding="utf-8")
    os.replace(tmp, path)


def save(home: Path, ask: dict) -> Path:
    validate(ask)
    path = folder(home) / f"{ask['id']}.toml"
    _write(path, ask, FIELDS)
    return path


def open_asks(home: Path) -> List[dict]:
    """Every open ask, oldest first."""
    asks = [read(p) for p in sorted(folder(home).glob("*.toml"))]
    return sorted(asks, key=lambda a: (a["created"], a["id"]))


def closed_asks(home: Path) -> List[dict]:
    return [read(p) for p in sorted(closed_folder(home).glob("*.toml"))]


def find(home: Path, ask_id: str) -> dict:
    path = folder(home) / f"{ask_id}.toml"
    if not path.exists():
        known = ", ".join(a["id"] for a in open_asks(home)) or "none"
        raise KeyError(f"no open ask {ask_id!r} (open: {known})")
    return read(path)


def exists(home: Path, ask_id: str) -> bool:
    return any((d / f"{ask_id}.toml").exists() for d in (folder(home), closed_folder(home)))


def close(home: Path, ask: dict, outcome: str, answer: str = "", on: str = "") -> Path:
    """Move the ask to asks/closed/, stamped with the day, the outcome and the answer."""
    if outcome not in ("done", "dropped"):
        raise ValueError("outcome is done or dropped")
    closed = dict(ask, closed=on or today(), outcome=outcome, answer=answer)
    path = closed_folder(home) / f"{ask['id']}.toml"
    _write(path, closed, FIELDS + CLOSED_FIELDS)
    (folder(home) / f"{ask['id']}.toml").unlink()
    return path


def done_passes(home: Path, ask: dict) -> bool:
    """True when the ask has a done_when check and it exits 0 (run from the repo root)."""
    check = str(ask.get("done_when") or "").strip()
    if not check:
        return False
    try:
        result = subprocess.run(check, shell=True, cwd=home, timeout=CHECK_TIMEOUT,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return False
    return result.returncode == 0


def snooze(ask: dict, until: str) -> dict:
    if not _DATE.fullmatch(until):
        raise ValueError(f"until must be YYYY-MM-DD, not {until!r}")
    ask["snoozed_until"] = until
    ask["snoozes"] = int(ask.get("snoozes") or 0) + 1
    return ask


def days_from(day: str, days: int) -> str:
    return (datetime.date.fromisoformat(day) + datetime.timedelta(days=days)).isoformat()


def to_surface(ask: dict, on: str) -> str:
    """"new" (never asked), "due" (a snooze has ended since it was last asked), or ""."""
    if not ask.get("surfaced"):
        return "new" if not ask.get("snoozed_until") or ask["snoozed_until"] <= on else ""
    until = ask.get("snoozed_until") or ""
    return "due" if until and until <= on and ask["surfaced"] < until else ""


def describe(ask: dict, on: str) -> str:
    """Where the ask stands, in a few words."""
    kind = to_surface(ask, on)
    if kind == "new":
        return "not asked yet"
    if kind == "due":
        return f"snooze ended {ask['snoozed_until']}, to ask again"
    if ask.get("snoozed_until") and ask["snoozed_until"] > on:
        return f"snoozed until {ask['snoozed_until']}"
    return f"asked {ask['surfaced']}, waiting for an answer"


def seed(home: Path, defaults: Path, on: str = "") -> List[str]:
    """Copy each default ask (defaults/*.toml) into asks/, unless it is there already, was closed,
    or its done_when already passes (the answer is recorded). The ids created."""
    created = []
    for path in sorted(defaults.glob("*.toml")):
        data = loads(path.read_text(encoding="utf-8"))
        ask = new(data.get("question", ""), data.get("recommended", ""), data.get("record_to", ""),
                  why=data.get("why", ""), done_when=data.get("done_when", ""), origin="core",
                  ask_id=data.get("id") or path.stem, on=on)
        if exists(home, ask["id"]) or done_passes(home, ask):
            continue
        save(home, ask)
        created.append(ask["id"])
    return created
