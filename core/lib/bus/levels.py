"""Signal levels and the time allowed for delivery and handling."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, fields
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

URGENT, IMPORTANT, INFO = "urgent", "important", "info"
LEVELS = (URGENT, IMPORTANT, INFO)


@dataclass(frozen=True)
class BusSettings:
    """Defaults and overrides from the flat [signals] section."""

    engine: str = "watch"
    wait_urgent: int = 0
    wait_important: int = 600
    wait_info: int = 3600
    pass_urgent: int = 900
    pass_important: int = 7200
    pass_info: int = 0
    day_ends: str = "18:00"
    long_absence: int = 14400


def _day_end(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value):
        raise ValueError("day_ends must be HH:MM in 24-hour time")
    return value


def _seconds(name: str, value: object) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} must be a non-negative integer number of seconds")
    return value


def load_settings(raw: Mapping[str, object] | None) -> BusSettings:
    """Read and validate the flat [signals] section without enabling the engine."""
    if raw is None:
        return BusSettings()
    engine = raw.get("engine", "watch")
    if not isinstance(engine, str) or engine not in ("watch", "bus"):
        raise ValueError('engine must be "watch" or "bus"')
    settings = BusSettings()
    durations = {
        field.name: _seconds(field.name, raw[field.name])
        for field in fields(settings)
        if field.name not in ("engine", "day_ends") and field.name in raw
    }
    return BusSettings(engine=engine, day_ends=_day_end(raw.get("day_ends", settings.day_ends)), **durations)


def _check_level(level: str) -> None:
    if level not in LEVELS:
        raise ValueError(f"level must be one of {LEVELS}, not {level!r}")


def wait_of(level: str, within: float | None = None, settings: BusSettings | None = None) -> float:
    """Return delivery wait in seconds, taking an event's override first."""
    _check_level(level)
    if within is not None:
        if within < 0:
            raise ValueError("within must be 0 or more seconds")
        return float(within)
    cfg = settings or BusSettings()
    return {URGENT: cfg.wait_urgent, IMPORTANT: cfg.wait_important, INFO: cfg.wait_info}[level]


def pass_after(level: str, since: float, tz: ZoneInfo, settings: BusSettings) -> float:
    """Return the auto-pass timestamp; info can wait for the next local day end."""
    _check_level(level)
    seconds = {URGENT: settings.pass_urgent, IMPORTANT: settings.pass_important, INFO: settings.pass_info}[level]
    if level != INFO or seconds:
        return since + seconds
    today = datetime.fromtimestamp(since, tz).date()
    local_end = time.fromisoformat(settings.day_ends)
    end = datetime.combine(today, local_end, tz).timestamp()
    if end < since:
        return datetime.combine(today + timedelta(days=1), local_end, tz).timestamp()
    return end
