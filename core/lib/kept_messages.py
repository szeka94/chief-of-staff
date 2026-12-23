"""Messages to a manager that have no other record, kept in the home until they reach its session.

The spool is one folder per machine, found from the environment: a message put in another folder looks
queued and is read by nobody. So the hub also writes it here, in the manager's home, which both sides
are given by name, and delivery takes it away again. What stays becomes a signal line for the receiver
(core/sources/undelivered.py), and `read_messages` shows it.

    <home>/.signals/undelivered/<manager | im.shop>/<time>-<pid>.json
"""

from __future__ import annotations

import json
import math
import os
from collections import Counter
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import NamedTuple

RECEIPT = "receipt"  # the message's key that names its file here
FIELDS = ("from", "from_desc", "to", "kind", "title", "body", "sent")
URGENT = ("escalation", "refused")


def _root(home: Path) -> Path:
    return home / ".signals" / "undelivered"


def keep(home: Path, address: str, msg: Mapping[str, str], clock: Callable[[], int]) -> dict[str, str]:
    """Write the message down for this receiver and return it with the name of its file."""
    name = f"{address}/{clock()}-{os.getpid()}.json"
    path = _root(home) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}")
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as out:
        json.dump(msg, out, ensure_ascii=False)
    tmp.replace(path)
    return {**msg, RECEIPT: name}


def files(home: Path, address: str) -> list[Path]:
    """What this receiver has not had yet, oldest first."""
    return sorted(path for path in (_root(home) / address).glob("*.json") if not path.name.startswith("."))


class Waiting(NamedTuple):
    """What a receiver has not had: its messages by file, and the files that hold none."""

    messages: dict[Path, dict[str, str]]
    broken: list[Path]


def _message(path: Path, before: float) -> dict[str, str] | None:
    """The message in this file: None when it holds none, empty when it is newer or gone."""
    try:
        if path.stat().st_mtime >= before:
            return {}
        msg = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (ValueError, RecursionError):
        return None
    return msg if isinstance(msg, dict) and all(isinstance(msg.get(key), str) for key in FIELDS) else None


def waiting(home: Path, address: str, *, before: float = math.inf) -> Waiting:
    """Everything written before this time, in the order to read it.

    What is urgent comes first; then each sender's first message, each one's second, and so on, so that
    nobody's many messages hide another's. One delivered meanwhile is skipped.
    """
    read = {path: _message(path, before) for path in files(home, address)}
    messages = {path: msg for path, msg in read.items() if msg}
    broken = [path for path, msg in read.items() if msg is None]
    turn: Counter[tuple[bool, str]] = Counter()
    order = {}
    for path, msg in messages.items():
        who = (msg["kind"] not in URGENT, msg["from"])
        order[path] = (who[0], turn[who], path.name)
        turn[who] += 1
    return Waiting({path: messages[path] for path in sorted(messages, key=order.__getitem__)}, broken)


def _path(home: Path, msg: Mapping[str, str]) -> Path | None:
    address, _, name = msg.get(RECEIPT, "").rpartition("/")
    return _root(home) / Path(address).name / Path(name).name if name else None


def taken(home: Path, msg: Mapping[str, str]) -> bool:
    """Whether its receiver has read it already, so that delivering it would repeat it."""
    path = _path(home, msg)
    return path is not None and not path.exists()


def delivered(home: Path, msg: Mapping[str, str]) -> None:
    """It is in its receiver's session."""
    if path := _path(home, msg):
        path.unlink(missing_ok=True)


def take(path: Path) -> None:
    """Its receiver reads it now."""
    path.unlink(missing_ok=True)
