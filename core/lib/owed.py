"""What has waited too long for an initiative manager's session, which makes its rest suspicious.

A session that ended its turn and has nothing to do is fine, however long it rests. One that rests while something
should have woken it isn't: its hub is gone, or can't type into it. What can wait:

- a message kept for it in the manager's home (kept_messages) or in the hub's mail for its terminal;
- an entry in its inbox/ that no hub has picked up;
- a signal of its own watch that was due, or one dropped for that watch and never read;
- a message or a due signal on the bus, when the install uses it;
- a `notify_when` whose time has passed.

A timer that Claude Code itself keeps in the session can't be seen from here.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable
from pathlib import Path

import callbacks
import instance
import kept_messages
from bus import waiting
from bus.listeners import im
from bus.log import Log

PATIENCE = 900.0  # seconds: longer than a delivery with its retries takes


def _since(path: Path) -> float:
    """When it was put there; its mtime only says when a delivery is tried again."""
    try:
        return path.stat().st_ctime
    except FileNotFoundError:  # delivered meanwhile
        return math.inf


def _older(paths: Iterable[Path], before: float) -> list[Path]:
    return [path for path in paths if _since(path) < before]


def _messages(home: Path, name: str, terminal: str, hub: Path, before: float) -> str:
    kept = kept_messages.waiting(home, im(name), before=before)
    said = []
    if kept.messages or _older((hub / "mail" / terminal).glob("[!.]*.json"), before):
        said.append("a message to it is undelivered")
    if kept.broken:
        said.append(f"a kept message to it can't be read ({', '.join(path.name for path in kept.broken[:3])})")
    return " and ".join(said)


def _inbox(folder: Path, hub: Path, before: float, now: float) -> bool:
    """An entry the hub neither delivered nor took into its mail; a very old one was read before a restart."""
    seen = hub / "seen"
    for path in _older((folder / "inbox").glob("[!.]*.md"), before):
        marks = (str(path), f"delivered:{path.resolve()}")
        if now - path.stat().st_mtime < instance.STALE and not any(
            (seen / instance.ledger_name(mark)).exists() for mark in marks
        ):
            return True
    return False


def _pending(path: Path) -> list[float]:
    """When each signal its watch holds is due."""
    if not path.exists():
        return []
    try:
        return [float(row["due"]) for row in json.loads(path.read_text(encoding="utf-8"))["pending"]]
    except (ValueError, TypeError, LookupError, AttributeError, RecursionError) as exc:
        raise ValueError(f"{path}: {exc!r}") from None


def _signals(folder: Path, before: float) -> bool:
    state = folder / ".signals"
    return min(_pending(state / "state.json"), default=before) < before or bool(
        _older((state / "inbox").glob("[!.]*.json"), before)
    )


def _bus(home: Path, name: str, before: float) -> bool:
    folder = home / ".signals" / "bus"
    if not (folder / "bookmarks").is_dir():
        return False
    try:
        view = waiting.waiting(Log(folder / "log", lambda: before), folder / "bookmarks", im(name), now=before)
    except (ValueError, TypeError, LookupError, AttributeError, RecursionError) as exc:
        raise ValueError(f"{folder}, for {im(name)}: {exc!r}") from None
    return view.due or any(float(str(row["ts"])) < before for row in view.pushable_messages)


def owed(home: Path, folder: Path, terminal: str, hub: Path, now: float) -> str:
    """What the initiative manager of `folder` should have had by now, in words; "" when nothing waits.

    ValueError names a file that can't be read.
    """
    before = now - PATIENCE
    if said := _messages(home, folder.name, terminal, hub, before):
        return said
    if _inbox(folder, hub, before, now):
        return "an entry in its inbox was never delivered"
    if _signals(folder, before) or _bus(home, folder.name, before):
        return "a signal or message for it is overdue"
    if any(wait.until < before for wait in callbacks.Waits.kept(hub / "waits" / terminal).waits.values()):
        return "a notify_when of its own has run out unanswered"
    return ""
