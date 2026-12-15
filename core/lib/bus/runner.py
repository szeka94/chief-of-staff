"""Run one pass of due sources and keep per-source bookmarks and health."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from math import ceil
from pathlib import Path
from typing import NamedTuple, cast
from zoneinfo import ZoneInfo

from bus import proc
from bus.levels import IMPORTANT, INFO
from bus.schedule import missed, next_run
from bus.source_spec import SourceSpec, spec_sha256

_DOWN_AFTER = 3
_KIND = re.compile(r"[a-z][a-z0-9_]*")


@dataclass(frozen=True)
class RunnerConfig:
    """Paths, clock, timezone, environment and child runner for one install."""

    state_dir: Path
    root: Path
    home: Path
    clock: Callable[[], float]
    tz: ZoneInfo
    env: Mapping[str, str]
    run_proc: proc.ProcRunner = proc.run


class RawPollEvent(NamedTuple):
    """One event and the source context that ingest must use for it."""

    source: str
    raw: dict[str, object]
    scope: str = ""


class SourceNotice(NamedTuple):
    """A source transition for the bus log."""

    source: str
    event: str
    failures: int = 0
    detail: str = ""


class RunnerTick(NamedTuple):
    """The events and source notices produced by one pass."""

    events: tuple[RawPollEvent, ...]
    notices: tuple[SourceNotice, ...]


class _Poll(NamedTuple):
    events: list[dict[str, object]]
    bookmark: object


def _json_error(value: str) -> object:
    raise ValueError(f"not a JSON number: {value}")


def _read_poll(stdout: str, bookmark: object) -> _Poll:
    events: list[dict[str, object]] = []
    got_bookmark = False
    # JSONL uses newline, not other Unicode line separators that can appear in strings.
    lines = stdout.removesuffix("\n").split("\n") if stdout else []
    for line in lines:
        row = json.loads(line.encode("utf-8"), parse_constant=_json_error)
        if got_bookmark or not isinstance(row, dict):
            raise ValueError("expected event objects followed by an optional final bookmark")
        if row.keys() == {"bookmark"}:
            bookmark, got_bookmark = row["bookmark"], True
        else:
            kind = row.get("kind")
            if not isinstance(kind, str) or not _KIND.fullmatch(kind) or not isinstance(row.get("text"), str):
                raise ValueError("an event needs a snake_case kind and text")
            json.dumps(row, allow_nan=False)
            events.append(row)
    json.dumps(bookmark, allow_nan=False)
    return _Poll(events, bookmark)


def _state(path: Path) -> dict[str, object]:
    try:
        return cast(dict[str, object], json.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return {}


def _save(path: Path, state: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, allow_nan=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def _transition(spec: SourceSpec, event: str, *, failures: int = 0, detail: str = "") -> RunnerTick:
    raw: dict[str, object] = {
        "kind": f"source_{event}",
        "text": f"signal source {spec.name}: {event}",
        "level": INFO if event == "up" else IMPORTANT,
    }
    return RunnerTick((RawPollEvent(spec.name, raw, spec.scope),), (SourceNotice(spec.name, event, failures, detail),))


def _failure(spec: SourceSpec, state: dict[str, object], detail: str) -> RunnerTick:
    failures = cast(int, state.get("failures", 0)) + 1
    state["failures"] = failures
    if failures >= _DOWN_AFTER and not state.get("down"):
        state["down"] = True
        return _transition(spec, "down", failures=failures, detail=detail)
    return RunnerTick((), ())


class Runner:
    """Poll due sources once, keeping child failures local to each source."""

    def __init__(self, specs: Sequence[SourceSpec], cfg: RunnerConfig) -> None:
        self.specs = tuple(specs)
        self.cfg = cfg

    def _path(self, spec: SourceSpec) -> Path:
        return self.cfg.state_dir / f"{spec.name}.json"

    def states(self) -> dict[str, dict[str, object]]:
        """Read the saved status for each configured source without running it."""
        return {spec.name: _state(self._path(spec)) for spec in self.specs}

    def _call(self, spec: SourceSpec, bookmark: object, now: float) -> _Poll:
        config = {
            "name": spec.name,
            "home": str(spec.home),
            "manager_home": str(self.cfg.home),
            "root": str(self.cfg.root),
            "scope": spec.scope,
        }
        env = proc.build_env(
            self.cfg.env, spec.secrets, extra={"MANAGER_HOME": str(spec.home), "COS_ROOT": str(self.cfg.root)}
        )
        result = self.cfg.run_proc(
            spec.argv,
            {"bookmark": bookmark, "config": config, "now": now},
            env=env,
            timeout=spec.timeout,
            cwd=spec.home,
        )
        if result.timed_out:
            raise ValueError("poll timed out")
        if result.returncode:
            raise ValueError(f"poll exited with status {result.returncode}")
        return _read_poll(result.stdout, bookmark)

    def _poll(self, spec: SourceSpec, state: dict[str, object], now: float) -> RunnerTick:
        state["last_run"] = now
        try:
            poll = self._call(spec, state.get("bookmark"), now)
        except OSError:
            return _failure(spec, state, "could not start source")
        except ValueError as exc:
            # Do not copy stdout or stderr: the source may have printed a secret.
            detail = str(exc) if type(exc) is ValueError else "invalid JSON output"
            return _failure(spec, state, detail)
        recovery = _transition(spec, "up") if state.get("down") else RunnerTick((), ())
        state.update(bookmark=poll.bookmark, failures=0, down=False)
        events = tuple(RawPollEvent(spec.name, raw, spec.scope) for raw in poll.events)
        return RunnerTick(recovery.events + events, recovery.notices)

    def _due(self, spec: SourceSpec, state: dict[str, object], now: float) -> tuple[bool, float]:
        next_due = state.get("next_run")
        if next_due is None:
            # Intervals start immediately; newly added calendar sources start at the next slot.
            next_due = now if spec.schedule.form == "every" else next_run(spec.schedule, ceil(now) - 1, self.cfg.tz)
        return missed(spec.schedule, cast(float, next_due), now, tz=self.cfg.tz, on_missed=spec.on_missed)

    def _check_hash(self, spec: SourceSpec, state: dict[str, object]) -> RunnerTick | None:
        if not spec.rel_path and not spec.sha256:
            return None
        try:
            current = spec_sha256(spec.program)
        except OSError:
            current = "missing"
        if (
            current != "missing"
            and (not spec.sha256 or current == spec.sha256)
            and (not spec.rel_path or current == spec.approved_sha)
        ):
            return None
        reported = cast(list[str], state.get("unapproved", []))
        if current in reported:
            return RunnerTick((), ())
        state["unapproved"] = [*reported, current]
        return _transition(spec, "unapproved", detail=current)

    def _step(self, spec: SourceSpec, now: float) -> RunnerTick:
        path = self._path(spec)
        state = _state(path)
        before = dict(state)
        tick = self._check_hash(spec, state)
        if tick is None:
            run, state["next_run"] = self._due(spec, state, now)
            tick = self._poll(spec, state, now) if run else RunnerTick((), ())
        if state != before:
            _save(path, state)
        return tick

    def tick(self) -> RunnerTick:
        """Run each due source once, returning events and log notices without delivering them."""
        now = self.cfg.clock()
        events: list[RawPollEvent] = []
        notices: list[SourceNotice] = []
        for spec in self.specs:
            tick = self._step(spec, now)
            events.extend(tick.events)
            notices.extend(tick.notices)
        return RunnerTick(tuple(events), tuple(notices))
