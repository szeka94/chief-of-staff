"""One append-only sequence across UTC monthly signal and message segments."""

from __future__ import annotations

import fcntl
import gzip
import json
import os
import re
from collections.abc import Callable, Iterator, Mapping, Set
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import BinaryIO

_TYPES = ("event", "delivery", "resolve", "message", "drop", "dead", "source")


def _month(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m")


def _lines(path: Path) -> Iterator[bytes]:
    with gzip.open(path, "rb") if path.suffix == ".gz" else path.open("rb") as stream:
        for line in stream:
            if line.endswith(b"\n"):
                yield line


def _record(line: bytes) -> tuple[int, dict[str, object]]:
    record: dict[str, object] = json.loads(line)
    seq = record["seq"]
    if type(seq) is not int or seq < 1:
        raise ValueError("invalid log sequence")
    return seq, record


def _trim_partial(stream: BinaryIO) -> None:
    """Discard only an unfinished final record before appending another one."""
    end = stream.seek(0, os.SEEK_END)
    pos = end
    while pos:
        start = max(0, pos - 4096)
        stream.seek(start)
        newline = stream.read(pos - start).rfind(b"\n")
        if newline >= 0:
            pos = start + newline + 1
            break
        pos = start
    if pos != end:
        stream.truncate(pos)


class Log:
    """A per-install log with a shared sequence and an injected clock."""

    def __init__(self, folder: Path, clock: Callable[[], float]) -> None:
        self._folder = folder
        self._clock = clock

    @contextmanager
    def _locked(self, *, write: bool) -> Iterator[bool]:
        path = self._folder / "append.lock"
        if write:
            self._folder.mkdir(parents=True, exist_ok=True)
        try:
            stream = path.open("ab")
        except FileNotFoundError:
            if write:
                raise
            yield False
            return
        with stream:
            fcntl.flock(stream, fcntl.LOCK_EX if write else fcntl.LOCK_SH)
            yield True

    def _head(self) -> int:
        try:
            return int((self._folder / "head").read_text(encoding="ascii"))
        except FileNotFoundError:
            # An absent counter must not cause reuse if segments already exist.
            return max((seq for path in self.segments() for seq, _ in map(_record, _lines(path))), default=0)

    def append(self, entry: Mapping[str, object]) -> int:
        """Append one complete JSON line and return its reserved sequence number."""
        if entry.get("type") not in _TYPES:
            raise ValueError("invalid log entry type")
        ts = entry["ts"] if "ts" in entry else self._clock()
        if not isinstance(ts, (int, float)) or isinstance(ts, bool):
            raise TypeError("log timestamp must be numeric")
        path = self._folder / f"{_month(ts)}.jsonl"
        with self._locked(write=True):
            seq = self._head() + 1
            record = {**entry, "seq": seq, "ts": float(ts)}
            line = (json.dumps(record, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n").encode()
            # Reserve first so an interrupted write can leave a gap but never reuse a sequence.
            tmp = self._folder / "head.tmp"
            tmp.write_text(f"{seq}\n", encoding="ascii")
            tmp.replace(self._folder / "head")
            with path.open("a+b", buffering=0) as stream:
                _trim_partial(stream)
                if os.write(stream.fileno(), line) != len(line):
                    raise OSError("short log append")
        return seq

    def read(
        self, after_seq: int = 0, *, limit: int | None = None, include_seqs: Set[int] | None = None
    ) -> list[dict[str, object]]:
        """Read in sequence order, also selecting explicitly included older sequences."""
        if limit is not None and limit < 0:
            raise ValueError("limit cannot be negative")
        included = include_seqs or frozenset()
        with self._locked(write=False) as exists:
            if not exists:
                return []
            records = {
                seq: record
                for path in self.segments()
                for seq, record in map(_record, _lines(path))
                if seq > after_seq or seq in included
            }
        return [records[seq] for seq in sorted(records)[:limit]]

    def tail_seq(self) -> int:
        """Return the durable sequence high-water mark, or zero for an empty log."""
        with self._locked(write=False) as exists:
            return self._head() if exists else 0

    def segments(self) -> list[Path]:
        """List the plain and compressed monthly segments, ordered by name."""
        return sorted(
            path
            for path in self._folder.glob("*.jsonl*")
            if re.fullmatch(r"[0-9]{4}-(?:0[1-9]|1[0-2])\.jsonl(?:\.gz)?", path.name)
        )

    def compress_closed_months(self, now: float | None = None) -> list[Path]:
        """Compress past UTC months under the same lock used to append."""
        current = _month(self._clock() if now is None else now)
        with self._locked(write=True):
            return [_compress(path) for path in self.segments() if path.suffix == ".jsonl" and path.stem < current]


def _compress(plain: Path) -> Path:
    target = plain.with_suffix(".jsonl.gz")
    tmp = target.with_suffix(".tmp")
    with gzip.open(tmp, "wb") as stream:
        # A late entry can add a new plain segment for an already compressed month.
        # Deduplication also makes a retry safe if the previous unlink was interrupted.
        seen: set[int] = set()
        paths = (target, plain) if target.exists() else (plain,)
        for path in paths:
            for line in _lines(path):
                seq, _ = _record(line)
                if seq not in seen:
                    stream.write(line)
                    seen.add(seq)
    tmp.replace(target)
    plain.unlink()
    return target
