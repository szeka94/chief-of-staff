"""Read shipped migrations and apply automatic steps from a selected home."""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from typing import Protocol, cast

from .version import parse

_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
_CHECK_TIMEOUT = 30
_APPLY_TIMEOUT = 300


@dataclass(frozen=True)
class Migration:
    """One shipped step and the check that says it no longer needs doing."""

    id: str
    version: str
    kind: str
    done_when: str
    apply: str = ""
    question: str = ""
    why: str = ""
    recommended: str = ""
    record_to: str = ""


@dataclass(frozen=True)
class Report:
    """The automatic steps completed, and the first step that failed, if any."""

    applied: tuple[str, ...]
    failed: str | None = None
    error: str = ""


class Runner(Protocol):
    """Run one trusted shell command with supplied working directory and environment."""

    def __call__(
        self,
        args: list[str],
        /,
        *,
        cwd: Path,
        env: Mapping[str, str] | None,
        timeout: int,
    ) -> subprocess.CompletedProcess[bytes]:
        """Return the shell process result."""
        ...


def _text(data: Mapping[str, object], key: str, *, required: bool = True) -> str:
    value = data.get(key, "")
    if not isinstance(value, str) or (required and not value.strip()):
        raise ValueError(f"{key} must be a {'non-empty ' if required else ''}string")
    return value


def _decode(path: Path, *, legacy: bool) -> Migration:
    data = cast(Mapping[str, object], import_module("flat_toml").loads(path.read_text(encoding="utf-8")))
    ident = _text(data, "id", required=not legacy) or path.stem
    if not _ID.fullmatch(ident):
        raise ValueError(f"invalid id: {ident!r}")
    number = "0.0.0" if legacy else _text(data, "version")
    kind = "ask" if legacy else _text(data, "kind")
    if not legacy and path.stem != f"{number}-{ident}":
        raise ValueError("version and id must match the file name")
    check = _text(data, "done_when")
    if kind == "auto":
        return Migration(ident, number, kind, check, apply=_text(data, "apply"))
    if kind != "ask" or (not legacy and "apply" in data):
        raise ValueError("kind must be auto or ask; only auto may have apply")
    return Migration(
        ident,
        number,
        kind,
        check,
        question=_text(data, "question"),
        why=_text(data, "why", required=False),
        recommended=_text(data, "recommended"),
        record_to=_text(data, "record_to"),
    )


def _read(path: Path, *, legacy: bool) -> Migration:
    try:
        return _decode(path, legacy=legacy)
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from exc


def _order(path: Path) -> tuple[tuple[int, int, int], str]:
    try:
        return parse(path.stem.partition("-")[0]), path.name
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from exc


def load(root: Path, *, recommendations: Path | None = None) -> Iterator[Migration]:
    """Yield legacy asks in file order, then migrations in version and file order."""
    core = root / "core"
    legacy = recommendations if recommendations is not None else core / "recommendations"
    files = [(path, True) for path in sorted(legacy.glob("*.toml"))]
    files.extend((path, False) for path in sorted((core / "migrations").glob("*.toml"), key=_order))
    seen: set[str] = set()
    for path, old in files:
        step = _read(path, legacy=old)
        if step.id in seen:
            raise ValueError(f"{path}: repeated migration id {step.id!r}")
        seen.add(step.id)
        yield step


def _quiet_run(
    args: list[str],
    /,
    *,
    cwd: Path,
    env: Mapping[str, str] | None,
    timeout: int,
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        args,
        cwd=cwd,
        env=env,
        timeout=timeout,
        check=False,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _execute(command: str, home: Path, env: Mapping[str, str] | None, runner: Runner, *, timeout: int) -> int:
    return runner(["sh", "-c", command], cwd=home, env=env, timeout=timeout).returncode


def _through(steps: Iterable[Migration], upto: str) -> Iterator[Migration]:
    limit = parse(upto)
    return (step for step in steps if parse(step.version) <= limit)


def pending(
    home: Path,
    upto: str,
    *,
    steps: Iterable[Migration],
    env: Mapping[str, str] | None,
    runner: Runner = _quiet_run,
) -> list[Migration]:
    """List steps through the target whose read-only check does not pass."""
    return [
        step for step in _through(steps, upto) if _execute(step.done_when, home, env, runner, timeout=_CHECK_TIMEOUT)
    ]


def _apply(step: Migration, home: Path, env: Mapping[str, str] | None, runner: Runner) -> str | None:
    try:
        if _execute(step.done_when, home, env, runner, timeout=_CHECK_TIMEOUT) == 0:
            return None
        status = _execute(step.apply, home, env, runner, timeout=_APPLY_TIMEOUT)
        if status:
            return f"apply exited {status}"
        status = _execute(step.done_when, home, env, runner, timeout=_CHECK_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return str(exc)
    return f"done_when exited {status} after apply" if status else ""


def _append(path: Path, step: Migration, error: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as out:
        out.write(
            json.dumps(
                {"version": step.version, "id": step.id, "status": "failed" if error else "applied", "error": error}
            )
            + "\n"
        )


def run(
    home: Path,
    upto: str,
    *,
    steps: Iterable[Migration],
    env: Mapping[str, str] | None,
    runner: Runner = _quiet_run,
    log: Path | None = None,
) -> Report:
    """Apply automatic steps in order, logging attempts and stopping at the first failure."""
    path = log if log is not None else home / ".cos" / "migrations.log"
    applied: list[str] = []
    for step in _through(steps, upto):
        if step.kind != "auto":
            continue
        error = _apply(step, home, env, runner)
        if error is None:
            continue
        _append(path, step, error)
        if error:
            return Report(tuple(applied), step.id, error)
        applied.append(step.id)
    return Report(tuple(applied))
