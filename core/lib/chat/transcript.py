"""Read a live agent's session record into the chat's timeline, from where the last read stopped.

The record is found and checked by agent_read, as the hub's read_agent does: only the live agent's
own session id and working folder, no link out of the harness's store, and `claude_messages` /
`pi_messages` refuse a row of another session or an unclear pi tree.

A Claude Code record only grows and can be tens of MB, so it is read by byte offset: a first read
takes the newest rows from the end, a later one the rows after the cursor, at most CHUNK bytes at a
time. The row that binds the conversation to its folder (claude_messages' rule) is found near the
start once per read and leads every pass, so a pass over a few new rows is checked the same way.
A pi record is a tree whose current branch can move, so it is read whole (agent_read's size limit)
and its cursor names the last event sent.

A cursor is opaque to the window: `cc.<session>.<offset>`, `pi.<session>.<event id>` or
`cx3.<session>.<offset>[:skip]`. One that names another session,
or that the record no longer continues, starts the read over (`reset`).
"""

from __future__ import annotations

import json
import os
import re
import stat
import sys
from collections import deque
from collections.abc import Callable, Generator, Iterator
from pathlib import Path
from typing import BinaryIO, NamedTuple, cast

import agent_read
import codex_record
from chat.timeline import CLEARED, COMPACTED, COMPACTION, HUB_ROLE, HUMAN, Event, Timeline, is_hub, origin_kind

LINE_MAX = 8 * 1024 * 1024  # a longer row (a pasted image) is skipped, not read
HEAD_MAX = 16 * 1024 * 1024  # how far from the start a Claude Code conversation must bind to its folder
CHUNK = 8 * 1024 * 1024  # the most bytes one later read takes; the next read goes on from there
TAIL_START, TAIL_MAX = 1024 * 1024, 32 * 1024 * 1024  # a first read looks this far back, growing x4
KINDS = {"codex": "cx3", "claude-code": "cc", "pi": "pi"}
CURSOR = re.compile(r"(cc|pi|cx3)\.([0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})\.([A-Za-z0-9_:-]{1,120})")
KEY = re.compile(r"[A-Za-z0-9_-]{1,64}")
STAMP = re.compile(r"\d{4}-\d\d-\d\dT[0-9:.]+(?:Z|[+-]\d\d:?\d\d)?")
ENTRY, WHEN = "_chat_entry", "_chat_at"  # what _pi_rows adds to a pi message: its entry's id and time
NEW_SESSION = "A new session started: what follows is the new conversation."

Make = Callable[[], Timeline]


class Record(NamedTuple):
    """A live agent's session record, as agent_read.record_path found it for that agent."""

    path: Path
    app: str
    cwd: str
    session: str


class Cursor(NamedTuple):
    """Where a read stopped: the harness's kind, the session, and an offset or the last event id."""

    kind: str
    session: str
    mark: str


class Read(NamedTuple):
    """What one read gives the window."""

    events: list[Event]
    cursor: str
    reset: bool


class _Spot:
    """The row a pass is at, and the offset just after it."""

    def __init__(self, row: dict[str, object], end: int) -> None:
        self.row, self.end = row, end


def parse(text: str) -> Cursor | None:
    """The cursor a read returned; None for none, or for anything else."""
    match = CURSOR.fullmatch(text or "")
    return Cursor(match[1], match[2], match[3]) if match else None


def read(record: Record, after: str, *, limit: int, make: Make) -> Read:
    """The record's events after the cursor `after`.

    The newest `limit` on a first read or a reset, else at most `limit` new ones; the cursor it
    returns says where the next read goes on.
    """
    given = parse(after)
    cursor = (
        given if given is not None and (given.kind, given.session) == (KINDS.get(record.app), record.session) else None
    )
    readers = {"claude-code": _claude, "pi": _pi, "codex": _codex}
    if record.app not in readers:
        raise ValueError("unsupported chat harness")
    found = readers[record.app](record, cursor, limit=limit, make=make)
    cleared = bool(found.events) and found.events[0].get("text") == CLEARED  # says it already
    if given is not None and given.session != record.session and not cleared:
        notice: Event = {"id": f"{record.session}:start", "at": "", "type": "notice", "text": NEW_SESSION}
        found = found._replace(events=[notice, *found.events])
    return found._replace(reset=found.reset or (bool(after) and cursor is None))


# --- Claude Code -------------------------------------------------------------------------------------


def _open(path: Path) -> BinaryIO:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    src = os.fdopen(fd, "rb")
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        src.close()
        raise ValueError("not a regular session record")
    return src


def _lines(src: BinaryIO, start: int) -> Iterator[tuple[int, bytes]]:
    """Each complete line from `start` and the offset after it; a line over LINE_MAX comes as b""."""
    src.seek(start)
    pos = start
    while True:
        line = src.readline(LINE_MAX)
        if line.endswith(b"\n"):
            pos += len(line)
            yield pos, line
            continue
        if len(line) < LINE_MAX:
            return  # the end, or a row the harness is still writing
        skipped = len(line)
        while not line.endswith(b"\n"):  # too long to show: skip to its end
            line = src.readline(LINE_MAX)
            skipped += len(line)
            if not line.endswith(b"\n") and len(line) < LINE_MAX:
                return
        pos += skipped
        yield pos, b""


def _rows(src: BinaryIO, start: int) -> Iterator[tuple[int, dict[str, object]]]:
    for end, line in _lines(src, start):
        row = json.loads(line) if line else {}
        if not isinstance(row, dict):
            raise TypeError("not a session entry")
        yield end, row


def _line_start(src: BinaryIO, pos: int) -> int:
    """The first line start at or after `pos`."""
    if pos <= 0:
        return 0
    src.seek(pos - 1)
    if src.read(1) == b"\n":
        return pos
    while True:
        line = src.readline(LINE_MAX)
        if not line or line.endswith(b"\n"):
            return src.tell()


def _binding(src: BinaryIO, record: Record) -> dict[str, object]:
    """The first row that ties the conversation to its folder, by claude_messages' own checks."""
    spot = _Spot({}, 0)

    def feed() -> Iterator[dict[str, object]]:
        for end, row in _rows(src, 0):
            if end > HEAD_MAX:
                return
            spot.row = row
            yield row

    for _ in agent_read.claude_messages(feed(), record.cwd, record.session):
        if agent_read.same_folder(spot.row.get("cwd"), record.cwd):
            return spot.row
    raise ValueError("no matching working folder in the Claude Code conversation")


def _aside(row: dict[str, object], session: str, timeline: Timeline, end: int) -> None:
    """Rows claude_messages passes over that the chat shows.

    A compaction, a hub message pushed in, a subagent's report, and what was queued while the agent
    was working.
    """
    if row.get("isSidechain") or row.get("sessionId") != session:
        return
    message = row.get("message")
    if row.get("type") == "system" and row.get("subtype") == "compact_boundary":
        timeline.begin(_key(row, end), _at(row))
        timeline.add("notice", text=COMPACTION)
    elif row.get("type") == "user" and row.get("isMeta") and isinstance(message, dict):
        timeline.begin(_key(row, end), _at(row))
        origin = _origin(row.get("origin"))
        if origin_kind(origin) == "peer":
            timeline.message({"role": "user", "content": message.get("content")}, origin)
        else:
            timeline.hub([t for t in agent_read.text_blocks(message.get("content")) if is_hub(t)])
    elif row.get("type") == "attachment":
        queued = _queued(row.get("attachment"))
        if queued is not None:
            timeline.begin(_key(row, end), _at(row))
            timeline.message({"role": "user", "content": queued[0]}, queued[1])


def _origin(origin: object) -> dict[str, object] | None:
    """Where Claude Code says a user row came from ({kind, ...}); None when it doesn't say."""
    return origin if isinstance(origin, dict) and isinstance(origin.get("kind"), str) else None


def _queued(attachment: object) -> tuple[object, dict[str, object]] | None:
    """What came in while the agent was working (a queued command), and where it came from.

    The owner's typing, a hub push, a peer's message or a background task's notice.

    A queued row without a stated origin is a task notice when queued as one, else not shown.
    """
    if not isinstance(attachment, dict) or attachment.get("type") != "queued_command":
        return None
    prompt, mode = attachment.get("prompt"), attachment.get("commandMode")
    if not isinstance(prompt, (str, list)) or mode not in ("prompt", "task-notification"):
        return None
    origin = _origin(attachment.get("origin"))
    if mode == "task-notification" and origin_kind(origin) in (None, HUMAN):
        origin = {"kind": "task-notification"}
    return (prompt, origin) if origin is not None else None


def _key(row: dict[str, object], end: int) -> str:
    key = row.get("uuid")
    return key if isinstance(key, str) and KEY.fullmatch(key) else f"at{end}"


def _at(row: dict[str, object]) -> str:
    stamp = row.get("timestamp")
    return stamp if isinstance(stamp, str) and STAMP.fullmatch(stamp) else ""


def _pass(
    src: BinaryIO, start: int, bound: tuple[Record, dict[str, object]], timeline: Timeline, *, limit: int, budget: int
) -> int:
    """Read rows from `start` into the timeline until it has `limit` events or `budget` bytes are read.

    `bound` is the record and its binding row. Returns the offset after the last row it took.
    """
    record, lead = bound
    spot = _Spot(lead, start)

    def feed() -> Iterator[dict[str, object]]:
        yield lead
        for end, row in _rows(src, start):
            if len(timeline.events) >= limit or spot.end - start >= budget:
                return
            spot.row, spot.end = row, end
            _aside(row, record.session, timeline, end)
            yield row

    messages = agent_read.claude_messages(feed(), record.cwd, record.session)
    next(messages)  # the binding row's own message: not this pass's
    for message in messages:
        timeline.begin(_key(spot.row, spot.end), _at(spot.row))
        timeline.message(message, _origin(spot.row.get("origin")))
    return spot.end


def _claude(record: Record, cursor: Cursor | None, *, limit: int, make: Make) -> Read:
    with _open(record.path) as src:
        size = os.fstat(src.fileno()).st_size
        bound = (record, _binding(src, record))
        offset = int(cursor.mark) if cursor is not None and cursor.mark.isdigit() else -1
        if 0 <= offset <= size and _line_start(src, offset) == offset:
            timeline = make()
            end = _pass(src, offset, bound, timeline, limit=limit, budget=CHUNK)
            return Read(timeline.events, f"cc.{record.session}.{end}", reset=False)
        window = TAIL_START
        while True:
            start = _line_start(src, size - window)
            timeline = make()
            end = _pass(src, start, bound, timeline, limit=sys.maxsize, budget=size - start)
            if len(timeline.events) >= limit or start == 0 or window >= TAIL_MAX:
                return Read(timeline.events[-limit:], f"cc.{record.session}.{end}", reset=cursor is not None)
            window = min(window * 4, TAIL_MAX)


# --- pi --------------------------------------------------------------------------------------------


def _pi_rows(rows: Iterator[dict[str, object]]) -> Iterator[dict[str, object]]:
    """The entries the chat shows, as messages pi_messages keeps.

    A hub message the bridge pushed in (core/pi/cos-bridge.ts) and a compaction become messages too;
    each message carries its entry's id and time.
    """
    for row in rows:
        kind, message = row.get("type"), row.get("message")
        if kind == "custom_message" and row.get("customType") == "cos-channel" and row.get("display") is True:
            message = {"role": HUB_ROLE, "content": row.get("content")}
        elif kind == "compaction":
            message = {"role": COMPACTED}
        elif kind != "message" or not isinstance(message, dict):
            yield row
            continue
        yield {**row, "type": "message", "message": {**message, ENTRY: row.get("id"), WHEN: row.get("timestamp")}}


def _pi_events(record: Record, make: Make) -> list[Event]:
    timeline = make()
    rows = cast("Generator[dict[str, object], None, None]", agent_read.records(record.path))
    try:
        for message in agent_read.pi_messages(_pi_rows(rows), record.cwd, record.session):
            key, when = message.get(ENTRY), message.get(WHEN)
            if not isinstance(key, str) or not KEY.fullmatch(key):
                raise ValueError("unclear pi entry id")
            timeline.begin(key, when if isinstance(when, str) and STAMP.fullmatch(when) else "")
            timeline.message(message)
    finally:
        rows.close()
    return timeline.events


def _pi(record: Record, cursor: Cursor | None, *, limit: int, make: Make) -> Read:
    events = _pi_events(record, make)
    ids = [str(e["id"]) for e in events]
    if cursor is not None and (cursor.mark == "-" or cursor.mark in ids):
        new = events[ids.index(cursor.mark) + 1 :] if cursor.mark in ids else events
        new = new[:limit]
        return Read(new, f"pi.{record.session}.{new[-1]['id'] if new else cursor.mark}", reset=False)
    newest = events[-limit:]
    return Read(newest, f"pi.{record.session}.{newest[-1]['id'] if newest else '-'}", reset=cursor is not None)


def _codex_row(timeline: Timeline, row: codex_record.Row, key: str) -> None:
    timeline.begin(key, _at(row))
    if progress := codex_record.activity(row):
        timeline.add("activity", call=progress[0], active=progress[1])
        return
    entry = codex_record.item(row)
    if tool := codex_record.step(entry):
        timeline.add("step", call=key, tool=tool.name, summary=tool.summary)
        timeline.add("step_result", call=key, status=tool.status, why="")
    elif body := codex_record.text(entry):
        role = "user" if entry["type"] == "UserMessage" else "assistant"
        if role == "user" and body.startswith("You are the installed ") and codex_record.MARKER.search(body):
            timeline.add("notice", text="Codex session started")
        else:
            timeline.message({"role": role, "content": codex_record.MARKER.sub("", body)})


def _codex(record: Record, cursor: Cursor | None, *, limit: int, make: Make) -> Read:
    """A completed call has two events. The optional suffix resumes inside that row."""
    with _open(record.path) as src:
        codex_record.validate(json.loads(src.readline(LINE_MAX)), record.cwd, record.session)
        first = src.tell()
        size = src.seek(0, 2)
        mark, _, suffix = cursor.mark.partition(":") if cursor else ("", "", "")
        start = int(mark) if mark.isdecimal() else 0
        skip = int(suffix) if suffix.isdecimal() else 0
        incremental = first <= start <= size and _line_start(src, start) == start
        if not incremental:
            start = max(first, _line_start(src, size - TAIL_MAX))
            skip = 0
        pos = start
        events: deque[Event] = deque(maxlen=limit)
        pending: dict[str, Event] = {}
        timeline = make()
        for end, row in _rows(src, start):
            _codex_row(timeline, row, f"{record.session}-{end}")
            batch = timeline.events[skip:]
            timeline.events.clear()
            if not incremental and batch and batch[0]["type"] == "activity":
                _pending(pending, batch[0])
                batch = []
            if incremental and len(batch) + len(events) > limit:
                take = limit - len(events)
                events.extend(batch[:take])
                return Read(list(events), f"cx3.{record.session}.{pos}:{skip + take}", reset=False)
            events.extend(batch)
            pos, skip = end, 0
            if incremental and (len(events) >= limit or pos - start >= CHUNK):
                break
        events.extend(pending.values())
        if not incremental and events and events[0]["type"] == "step_result":
            events.popleft()
        return Read(list(events), f"cx3.{record.session}.{pos}", bool(cursor and not incremental))


def _pending(pending: dict[str, Event], event: Event) -> None:
    """Keep only unfinished wrapper requests when opening a conversation."""
    call = str(event["call"])
    if not call:
        pending.clear()
    elif event["active"]:
        pending[call] = event
    else:
        pending.pop(call, None)
