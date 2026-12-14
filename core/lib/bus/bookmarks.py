"""Two durable cursors per listener and separate session heartbeats."""

from __future__ import annotations

import fcntl
import json
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from bus.listeners import OWNER, is_valid


@dataclass(frozen=True)
class Bookmark:
    """Positions and quiet entries held back from channel pushes."""

    signals: int = 0
    messages: int = 0
    held_signals: tuple[int, ...] = ()
    held_messages: tuple[int, ...] = ()
    signals_pos: tuple[str, int] | None = None


@dataclass(frozen=True)
class Heartbeat:
    """A session's pid, heartbeat timestamp and delivery mode."""

    pid: int
    now: float
    terminal: str
    hub: str


def _path(folder: Path, listener: str, suffix: str) -> Path:
    if listener != OWNER and not is_valid(listener):
        raise ValueError(f"invalid bookmark address: {listener!r}")
    return folder / f"{listener}.{suffix}"


@contextmanager
def lock(folder: Path, listener: str) -> Iterator[None]:
    """Serialize a listener's read, push and bookmark update across processes."""
    path = _path(folder, listener, "lock")
    folder.mkdir(parents=True, exist_ok=True)
    with path.open("ab") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield


def _write(path: Path, value: dict[str, object]) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, allow_nan=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def _read(path: Path) -> Bookmark:
    record = json.loads(path.read_text(encoding="utf-8"))
    pos = record.get("signals_pos")
    return Bookmark(
        record["signals"],
        record["messages"],
        tuple(record.get("held_signals", ())),
        tuple(record.get("held_messages", ())),
        (pos[0], pos[1]) if pos is not None else None,
    )


def _save(path: Path, mark: Bookmark) -> Bookmark:
    value = asdict(mark)
    if mark.signals_pos is None:
        del value["signals_pos"]
    _write(path, value)
    return mark


def ensure(folder: Path, listener: str, tail_seq: int) -> Bookmark:
    """Register a listener at the given log tail, without changing an existing mark."""
    path = _path(folder, listener, "json")
    with lock(folder, listener):
        try:
            return _read(path)
        except FileNotFoundError:
            return _save(path, Bookmark(tail_seq, tail_seq))


def get(folder: Path, listener: str, default_seq: int = 0) -> Bookmark:
    """Read the mark or return the supplied defaults without registering a listener."""
    try:
        return _read(_path(folder, listener, "json"))
    except FileNotFoundError:
        return Bookmark(default_seq, default_seq)


def advance(
    folder: Path,
    listener: str,
    kind: str,
    *,
    seq: int,
    add_held: Sequence[int] = (),
    clear_held: bool = False,
) -> Bookmark:
    """Move one cursor forward and update its held list while the caller holds lock."""
    if kind not in ("signals", "messages"):
        raise ValueError(f"invalid bookmark kind: {kind!r}")
    mark = get(folder, listener)
    if kind == "signals":
        cursor = max(mark.signals, seq)
        held = _held(mark.held_signals, add_held, clear=clear_held)
        pos = mark.signals_pos if cursor == mark.signals else None
        mark = replace(mark, signals=cursor, held_signals=held, signals_pos=pos)
    else:
        held = _held(mark.held_messages, add_held, clear=clear_held)
        mark = replace(mark, messages=max(mark.messages, seq), held_messages=held)
    return _save(_path(folder, listener, "json"), mark)


def _held(old: Sequence[int], added: Sequence[int], *, clear: bool) -> tuple[int, ...]:
    return tuple(sorted(set(() if clear else old).union(added)))


def write_heartbeat(folder: Path, listener: str, beat: Heartbeat) -> None:
    """Publish a whole heartbeat in the injected listeners folder."""
    if not is_valid(listener):
        raise ValueError(f"invalid heartbeat listener: {listener!r}")
    with lock(folder, listener):
        _write(
            _path(folder, listener, "json"),
            {"pid": beat.pid, "ts": beat.now, "terminal": beat.terminal, "hub": beat.hub},
        )


def remove_heartbeat(folder: Path, listener: str) -> None:
    """Remove a listener's heartbeat, leaving its bookmark untouched."""
    if not is_valid(listener):
        raise ValueError(f"invalid heartbeat listener: {listener!r}")
    with lock(folder, listener):
        _path(folder, listener, "json").unlink(missing_ok=True)


def _live(path: Path, since: float, alive: Callable[[int], bool]) -> bool:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return False
    if not isinstance(data, dict):
        return False
    pid, ts = data.get("pid"), data.get("ts")
    return type(pid) is int and pid > 0 and isinstance(ts, (int, float)) and ts >= since and alive(pid)


def live_listeners(folder: Path, now: float, alive: Callable[[int], bool], *, max_age: float = 30.0) -> set[str]:
    """Return listeners with a fresh heartbeat and a live pid."""
    return {path.stem for path in folder.glob("*.json") if is_valid(path.stem) and _live(path, now - max_age, alive)}
