"""Source schedules in elapsed seconds or the owner's local calendar."""

from __future__ import annotations

import re
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

MISSED_GRACE = 60
_UNITS = {"s": 1, "m": 60, "h": 3600}
_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_FRIDAY = 4


@dataclass(frozen=True)
class Schedule:
    """An interval or a calendar slot, with monthly day zero meaning last workday."""

    form: str
    interval: float = 0
    at: time = time()
    day: int = 0


def parse(text: str) -> Schedule:
    """Parse one of the five schedule forms."""
    if match := re.fullmatch(r"every ([1-9][0-9]*)([smh])", text):
        return Schedule("every", interval=int(match[1]) * _UNITS[match[2]])
    if match := re.fullmatch(
        r"(daily|weekly (?:mon|tue|wed|thu|fri|sat|sun)|monthly (?:[1-9]|[12][0-9]|3[01]|last-workday))"
        r" ((?:[01][0-9]|2[0-3]):[0-5][0-9])",
        text,
    ):
        form, _, slot = match[1].partition(" ")
        day = _WEEKDAYS.index(slot) if form == "weekly" else int(slot) if slot.isdigit() else 0
        return Schedule(form, at=time.fromisoformat(match[2]), day=day)
    raise ValueError(f"invalid schedule: {text!r}")


def _local_slot(day: date, at: time, tz: ZoneInfo) -> float:
    local = datetime.combine(day, at)
    first = int(local.replace(tzinfo=tz, fold=0).timestamp())
    if datetime.fromtimestamp(first, tz).replace(tzinfo=None) == local:
        return first
    # A nonexistent wall time lies between two interpretations. Find the transition itself.
    low, high = int(local.replace(tzinfo=tz, fold=1).timestamp()), first
    while high - low > 1:
        mid = (low + high) // 2
        if datetime.fromtimestamp(mid, tz).replace(tzinfo=None) < local:
            low = mid
        else:
            high = mid
    return high


def _month_day(day: date, slot: int) -> date:
    last = monthrange(day.year, day.month)[1]
    if slot:
        return day.replace(day=min(last, slot))
    end = day.replace(day=last)
    return end - timedelta(days=max(0, end.weekday() - _FRIDAY))


def next_run(sched: Schedule, after: float, tz: ZoneInfo) -> float:
    """Return the first slot strictly after the supplied timestamp."""
    if sched.form == "every":
        return after + sched.interval
    local_day = datetime.fromtimestamp(after, tz).date()
    if sched.form == "monthly":
        day = _month_day(local_day, sched.day)
        instant = _local_slot(day, sched.at, tz)
        if instant > after:
            return instant
        following = local_day.replace(day=1) + timedelta(days=monthrange(local_day.year, local_day.month)[1])
        return _local_slot(_month_day(following, sched.day), sched.at, tz)
    weekly = sched.form == "weekly"
    day = local_day + timedelta(days=(sched.day - local_day.weekday()) % 7) if weekly else local_day
    instant = _local_slot(day, sched.at, tz)
    return instant if instant > after else _local_slot(day + timedelta(days=7 if weekly else 1), sched.at, tz)


def missed(
    sched: Schedule, next_due: float, now: float, *, tz: ZoneInfo, on_missed: str = "once"
) -> tuple[bool, float]:
    """Decide whether to poll now and return the next due timestamp without a catch-up burst."""
    if on_missed not in ("once", "skip"):
        raise ValueError('on_missed must be "once" or "skip"')
    if now < next_due:
        return False, next_due
    run = sched.form == "every" or on_missed == "once" or now - next_due <= MISSED_GRACE
    return run, next_run(sched, now, tz)
