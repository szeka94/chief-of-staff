"""Private, append-only milestones. A terminal is a source, never the identity of a job."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import NamedTuple
from uuid import uuid4

STATES = {
    "progress": ("started", "working", "waiting", "blocked", "done", "acknowledged"),
}


def _path(home: Path) -> Path:
    folder = home / ".signals" / "work"
    path = folder / "history.sqlite"
    if path.resolve() != home.resolve() / path.relative_to(home):
        raise ValueError("the work history must live in this home")
    return path


SUMMARY_LIMIT = 800
NEXT_LIMIT = 400


class Update(NamedTuple):
    """The caller identity is supplied by the hub, never by the message."""

    kind: str
    key: str
    initiative: str
    reporter: str
    session: str
    manager: bool
    state: str
    summary: str
    next_step: str
    at: str


def _validate(update: Update) -> None:
    kind, _, _, _, _, manager, state, summary, next_step, _ = update
    if state not in STATES[kind]:
        raise ValueError("unknown state")
    if not summary.strip() or len(summary) > SUMMARY_LIMIT or len(next_step) > NEXT_LIMIT:
        raise ValueError("give a summary (1-800 characters) and a next step (up to 400)")
    if state in ("blocked", "waiting") and not next_step.strip():
        raise ValueError("say who acts next and what will wake the task")
    if state == "acknowledged" and not manager:
        raise ValueError("only a manager acknowledges a result")


def record(home: Path, update: Update) -> str:
    """Serialize writes and check scope in the same transaction as the append."""
    _validate(update)
    kind, key, initiative, reporter, session, manager, state, summary, next_step, at = update
    path = _path(home)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=2)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS events (
            seq INTEGER PRIMARY KEY, kind TEXT, id TEXT, initiative TEXT, reporter TEXT,
            session TEXT, state TEXT, summary TEXT, next_step TEXT, at TEXT)""")
        db.execute("CREATE INDEX IF NOT EXISTS by_job ON events(kind, id, seq)")
        if key:
            row = db.execute(
                "SELECT initiative, session, state, summary, next_step FROM events WHERE kind=? AND id=? "
                "ORDER BY seq DESC LIMIT 1",
                (kind, key),
            ).fetchone()
            if not row or row[0] != initiative or (not manager and (not session or session != row[1])):
                raise ValueError("unknown job in this scope")
            if row[2:] == (state, summary, next_step):
                return key
            if row[2] in ("acknowledged", "closed"):
                raise ValueError("this job is closed")
            if state == "acknowledged" and row[2] != "done":
                raise ValueError("acknowledge a completed result")
            if state == "closed" and row[2] != "verified":
                raise ValueError("verify the fix before closing")
            session = row[1]
        else:
            if state in ("acknowledged", "investigating", "verified", "closed"):
                raise ValueError("give the existing job id")
            key = uuid4().hex
        db.execute(
            "INSERT INTO events VALUES (NULL,?,?,?,?,?,?,?,?,?)",
            (kind, key, initiative, reporter, session, state, summary, next_step, at),
        )
        return key


def recent(home: Path, kind: str, initiative: str | None = None, key: str = "") -> list[dict[str, str]]:
    """Latest row per job, or the history of one. Reads never create a database."""
    path = _path(home)
    if not path.is_file():
        return []
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.15)) as db:
        db.row_factory = sqlite3.Row
        return [
            dict(row)
            for row in db.execute(
                "SELECT CAST(seq AS TEXT) AS seq, id, initiative, reporter, state, summary, next_step, at FROM events "
                "WHERE kind=? AND (? IS NULL OR initiative=?) AND "
                "((? != '' AND id=?) OR (? = '' AND seq IN "
                "(SELECT MAX(seq) FROM events WHERE kind=? GROUP BY id))) ORDER BY seq DESC LIMIT 40",
                (kind, initiative, initiative, key, key, key, kind),
            )
        ]
