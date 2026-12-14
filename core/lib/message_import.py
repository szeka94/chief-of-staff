"""Import undelivered mailbox files once as pointers, without changing the files."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Protocol

import instance
from bus import listeners
from message_log import message_entry
from message_queue import MessageQueue, Record


def mailbox_path(home: Path, value: object) -> Path | None:
    """Recognize a record path in an initiative's legacy mailbox, not a report document."""
    if not isinstance(value, str) or not value:
        return None
    path = Path(value)
    if path.parent.name in instance.ENTRY_KINDS and path.parent.parent.parent == home / "initiatives":
        return path
    return None


def legacy_envelope(home: Path, msg: Mapping[str, object]) -> bool:
    """Identify an older spool copy now covered by the log import."""
    return "queue_id" not in msg and mailbox_path(home, msg.get("file")) is not None


def _record(path: Path) -> Record:
    inbox = path.parent.name == "inbox"
    initiative = path.parent.parent.name
    role = "manager" if inbox else "initiative-manager"
    sender = {"id": role, "role": role, "initiative": "" if inbox else initiative, "session": ""}
    try:
        meta = instance.read_entry(path, path.parent.name)
        msg = {"kind": meta["kind"], "title": meta["title"], "body": "Read the original mailbox entry."}
    except ValueError as exc:
        msg = {"kind": "message", "title": "Unreadable mailbox entry", "body": f"Read the file as it is: {exc}"}
    row = message_entry(sender, listeners.im(initiative) if inbox else listeners.MANAGER, {**msg, "file": str(path)})
    return {**row, "ts": path.stat().st_mtime}


def _undelivered(home: Path, ledger: Path) -> Iterator[Record]:
    for folder in instance.initiative_managers(home).values():
        for box in instance.ENTRY_KINDS:
            for path in sorted((folder / box).glob("[!.]*.md")):
                receipt = instance.ledger_name(f"delivered:{path.resolve()}")
                if path.is_file() and not (ledger / receipt).exists():
                    yield _record(path)


def import_mailboxes(queue: MessageQueue, spool: Path) -> None:
    """Keep each undelivered legacy entry available at its original path."""
    queue.restore_mailboxes(_undelivered(queue.home, spool / "seen"))


class _Spool(Protocol):
    root: Path

    def baseline(self, home: Path) -> None: ...


def configure_messages(home: Path, spool: _Spool, clock: Callable[[], float], *, mode: str) -> MessageQueue | None:
    """Prepare the selected transport without baselining files poised for import."""
    if mode == "log":
        queue = MessageQueue(home, clock)
        import_mailboxes(queue, spool.root)
        return queue
    spool.baseline(home)
    return MessageQueue(home, clock) if mode == "both" else None
