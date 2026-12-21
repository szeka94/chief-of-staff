"""The machine's clock, read in one place so everything else takes the time as an argument."""

from __future__ import annotations

import time


def now() -> float:
    """Seconds since the epoch."""
    return time.time()


def sleep(seconds: float) -> None:
    """Wait that many seconds."""
    time.sleep(seconds)


def monotonic() -> float:
    """Seconds on a clock that never goes back: for timeouts."""
    return time.monotonic()
