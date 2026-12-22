"""What `read_messages` shows of a mailbox: new work whole, the rest as a line that names its file.

Nothing records that an entry was handled (the journal says so, in words). So an entry is new while
it is recent, not a quiet report, and neither delivered by the hub nor passed on by the signal watch.
The newest of those are whole. Any other is a line with its title and path, and a new one is never
left out.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path

import instance

RECENT = 3 * 24 * 3600  # seconds: an entry sent before a weekend is still whole after it
_STAMP = re.compile(r"\d{4}-\d{2}-\d{2}-\d{4}(?=-)")
_HEADING = (
    "## Earlier mailbox entries, newest first\n"
    "If your journal doesn't say what became of one, read its file. NEW: not delivered to you before."
)


def sent_at(path: Path) -> float:
    """When an entry was written: the time in its name, or the file's own for a name without one."""
    if found := _STAMP.match(path.name):
        try:
            return datetime.strptime(found[0], "%Y-%m-%d-%H%M").astimezone().timestamp()
        except ValueError:
            pass
    return path.stat().st_mtime


def entries(boxes: Iterable[Path]) -> list[Path]:
    """The mailbox files, newest first."""
    found = [
        path
        for box in boxes
        if box.is_dir()
        for path in box.iterdir()
        if path.suffix == ".md" and not path.name.startswith(".")
    ]
    return sorted(found, key=lambda path: (sent_at(path), path.name), reverse=True)


def _about(path: Path) -> tuple[str, str]:
    try:
        meta = instance.read_entry(path, path.parent.name)
    except (KeyError, ValueError):  # written by hand, without the format
        return "", ""
    return meta["kind"], meta["title"]


def _passed_on(box: Path) -> set[str]:
    """The entries the signal watch gave their receiver; unlike the hub's notes, kept when the machine restarts.

    An initiative manager's own watch reads its inbox, the manager's watch every outbox.
    """
    inbox = box.name == "inbox"
    home = box.parent if inbox else box.parents[2]
    source = "initiative_inbox" if inbox else "initiative_reports"
    try:
        memory = json.loads((home / ".signals/state.json").read_text(encoding="utf-8"))["sources"][source]["memory"]
        return set((memory if inbox else memory[box.parent.name])["seen"])
    except (OSError, ValueError, KeyError, TypeError):
        return set()  # no watch yet, or its state can't be read: the entry counts as new


def render(boxes: Iterable[Path], *, limit: int, now: float, whole: bool = False) -> list[str]:
    """The newest `limit` entries and every new one; `whole` shows the newest in full, new or not."""
    boxes = list(boxes)
    full: list[str] = []
    lines: list[str] = []
    passed = {box: _passed_on(box) for box in boxes}
    for index, path in enumerate(entries(boxes)):
        kind, title = _about(path)
        quiet = kind in instance.QUEUED.get(path.parent.name, ())
        new = (
            not quiet
            and now - sent_at(path) <= RECENT
            and path.name not in passed[path.parent]
            and not instance.delivered(path)
        )
        if (new and len(full) < limit) or (whole and index < limit):
            full.append(f"## {path}\n{path.read_text(encoding='utf-8').strip()}")
        elif new or index < limit:
            lines.append(f"- {'NEW ' if new else ''}{kind or 'note'}: {title or path.stem} → {path}")
    return [*full, *(["\n".join([_HEADING, *lines])] if lines else [])]
