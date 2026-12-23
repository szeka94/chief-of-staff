"""Name the boards that are claimed twice or changed since the owner approved them, once a day.

A default source, on the manager's side (core/lib/boards.py). Until it is put right, writes there ask the owner.

    board_claims  (important) one line for each initiative whose [board] isn't the approved one, or that claims what
                  another one claims too; and one when no board was ever approved
"""

from __future__ import annotations

from pathlib import Path

import boards
import instance
from watch import IMPORTANT, INFO, Signal, Source

ACT = "ask who changed it and why; put it back, or let the owner approve it (cos board approve)"


class BoardClaims(Source):
    """Repeat what is wrong every day until it isn't."""

    every = 86400
    home: Path | None = None

    def poll(self, _memory: dict) -> list:
        """Compare the initiatives' files with the approved record."""
        inst = instance.load(self.home)
        if inst.kind != "manager":
            return []
        lines = [
            Signal("board_claims", "; ".join(why), ACT, tag=name, level=IMPORTANT)
            for name, why in sorted(boards.problems(inst.home).items())
        ]
        if not (inst.home / boards.FILE).exists() and boards.current(inst.home):
            said = "no ticket board was approved by the owner yet, so a changed [board] is allowed unasked"
            lines.append(Signal("board_claims", said, "hand the owner `cos board approve`", level=INFO))
        return lines
