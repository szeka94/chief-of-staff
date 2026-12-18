"""The hub's runtime envelopes and exclusive delivery claims."""

from __future__ import annotations

import fcntl
import json
import os
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any

import instance


def pid_alive(pid: int) -> bool:
    """Check that the process still exists."""
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class Spool:
    """Messages waiting for their receiver, one JSON file each, in the order they were sent."""

    def __init__(self, root: Path, *, clock: Callable[[], int]) -> None:
        self.root = root
        self.clock = clock

    def put(self, to: str, msg: dict[str, Any], *, name: str = "") -> Path:
        """Publish a message, optionally under its deterministic handoff name."""
        box = self.root / "mail" / to
        box.mkdir(parents=True, exist_ok=True)
        name = name or f"{self.clock()}-{os.getpid()}.json"
        tmp = box / f".tmp-{name}"
        tmp.write_text(json.dumps(msg, ensure_ascii=False), encoding="utf-8")
        tmp.replace(box / name)
        return box / name

    def waiting(self, _now: float) -> dict[str, list[Path]]:
        """Receiver → its messages, in spool order."""
        mail = self.root / "mail"
        if not mail.is_dir():
            return {}
        out: dict[str, list[Path]] = {}
        for box in sorted(mail.iterdir()):
            if box.is_dir():
                self.recover(box)
                if files := self.files(box):
                    out[box.name] = files
        return out

    @staticmethod
    def files(box: Path) -> list[Path]:
        """Read the unclaimed envelopes in send order."""
        return sorted(p for p in box.iterdir() if p.suffix == ".json" and not p.name.startswith("."))

    @contextmanager
    def delivery(self, box: Path) -> Iterator[bool]:
        """Keep two routes from delivering later messages around an in-flight claim."""
        with (box / ".delivery").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                yield False
                return
            yield True

    def claim(self, path: Path) -> Path | None:
        """Take one message for delivery; None when another hub took it first."""
        claimed = path.with_name(f".claim-{os.getpid()}-{path.name}")
        try:
            path.rename(claimed)
        except FileNotFoundError:
            return None
        return claimed

    def current_review(self, to: str, msg: dict[str, Any]) -> str | None:
        """Get the assigned role, empty for an obsolete review or None for unknown legacy mail."""
        request = msg.get("permission_request") or msg.get("title", "").removeprefix("Review ")
        if not isinstance(request, str) or not re.fullmatch(r"r-[a-f0-9]{32}", request):
            return None
        try:
            pending = json.loads((self.root / "requests" / f"{request}.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            return ""
        except (ValueError, UnicodeError):
            return None
        if not isinstance(pending, dict) or not isinstance(pending.get("reviewer_role"), str):
            return None
        if pending.get("state") != "pending" or pending.get("reviewer") != to:
            return ""
        return str(pending["reviewer_role"])

    def release(self, claimed: Path, retry_at: float | None = None) -> None:
        """Return a claim to the queue, optionally delaying the next attempt."""
        back = claimed.with_name(claimed.name.split("-", 2)[2])
        if retry_at is not None:
            os.utime(claimed, (retry_at, retry_at))
        claimed.rename(back)

    def recover(self, box: Path) -> None:
        """Claims of a hub that died while delivering go back in the queue."""
        for p in box.glob(".claim-*"):
            try:
                pid = int(p.name.split("-")[1])
            except (IndexError, ValueError):
                continue
            if not pid_alive(pid):
                with suppress(FileNotFoundError):
                    self.release(p)

    def mark(self, key: str) -> bool:
        """Note `key` as handled; False when it already was (by any hub)."""
        seen = self.root / "seen"
        seen.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(seen / instance.ledger_name(key), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            return False
        os.close(fd)
        return True

    def baseline(self, home: Path) -> None:
        """On a spool's first sight of a manager home, its mailbox entries count as handled already."""
        if self.mark(f"baseline:{home}"):
            for path in mailbox_entries(home):
                self.mark(str(path))


def mailbox_entries(home: Path) -> list[Path]:
    """Read the managed mailboxes under this home."""
    out: list[Path] = []
    for folder in instance.initiative_managers(home).values():
        for box in (folder / "inbox", folder / "outbox"):
            if box.is_dir():
                out += sorted(p for p in box.iterdir() if p.suffix == ".md" and not p.name.startswith("."))
    return out
