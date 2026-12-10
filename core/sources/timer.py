"""A periodic wake: copy to the home's sources/timer.py and set MINUTES there.

The shipped file is off. The first poll starts the timer, and each later poll sends one line
that is due at once. After time away, one line is enough; there is no catch-up burst.
"""

from __future__ import annotations

from typing import List

from watch import INFO, Signal, Source

MINUTES = 0  # set to a positive number of minutes in the home's copy

if MINUTES > 0:
    class Timer(Source):
        every = MINUTES * 60

        def poll(self, memory: dict) -> List[Signal]:
            if not memory.get("started"):
                memory["started"] = True
                return []
            return [Signal("timer", f"{MINUTES} minutes elapsed", "run the periodic work agreed with the owner",
                           level=INFO, within=0)]
