"""How fast Doctor may spend the owner's Claude subscription.

Doctor's background runs share the owner's subscription with their own sessions (12-21: it runs on
the owner's login, not an API key). So the runs are paced: one at a time (the worker's lock), at most
`background_per_hour` and `background_per_day` starts (manager.toml `[specialists]`), spread out
rather than in a burst, so a backlog is worked off over hours. A run the subscription refuses for its
usage limit holds every run until the limit resets (when Claude Code says when) or, failing that,
for a backoff that doubles up to MAX_PAUSE. It uses up none of the report's attempts.

The state is one small file beside the feedback history, `.signals/feedback/pace.json`: when runs
started in the last day, and the hold. It holds no feedback and no provider output.
"""

from __future__ import annotations

import json
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import NamedTuple

import flat_toml

PER_HOUR = 4
PER_DAY = 24
DAY = 24 * 3600
LIMIT_PAUSE = 30 * 60
MAX_PAUSE = 5 * 3600
FILE = "pace.json"


class Caps(NamedTuple):
    """Starts allowed per hour and per day."""

    per_hour: int
    per_day: int


class State(NamedTuple):
    """Run starts within the last day, the hold after a usage limit, and how many limits in a row."""

    starts: tuple[float, ...] = ()
    held_until: float = 0.0
    limits: int = 0


def _count(config: Mapping[str, object], key: str, default: int) -> int:
    value = config.get(key, default)
    return value if type(value) is int and value > 0 else default


def caps(home: Path) -> Caps:
    """The owner's caps from manager.toml, or the defaults."""
    try:
        config = flat_toml.loads((home / "manager.toml").read_text(encoding="utf-8")).get("specialists", {})
    except (OSError, ValueError):
        config = {}
    config = config if isinstance(config, dict) else {}
    return Caps(_count(config, "background_per_hour", PER_HOUR), _count(config, "background_per_day", PER_DAY))


def path(folder: Path) -> Path:
    """The pace file in a feedback history folder."""
    return folder / FILE


def read(folder: Path) -> State:
    """The saved state; a missing or unreadable file is a fresh start."""
    try:
        data = json.loads(path(folder).read_text(encoding="utf-8"))
        return State(
            tuple(float(t) for t in data.get("starts", [])),
            float(data.get("held_until", 0)),
            int(data.get("limits", 0)),
        )
    except (OSError, ValueError, TypeError, AttributeError):
        return State()


def _write(folder: Path, state: State) -> None:
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=folder, delete=False) as out:
        json.dump(state._asdict(), out)
        temporary = Path(out.name)
    try:
        temporary.replace(path(folder))
    finally:
        temporary.unlink(missing_ok=True)


def today(state: State, now: float) -> int:
    """Runs started in the last 24 hours."""
    return sum(1 for t in state.starts if now - t < DAY)


def next_start(state: State, limits: Caps, now: float) -> float:
    """The earliest time the next run may start: now or earlier means it may start now."""
    recent = sorted(t for t in state.starts if now - t < DAY)
    after = [state.held_until]
    if recent:
        after.append(recent[-1] + 3600 / limits.per_hour)  # spread out: no burst of the hour's runs
    if len(recent) >= limits.per_day:
        after.append(recent[len(recent) - limits.per_day] + DAY)
    return max(after)


def started(folder: Path, now: float) -> None:
    """Count a run that is about to start."""
    state = read(folder)
    _write(folder, state._replace(starts=(*(t for t in state.starts if now - t < DAY), now)))


def limited(folder: Path, now: float, resets_at: float | None) -> float:
    """Hold every run after a usage limit; return until when."""
    state = read(folder)
    backoff = min(LIMIT_PAUSE * 2**state.limits, MAX_PAUSE)
    until = resets_at if resets_at is not None and now < resets_at <= now + DAY else now + backoff
    _write(folder, state._replace(held_until=until, limits=state.limits + 1))
    return until


def finished(folder: Path) -> None:
    """A run got through: the next usage limit starts its backoff from the beginning again."""
    state = read(folder)
    if state.limits:
        _write(folder, state._replace(limits=0))
