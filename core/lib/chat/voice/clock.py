"""The machine as voice sees it: the time, a pause, and where private audio goes."""

from __future__ import annotations

import os
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Machine:
    """What voice reads of the machine; tests pass their own."""

    now: Callable[[], float]
    monotonic: Callable[[], float]
    sleep: Callable[[float], None]
    runtime: Path  # the private folder for audio
    uid: int


def system() -> Machine:
    """This machine: audio in $XDG_RUNTIME_DIR (a tmpfs only its owner reads), else the temp folder."""
    uid = os.getuid()
    run = os.environ.get("XDG_RUNTIME_DIR", "")
    if run and Path(run).is_dir():
        runtime = Path(run) / "cos-voice"
    else:
        runtime = Path(tempfile.gettempdir()) / f"cos-voice-{uid}"
    return Machine(time.time, time.monotonic, time.sleep, runtime, uid)
