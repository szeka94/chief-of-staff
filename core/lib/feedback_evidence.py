"""Read bounded evidence for the conversation verified at feedback submission."""

from __future__ import annotations

from collections import deque
from collections.abc import Generator
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from typing import cast

import agent_read
import debug_trace
from feedback import Record

_TEXT_LIMIT = 48_000
_TRACE_ROWS = 80
_TRANSCRIPT_LINES = 160
_TRACE_WINDOW = 2


def _transcript(home: Path, harness: str, cwd: str, session: str) -> str:
    return (agent_read.transcript(home, harness, cwd, session, None, _TRANSCRIPT_LINES) or "")[-_TEXT_LIMIT:]


def _traces(folder: Path, terminal: str, session: str, created: datetime) -> list[Record]:
    events: deque[Record] = deque(maxlen=_TRACE_ROWS)
    for offset in range(-_TRACE_WINDOW, 1):
        date = (created.astimezone() + timedelta(days=offset)).date()
        path = folder / f"agents-{date}.jsonl"
        try:
            if path.resolve() != path or not path.is_file():
                continue
            source = cast(Generator[Record, None, None], agent_read.records(path))
            with closing(source) as rows:
                for row in rows:
                    if row.get("sid") == session and (not terminal or row.get("term") == terminal):
                        events.append(
                            {key: row[key] for key in ("t", "ev", "tool", "id", "hub", "interrupted") if key in row}
                        )
        except (OSError, RuntimeError, ValueError):
            continue
    return list(events)


def packet(row: Record, user_home: Path, trace_dir: Path | None = None) -> Record:
    """Expose no transcript or trace for provenance that the submitting hub could not verify."""
    reporter = cast(Record, row["reporter"])
    transcript, traces = "", []
    if reporter.get("verified"):
        created = datetime.fromisoformat(row["created"])
        transcript = _transcript(user_home, reporter["harness"], reporter["cwd"], reporter["session"])
        traces = _traces(trace_dir or debug_trace.log_dir(), reporter["terminal"], reporter["session"], created)
    return {
        "feedback_id": row["id"],
        "reported_at": row["created"],
        "original_account": row.get("text") or {key: row[key] for key in ("title", "actual", "impact") if key in row},
        "provenance": {
            **{
                key: reporter[key]
                for key in ("harness", "initiative", "session", "role", "verified")
                if key in reporter
            },
            # Filed by a manager for this agent: the relayer's role.
            **({"relayed_by": row["relayed_by"].get("role", "")} if isinstance(row.get("relayed_by"), dict) else {}),
        },
        "transcript": transcript,
        "trace_events": traces,
        "gaps": [
            name
            for name, value in (
                ("submitting session could not be verified", reporter.get("verified")),
                ("transcript unavailable", transcript),
                ("trace unavailable", traces),
            )
            if not value
        ],
    }
