"""Deliver opted-in log messages through the runtime spool, with durable positions."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Protocol, cast

import agent_record
from bus import bookmarks, listeners
from bus.connector import claim_lock, render_message
from bus.log import Log
from message_log import Identity, listener, message_entry, reply_line, sender_fields

Record = dict[str, object]
_ONE_DAY = 86400


class Transport(Protocol):
    """The runtime spool's named publication and mailbox ledger."""

    root: Path

    def put(self, to: str, msg: dict[str, str], *, name: str = "") -> Path:
        """Publish one envelope atomically."""
        ...

    def mark(self, key: str) -> bool:
        """Mark a legacy mailbox file as delivered."""
        ...


class LivePeer(Identity, Protocol):
    """A terminal advertising how it receives messages."""

    hub: str


def addresses(agents: Iterable[LivePeer]) -> dict[str, str]:
    """Select the registered terminal first if two live peers share an address."""
    peers = sorted(agents, key=lambda agent: bool(agent.hub), reverse=True)
    return {name: peer.id for peer in reversed(peers) if (name := listener(peer)) is not None}


def _seq(row: Record) -> int:
    return cast(int, row["seq"])


def _addressed(row: Record, address: str) -> bool:
    cc = row.get("cc")
    return row["to"] == address or (isinstance(cc, list) and address in cc)


def _unread(rows: Sequence[Record], mark: bookmarks.Bookmark, address: str) -> list[Record]:
    dead = {row["event_id"] for row in rows if row["type"] == "dead" and row.get("to") == address}
    return [
        row
        for row in rows
        if row["type"] == "message"
        and _addressed(row, address)
        and row["id"] not in dead
        and (_seq(row) > mark.messages or _seq(row) in mark.held_messages)
    ]


def _sender_address(sender: object) -> str | None:
    if isinstance(sender, str):
        return sender if listeners.is_valid(sender) else None
    if not isinstance(sender, dict):
        return None
    role, initiative, session = sender["role"], sender["initiative"], sender["session"]
    if role == "manager":
        return listeners.MANAGER
    address = f"im.{initiative}" if role == "initiative-manager" else f"agent.{session}"
    return address if listeners.is_valid(address) else None


def _envelope(row: Record, address: str, live: Mapping[str, str]) -> dict[str, str]:
    sender = row["from"]
    origin = _sender_address(sender)
    sender_id = str(sender["id"]) if isinstance(sender, dict) else str(sender)
    role = str(sender["role"]) if isinstance(sender, dict) else str(row.get("from_role", ""))
    msg = {field: str(row.get(field, "")) for field in ("kind", "title", "body", "file")}
    msg.update(
        queue_listener=address,
        queue_seq=str(row["seq"]),
        queue_id=str(row["id"]),
        to=live[address],
        **{"from": live.get(origin or "", sender_id), "from_desc": role},
    )
    _format_reply(row, address, msg, origin=origin, live=live)
    return msg


def _format_reply(
    row: Record,
    address: str,
    msg: dict[str, str],
    *,
    origin: str | None,
    live: Mapping[str, str],
) -> None:
    if msg["kind"] == "undelivered":
        return
    if row["to"] != address:
        msg.update(kind="fyi", body=f"Copy of what {msg['from']} sent the manager:\n\n{msg['body']}")
    elif row.get("cc"):
        msg["reply_hint"] = "Your initiative manager has a copy. Answer through it unless it is down."
        return
    if origin not in live:
        msg["reply_hint"] = "The sender is not reachable on this terminal address."


def _display(row: Record, address: str) -> str:
    sender = row["from"]
    shown = {**row, "from": sender.get("id") if isinstance(sender, dict) else sender}
    if row["to"] != address and row["kind"] != "undelivered":
        shown.update(kind="fyi", body=f"Copy of what {shown['from']} sent the manager:\n\n{row['body']}")
    return "\n".join([render_message(shown), *reply_line(shown)])


def _mark_file(spool: Transport, row: Mapping[str, object]) -> None:
    file = _mailbox_file(row)
    if isinstance(file, str) and file:
        spool.mark(f"delivered:{Path(file).resolve()}")


def _mailbox_file(row: Mapping[str, object]) -> object:
    return row.get("mailbox", row.get("file"))


def open_tasks(rows: Iterable[Record], listener: str | None = None) -> list[Record]:
    """Project tasks by primary recipient, closing them on a later report back to their sender."""
    tasks: dict[tuple[object, object, object], Record] = {}
    for row in rows:
        if row["type"] != "message":
            continue
        origin, target = _sender_address(row["from"]), row["to"]
        if row["kind"] == "task" and "mailbox" in row and row.get("file") and (listener is None or target == listener):
            tasks[(origin, target, row["file"])] = row
        elif row["kind"] == "report" and row.get("re"):
            tasks.pop((target, origin, row["re"]), None)
    return list(tasks.values())


class MessageQueue:
    """One install's log and message positions; signals use the other cursor."""

    def __init__(self, home: Path, now: Callable[[], float]) -> None:
        self.home = home
        self.folder = home / ".signals" / "bus"
        self.marks = self.folder / "bookmarks"
        self.agents = self.folder / "agents"
        self.log = Log(self.folder / "log", now)
        self.now = now

    def append(self, row: Record, *, mailbox: bool = False) -> None:
        """Register addresses before writing; ingest a hand-written mailbox file only once."""
        with claim_lock(self.folder):
            if mailbox and any(
                prev["type"] == "message" and _mailbox_file(prev) == _mailbox_file(row) for prev in self.log.read()
            ):
                return
            self._append(row)

    def ingest_file(self, path: Path, meta: Mapping[str, str], sender: Identity | None) -> None:
        """Queue a hand-written mailbox entry with the same addresses as a hub send."""
        inbox = path.parent.name == "inbox"
        initiative = path.parent.parent.name
        role = "manager" if inbox else "initiative-manager"
        origin = sender_fields(sender, role, "")
        if sender is None:
            origin.update(role=role, initiative="" if inbox else initiative)
        msg = {**meta, "body": path.read_text(encoding="utf-8").split("---", 2)[-1].strip(), "file": str(path)}
        self.append(message_entry(origin, listeners.im(initiative) if inbox else listeners.MANAGER, msg), mailbox=True)

    def restore_mailboxes(self, entries: Iterable[Record]) -> None:
        """Import once per install, reusing any legacy file the queue already owes."""
        done = self.folder / "mailboxes-imported"
        if done.is_file():
            return
        with claim_lock(self.folder):
            if done.is_file():
                return
            rows, tail = self.log.read(), self.log.tail_seq()
            pending: dict[str, set[object]] = {}
            for row in entries:
                address = cast(str, row["to"])
                if address not in pending:
                    mark = bookmarks.get(self.marks, address, tail)
                    pending[address] = {_mailbox_file(prev) for prev in _unread(rows, mark, address)}
                if row["file"] not in pending[address]:
                    self._append(row)
                    pending[address].add(row["file"])
            done.touch()

    def _append(self, row: Record) -> None:
        tail = self.log.tail_seq()
        for address in (row["to"], *cast("list[str]", row["cc"])):
            if isinstance(address, str):
                bookmarks.ensure(self.marks, address, tail)
        self.log.append(row)

    def unread(self, address: str) -> list[Record]:
        """Inspect unread messages without creating or moving a bookmark."""
        return _unread(self.log.read(), bookmarks.get(self.marks, address, self.log.tail_seq()), address)

    def open_tasks(self, address: str | None = None) -> list[Record]:
        """Read open tasks independently of delivery and bookmarks."""
        return open_tasks(self.log.read(), address)

    def recorded_waiting(self, initiative: str | None) -> dict[str, int]:
        """Count unread messages by recorded worker session, optionally scoped to an initiative."""
        rows = self.log.read()
        tail = rows[-1]["seq"] if rows else 0
        counts = {}
        for address in sorted(_worker_addresses(rows)):
            mark = bookmarks.get(self.marks, address, cast(int, tail))
            count = len(_unread(rows, mark, address))
            if not count:
                continue
            session = listeners.parse(address).session_id
            try:
                record = agent_record.load(self.home, session)
            except ValueError:
                continue
            if initiative is None or initiative == record["initiative"]:
                counts[session] = count
        return counts

    def take(self, address: str, spool: Transport) -> list[str]:
        """Return all unread messages, including reports, while advancing only messages."""
        bookmarks.ensure(self.marks, address, self.log.tail_seq())
        with bookmarks.lock(self.marks, address):
            rows = self.unread(address)
            text = [_display(row, address) for row in rows]
            for row in rows:
                _mark_file(spool, row)
            if rows:
                bookmarks.advance(self.marks, address, "messages", seq=_seq(rows[-1]), clear_held=True)
            return text

    def handoff(self, live: Mapping[str, str], spool: Transport, *, only: Iterable[str] | None = None) -> None:
        """Publish each unread non-report once into its current terminal's runtime spool."""
        tail, rows = self.log.tail_seq(), self.log.read()
        for address in live if only is None else only:
            terminal = live.get(address)
            if terminal is None:
                continue
            bookmarks.ensure(self.marks, address, tail)
            with bookmarks.lock(self.marks, address):
                box = spool.root / "mail" / terminal
                mark = bookmarks.get(self.marks, address)
                for row in _unread(rows, mark, address):
                    if row["kind"] == "report":
                        continue
                    # The name is the handoff ledger: a crash leaves a whole file or no handoff.
                    name = f"queue-{_seq(row):020d}.json"
                    if not (box / name).exists() and not next(box.glob(f".claim-*-{name}"), None):
                        spool.put(terminal, _envelope(row, address, live), name=name)

    def transmit(
        self, msg: dict[str, str], address: str | None, spool: Transport, push: Callable[[], None]
    ) -> bool | None:
        """Acknowledge only after transport succeeds; None means wait behind an older message."""
        if address is None or address != msg["queue_listener"]:
            return False  # The log still owes it to the original listener, not this terminal.
        seq = int(msg["queue_seq"])
        with bookmarks.lock(self.marks, address):
            rows = self.unread(address)
            head = next((row for row in rows if row["kind"] != "report"), None)
            if head is None or not any(_seq(row) == seq for row in rows):
                return False  # A read or previous delivery has already cleared this file.
            if _seq(head) != seq:
                return None
            push()
            _mark_file(spool, head)
            held = [_seq(row) for row in rows if _seq(row) < seq and row["kind"] == "report"]
            bookmarks.advance(self.marks, address, "messages", seq=seq, add_held=held)
            return True

    def expire(self, live: Iterable[str]) -> None:
        """Retire messages stranded at closed worker sessions and queue a notice."""
        active = set(live)
        with claim_lock(self.folder):
            for address in active:
                if address.startswith("agent."):
                    self._observe_live(address)
            rows = self.log.read()
            for address in _worker_addresses(rows) - active:
                if self._expire_worker(address, rows):
                    rows = self.log.read()
            self._notify_dead(rows)

    def _expire_worker(self, address: str, rows: Sequence[Record]) -> bool:
        with bookmarks.lock(self.marks, address):
            mark = bookmarks.get(self.marks, address, self.log.tail_seq())
            unread = _unread(rows, mark, address)
            if not unread:
                return False
            cutoff = self.now() - _ONE_DAY
            if self._offline_since(address) > cutoff:
                return False
            for row in unread:
                self.log.append(
                    {
                        "type": "dead",
                        "event_id": row["id"],
                        "to": address,
                        "reason": "the worker session did not come back within a day",
                        "detail": row["title"],
                    }
                )
            return True

    def _observe_live(self, address: str) -> None:
        # A record survives resume. Remember that this close no longer describes the next exit.
        closed_at = self._closed_at(address)
        if closed_at is not None:
            path = self.agents / f"{address}.resumed"
            if _read_time(path) != closed_at:
                _write_time(path, closed_at)
        (self.agents / f"{address}.offline").unlink(missing_ok=True)

    def _closed_at(self, address: str) -> float | None:
        try:
            return agent_record.load(self.home, listeners.parse(address).session_id)["closed_at"]
        except ValueError:
            return None

    def _offline_since(self, address: str) -> float:
        closed_at = self._closed_at(address)
        if closed_at is not None and closed_at != _read_time(self.agents / f"{address}.resumed"):
            return closed_at
        path = self.agents / f"{address}.offline"
        since = _read_time(path)
        if since is None:
            since = self.now()
            _write_time(path, since)
        return since

    def _notify_dead(self, rows: Sequence[Record]) -> None:
        # If the hub stopped after appending a dead entry, the next pass still owes its notice.
        messages = {row["id"]: row for row in rows if row["type"] == "message"}
        for dead in rows:
            if dead["type"] != "dead" or "to" not in dead:
                continue
            row = messages.get(dead["event_id"])
            notice_id = f"dead-{dead['event_id']}"
            if row is not None and row["kind"] != "undelivered" and notice_id not in messages:
                self._append(_dead_notice(row, dead, notice_id))


def _dead_notice(row: Record, dead: Record, notice_id: str) -> Record:
    sender = _sender_address(row["from"])
    msg = {
        "kind": "undelivered",
        "title": f"to {dead['to']}: {row['title']}",
        "body": f"Not delivered: {dead['reason']}. It said:\n\n{row['body']}",
    }
    cc = (sender,) if sender and sender not in (listeners.MANAGER, dead["to"]) else ()
    notice = message_entry({"id": "hub", "role": "hub", "initiative": "", "session": ""}, listeners.MANAGER, msg, cc=cc)
    return {**notice, "id": notice_id}


def _worker_addresses(rows: Sequence[Record]) -> set[str]:
    found: set[str] = set()
    for row in rows:
        if row["type"] == "message":
            addresses = (row.get("to"), *cast("list[str]", row.get("cc", [])))
            found.update(a for a in addresses if isinstance(a, str) and _worker_address(a))
    return found


def _worker_address(address: str) -> bool:
    return address.startswith("agent.") and listeners.is_valid(address)


def _read_time(path: Path) -> float | None:
    try:
        return float(path.read_text(encoding="ascii"))
    except FileNotFoundError:
        return None


def _write_time(path: Path, stamp: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(str(stamp), encoding="ascii")
    tmp.replace(path)
