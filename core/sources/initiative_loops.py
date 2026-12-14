"""Report changes in its own initiative's opted-in loops."""

from __future__ import annotations

import os
import time
from pathlib import Path

import loops
from watch import IMPORTANT, INFO, Signal, Source

_MESSAGES = {
    "loop_waiting": ("is waiting", "check what is blocking the loop", IMPORTANT),
    "loop_off": ("is off unexpectedly", "check why the loop stopped", IMPORTANT),
    "loop_back": ("is running again", "", INFO),
}


class InitiativeLoops(Source):
    """Keep a baseline in the watch memory, without starting or stopping any loop."""

    home: Path | None = None
    every = 60

    def poll(self, memory: dict[str, loops.LoopState]) -> list[Signal]:
        """Return just the changes in the configured processes."""
        if self.home is None:
            return []
        scope, entries = loops.configured(self.home)
        probes = loops.Probes(self.home, os.environ.copy())
        now = time.time()
        updates = {}
        signals = []
        for name, entry in entries.items():
            before = memory.get(name, {"issue": "", "starting_since": None})
            kind, updates[name] = loops.change(
                probes.status(name, entry), before, now=now, waiting_after=entry.waiting_after
            )
            if kind:
                text, action, level = _MESSAGES[kind]
                signals.append(Signal(kind, f"{name} {text}", action, tag=scope, level=level))
        memory.clear()
        memory.update(updates)
        return signals
