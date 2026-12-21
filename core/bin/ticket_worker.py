#!/usr/bin/env python3
"""Let an initiative's own ticket loop launch through the shared ticket-worker class.

The loop keeps admission, isolation and release. This shapes the prompt of one launch when the
class is approved for the initiative, and keeps a small journal of tickets, handoffs and results
that a desk can show next to the loop's live workers.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
from collections.abc import Iterator, Mapping
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import paths
from skillstore import provider
from specialists import store

NAME = "ticket-worker"
# Pane launchers wrap the prompt in single quotes: no ticket text, newline or quote gets in.
SAFE_PROMPT = re.compile(r"[A-Za-z0-9 /_,.:=@+~-]+")


class TicketText(HTMLParser):
    """Keep headings and list items legible in a plain-text ticket view."""

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, _attrs: list[tuple[str, str | None]]) -> None:
        """Start a line for each block in the board description."""
        if tag in {"p", "li", "br", "pre", "h1", "h2", "h3", "div", "tr"}:
            self.parts.append("\n")
        if tag == "li":
            self.parts.append("• ")

    def handle_data(self, data: str) -> None:
        """Append decoded character data."""
        self.parts.append(data)


def _text(value: object) -> str:
    return value if isinstance(value, str) else "" if value is None else str(value)


def ticket_fields(data: Mapping[str, object]) -> tuple[str, str, str, str]:
    """Read a board work item, or the plain title and body, as title, body, priority, updated."""
    parser = TicketText()
    parser.feed(_text(data.get("description_html")))
    parser.close()
    body = "".join(parser.parts).strip() or _text(data.get("body")) or _text(data.get("description_stripped"))
    title = _text(data.get("name")) or _text(data.get("title"))
    return title, body, _text(data.get("priority")), _text(data.get("updated_at"))


def journal_path(project: str, env: Mapping[str, str] = os.environ) -> Path:
    """Keep each initiative's journal in the user's state folder, outside any checkout."""
    state = env.get("XDG_STATE_HOME") or str(Path.home() / ".local/state")
    return Path(state) / "cos-ticket-workers" / project / "tickets.db"


@contextmanager
def _database(path: Path, *, read: bool = False) -> Iterator[sqlite3.Connection]:
    if not read:
        path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    target = path.as_uri() + "?mode=ro" if read else str(path)
    with closing(sqlite3.connect(target, uri=read, timeout=2)) as db:
        db.row_factory = sqlite3.Row
        if not read:
            db.execute(
                "CREATE TABLE IF NOT EXISTS tickets (ticket TEXT PRIMARY KEY,title TEXT,body TEXT,"
                "priority TEXT,updated TEXT,observed TEXT)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY,ticket TEXT,at TEXT,"
                "stage TEXT,value TEXT,base TEXT)"
            )
            db.execute("CREATE INDEX IF NOT EXISTS by_ticket ON events(ticket,id)")
        with db:
            yield db


def invocation(home: Path, ref: store.HomeRef, original: str, user_home: Path | None = None) -> tuple[str, str]:
    """Return the prompt to launch with and who runs it; the loop's own one until approved."""
    skills = provider.skills_mode_skills(home, ref, NAME, user_home=user_home or Path.home())
    run = next((skill for skill in skills if skill.name == "run-ticket"), None)
    if run is None:
        return original, "Project worker"
    config = json.loads((store.interface_dir(home, ref, NAME) / "worker.json").read_text(encoding="utf-8"))
    instructions = run.text().split("---", 2)[2].strip()
    args = original.split(" ", 1)[1] if " " in original else ""
    extra = ", ".join(config["additional_skills"])
    if extra:
        instructions += " Apply these project skills when relevant: " + extra + "."
    prompt = (instructions + " Assignment: /" + config["skill"] + " " + args).rstrip()
    if not SAFE_PROMPT.fullmatch(prompt):
        raise ValueError("skill text or arguments cannot be represented by this pane launcher")
    return prompt, "Shared ticket worker"


def list_rows(path: Path) -> list[dict[str, object]]:
    """Each ticket with its last event and its last handoff, newest first."""
    if not path.exists():
        return []
    with _database(path, read=True) as db:
        rows = db.execute("""
            SELECT tickets.*, e.stage, e.value, e.at, h.base, h.value AS worker
            FROM tickets LEFT JOIN events e ON e.id=(
                SELECT max(id) FROM events WHERE ticket=tickets.ticket)
            LEFT JOIN events h ON h.id=(
                SELECT max(id) FROM events WHERE ticket=tickets.ticket AND stage='handoff')
            ORDER BY coalesce(e.at,observed) DESC, ticket LIMIT 200""")
        return [dict(r) for r in rows]


def _ticket_id(ticket: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9]+-[0-9]+", ticket):
        raise ValueError("expected a ticket identifier")
    return ticket


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def record_result(path: Path, ticket: str, token: str) -> None:
    """Record the outcome the loop saw; an unknown token is kept as unrecognized."""
    ticket, now = _ticket_id(ticket), _now()
    token = token if re.fullmatch(r"[a-z_]{1,48}", token) else "unrecognized_result"
    with _database(path) as db:
        db.execute("INSERT OR IGNORE INTO tickets(ticket,observed) VALUES(?,?)", (ticket, now))
        db.execute("INSERT INTO events(ticket,at,stage,value) VALUES(?,?,'result',?)", (ticket, now, token))


def record_ticket(path: Path, ticket: str, data: Mapping[str, object], handoff: tuple[str, str] | None = None) -> None:
    """Keep the ticket's text (an empty title keeps the last one) and, for a launch, its handoff (role, base)."""
    ticket, now = _ticket_id(ticket), _now()
    with _database(path) as db:
        db.execute(
            """INSERT INTO tickets VALUES(?,?,?,?,?,?)
            ON CONFLICT(ticket) DO UPDATE SET title=excluded.title,body=excluded.body,
            priority=excluded.priority,updated=excluded.updated,observed=excluded.observed
            WHERE excluded.title != ''""",
            (ticket, *ticket_fields(data), now),
        )
        if handoff is not None:
            db.execute(
                "INSERT INTO events(ticket,at,stage,value,base) VALUES(?,?,'handoff',?,?)", (ticket, now, *handoff)
            )


def _arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, help="manager home (defaults to MANAGER_HOME or the call path)")
    parser.add_argument("project")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("list")
    for action in ("snapshot", "prepare", "result"):
        cmd = sub.add_parser(action)
        cmd.add_argument("ticket")
        if action == "prepare":
            cmd.add_argument("base")
            cmd.add_argument("original")
        if action == "result":
            cmd.add_argument("token")
    return parser.parse_args(argv)


def _stdin_ticket() -> dict[str, object]:
    data = json.loads(sys.stdin.read().strip() or "{}")
    if not isinstance(data, dict):
        raise TypeError("expected a JSON object on stdin")
    return data


def main(argv: list[str] | None = None) -> None:
    """Read or update the worker journal for one initiative."""
    a = _arguments(argv)
    ref = store.HomeRef.for_initiative(a.project)
    path = journal_path(ref.label)
    if a.action == "list":
        print(json.dumps(list_rows(path), ensure_ascii=False))
    elif a.action == "result":
        record_result(path, a.ticket, a.token)
    elif a.action == "snapshot":
        record_ticket(path, a.ticket, _stdin_ticket())
    else:
        data = _stdin_ticket()
        prompt, role = invocation(paths.home(a.home, called=__file__, env=os.environ), ref, a.original)
        record_ticket(path, a.ticket, data, (role, a.base))
        print(prompt)


if __name__ == "__main__":
    main()
