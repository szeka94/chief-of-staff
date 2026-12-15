"""Read the machine clock at the owner profile's entry points."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone


def local_offset() -> timedelta | None:
    """Return the machine's current offset from UTC."""
    return datetime.now(timezone.utc).astimezone().utcoffset()


def local_day() -> str:
    """Return the machine's current day for the existing ask queue."""
    return datetime.now(timezone.utc).astimezone().date().isoformat()
