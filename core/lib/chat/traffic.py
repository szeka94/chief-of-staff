"""The hub's traffic for the chat's rail: the `message` entries of the home's bus log, without bodies.

The log (core/lib/bus/log.py) is monthly segments, `YYYY-MM.jsonl`, closed months gzipped, with one
sequence across them. A first read gives the newest messages; a later one the messages after the
sequence it returned. Plain segments are always read (the current month, and an entry that came
late for a closed one); gzipped ones newest first, only as far back as the read needs.
"""

from __future__ import annotations

import gzip
import json
import re
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path

import agent_read

FOLDER = Path(".signals") / "bus" / "log"
SEGMENT = re.compile(r"[0-9]{4}-(?:0[1-9]|1[0-2])\.jsonl(?:\.gz)?")
SEGMENT_MAX = 64 * 1024 * 1024  # the most bytes read from one segment, unpacked
Message = dict[str, object]


def folder(home: Path) -> Path:
    """Where the home's bus log is, when it has one."""
    return home / FOLDER


def _short(value: object, limit: int) -> str:
    text = " ".join(agent_read.clean_text(value).split()) if isinstance(value, str) else ""
    return text[:limit]


def _entries(path: Path) -> Iterator[tuple[int, dict[str, object]]]:
    """Each complete entry of one segment, with its sequence number."""
    read = 0
    with gzip.open(path, "rb") if path.suffix == ".gz" else path.open("rb") as stream:
        for line in stream:
            read += len(line)
            if read > SEGMENT_MAX:
                raise ValueError(f"{path.name} is too large to read")
            if not line.endswith(b"\n"):
                return  # an entry still being written
            entry = json.loads(line)
            seq = entry.get("seq") if isinstance(entry, dict) else None
            if type(seq) is not int or seq < 1:
                raise ValueError(f"{path.name} has an entry without a sequence number")
            yield seq, entry


def _at(ts: object) -> str:
    """The entry's time in UTC; "" when it has none, or one no clock can hold (the row still shows)."""
    if not isinstance(ts, (int, float)) or isinstance(ts, bool):
        return ""
    try:
        return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds")
    except (OverflowError, OSError, ValueError):
        return ""


def _row(seq: int, entry: dict[str, object]) -> Message:
    sender = entry.get("from")
    if isinstance(sender, dict):  # message_log's: {id, role, initiative, session}
        sender = sender.get("id") or sender.get("role")
    return {
        "seq": seq,
        "at": _at(entry.get("ts")),
        "from": _short(sender, 80),
        "to": _short(entry.get("to"), 80),
        "kind": _short(entry.get("kind"), 40),
        "title": _short(entry.get("title"), 120),
    }


def messages(log: Path, after: int, limit: int) -> tuple[list[Message], int]:
    """(the messages, oldest first; the sequence the next read goes on after)."""
    segments = sorted(p for p in log.iterdir() if SEGMENT.fullmatch(p.name) and p.is_file())
    plain = [p for p in segments if p.suffix == ".jsonl"]
    packed = [p for p in reversed(segments) if p.suffix == ".gz"]
    found: dict[int, Message] = {}
    head = after
    for path in plain + packed:
        newer = 0
        for seq, entry in _entries(path):
            if seq > after:
                newer += 1
                head = max(head, seq)
                if entry.get("type") == "message":
                    found[seq] = _row(seq, entry)
        if path in packed and (not newer or (not after and len(found) >= limit)):
            break
    order = sorted(found)
    if not after:
        return [found[s] for s in order[-limit:]], head
    shown = order[:limit]
    return [found[s] for s in shown], shown[-1] if len(order) > limit else head
