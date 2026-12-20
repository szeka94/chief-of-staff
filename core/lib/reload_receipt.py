"""Durable reload receipts and the fleet lock shared with the host launcher."""

from __future__ import annotations

import fcntl
import json
import os
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any

import hub
import initiative
from herdr import Herdr, HerdrError

Json = dict[str, Any]
TOOLS_LABEL = "cos.reload.tools"


class ReloadError(ValueError):
    """The reload cannot safely proceed."""


def receipt_path(home: Path, name: str) -> Path:
    """Use one receipt per role and initiative within the manager home."""
    if name and not initiative.NAME.fullmatch(name):
        raise ReloadError("invalid initiative name")
    return home / ".signals" / "reload" / (f"initiative-{name}.json" if name else "manager.json")


def read(path: Path) -> Json:
    """Read the entire receipt or an empty record before the first attempt."""
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(record, dict):
        raise ReloadError("invalid reload receipt")
    return record


def status(home: Path, name: str) -> Json:
    """Return the last receipt for the exact manager or initiative manager."""
    record = read(receipt_path(home, name))
    if record.get("state") in {"closing", "opening"}:
        return {**record, "state": "unknown", "phase": record["state"]}
    return record or {"state": "none", "role": hub.INITIATIVE_MANAGER if name else hub.MANAGER, "initiative": name}


def save(path: Path, record: Json, state: str, **fields: object) -> None:
    """Commit the next state before proceeding with the corresponding operation."""
    updated = {**record, **fields, "state": state}
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as out:
        tmp = Path(out.name)
        try:
            json.dump(updated, out)
            out.flush()
            os.fsync(out.fileno())
            tmp.replace(path)
            fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            tmp.unlink(missing_ok=True)
    record.update(updated)


@contextmanager
def fleet_lock(
    home: Path, clock: Callable[[], float], sleep: Callable[[float], None], *, handoff: bool
) -> Iterator[None]:
    """Hold the shared lock on a stable inode for the duration of a reload."""
    path = home / ".cache" / "cos-fleet.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as out:
        deadline = clock() + 5 if handoff else 0
        while True:
            try:
                fcntl.flock(out, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if clock() >= deadline:
                    raise ReloadError("the fleet lock is busy") from None
                sleep(0.05)
        yield


def report_tools(
    ui: Herdr,
    terminal: str,
    pid: int,
    role: str,
    home: Path,
    names: list[str],
) -> None:
    """Cache a flushed tools/list response on that hub's terminal registration."""
    if role not in {hub.MANAGER, hub.INITIATIVE_MANAGER} or not terminal:
        return
    with suppress(OSError, HerdrError):
        labels = ui.labels_of(terminal)
        if labels.get("cos.pid") == str(pid) and labels.get("cos.role") == role:
            ui.label(
                terminal,
                {
                    TOOLS_LABEL: json.dumps(
                        {
                            "pid": pid,
                            "role": role,
                            "home": str(home),
                            "names": names,
                        },
                        separators=(",", ":"),
                    )
                },
            )
