"""Project decision messages to Attention independently of message delivery."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime
from pathlib import Path
from typing import cast

import attention
import dispatch
from bus import listeners
from bus.connector import claim_lock
from bus.log import Log
from message_import import mailbox_path
from message_queue import Record


def _initiative(row: Record) -> str:
    if row["type"] != "message" or row["to"] != listeners.MANAGER or row["kind"] != "decision":
        return ""
    sender = row["from"]
    if isinstance(sender, dict) and sender.get("role") == "initiative-manager":
        return str(sender["initiative"])
    return ""


def _key(row: Record, legacy: Path | None) -> str:
    if legacy is not None:
        # A decision already raised from this outbox file keeps its Attention identity.
        slug = "-".join(re.findall(r"[a-z0-9]+", legacy.stem.lower()))
        return f"decision-{slug}"[:64].rstrip("-")
    return "decision-" + hashlib.sha256(str(row["id"]).encode()).hexdigest()[:48]


def _raise(home: Path, queue: Path, row: Record, initiative: str, *, now: datetime) -> str | None:
    legacy = mailbox_path(home, row.get("mailbox", row.get("file")))
    key = _key(row, legacy)
    ident = attention.item_id(initiative, key)
    if attention.path_of(queue, ident).exists() or next((queue / attention.CLOSED).glob(f"{ident}-*.md"), None):
        return None
    file = str(row.get("file", ""))
    body = str(row["body"])
    title = " ".join(str(row["title"]).split())[: attention.TITLE_MAX] or "Decision for the owner"
    if file and not Path(file).is_file():
        body = f"{body}\n\n(The referenced file is no longer there: {file}.)"
        file = ""
    fields = {
        "key": key,
        "kind": "decision",
        "title": title,
        "about": attention.first_paragraph(body) or title,
        "decide": title,
        "body": body,
        "file": file,
    }
    raiser = {
        "initiative": initiative,
        "role": "initiative-manager",
        "raised_by_desc": f"initiative manager of {initiative}",
        "source": str(legacy or row["id"]),
    }
    attention.raise_item(queue, fields, raiser, now.replace(tzinfo=None))
    return ident


def raise_decisions(home: Path, after: int, now: datetime, *, herdr: object = None, spool: object = None) -> int:
    """Raise new decisions once and return the source's independent scan position."""
    folder = home / ".signals" / "bus"
    queue = attention.queue_dir(home)
    for row in Log(folder / "log", now.timestamp).read(after):
        if initiative := _initiative(row):
            with claim_lock(folder):
                ident = _raise(home, queue, row, initiative, now=now)
            # A dispatcher can answer immediately, constructing a hub that takes this lock.
            if ident is not None:
                dispatch.run(home, queue, ident, herdr, spool)
        after = cast(int, row["seq"])
    return after
