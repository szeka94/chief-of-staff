"""Who each conversation was: the hub's durable record of session id -> agent.

The hub's live registry (Herdr's labels, `<hub dir>/claude-sessions/<terminal>`) names only the
conversation each terminal is on now, and the runtime folder is gone after a reboot. So each hub
also appends one line here when it registers its session and when the terminal moves onto a new
conversation (/clear, /resume, a compaction): the session id with the role, initiative, terminal,
space and tab it had then. `usage` reads it to say whose tokens a transcript's are.

One JSON object per line, appended whole (O_APPEND), in `<manager home>/.signals/bus/sessions.jsonl`
beside the closed-agent records. Ids and names only, never a conversation's text.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

FIELDS = ("session", "harness", "terminal", "role", "initiative", "space", "tab", "opened_by", "specialist", "job")


def path(home: Path) -> Path:
    """The ledger of a portfolio manager's home."""
    return home / ".signals" / "bus" / "sessions.jsonl"


def note(home: Path, at: float, **fields: str) -> bool:
    """Append one record, stamped `at` (epoch seconds).

    False when it has no session id. Unknown keys are dropped.
    """
    record = {k: str(fields.get(k) or "") for k in FIELDS}
    if not record["session"]:
        return False
    record = {
        "t": datetime.fromtimestamp(at, timezone.utc).isoformat(timespec="seconds"),
        **{k: v for k, v in record.items() if v},
    }
    target = path(home)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(target, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, (json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"))
    finally:
        os.close(fd)
    return True


def read(home: Path) -> dict[str, dict[str, str]]:
    """Each session's record: the fields of its lines merged, a later line's value over an earlier one's."""
    found: dict[str, dict[str, str]] = {}
    try:
        lines = path(home).read_text(encoding="utf-8").splitlines()
    except OSError:
        return found
    for line in lines:
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict) and isinstance(rec.get("session"), str) and rec["session"]:
            found.setdefault(rec["session"], {}).update({k: str(v) for k, v in rec.items() if isinstance(v, str) and v})
    return found
