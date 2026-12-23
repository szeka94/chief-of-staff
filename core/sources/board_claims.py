"""Name the boards that are claimed twice or changed since the owner approved them.

A default source, on the manager's side (core/lib/boards.py). What is new is said within minutes, and what stays wrong
again every day. Until it is put right, writes on a changed board ask the owner.

    board_claims  (important) one line for each initiative whose [board] isn't the approved one, or that claims what
                  another one claims too; and one when the approval file itself changed, whoever wrote it. Info when
                  no board was ever approved
"""

from __future__ import annotations

import time
from pathlib import Path

import boards
import instance
from watch import IMPORTANT, INFO, Signal, Source

ACT = "ask who changed it and why; put it back, or let the owner approve it (cos board approve)"


APPROVED = "if the owner didn't just approve them, an agent wrote the file: restore it, and find out which"
NEVER = "no ticket board was approved by the owner yet, so a changed [board] is allowed unasked"
LOST = (
    f"{boards.FILE} and {boards.MARK}, which say that boards were approved, are gone: a changed [board] passes unasked"
)
DAY = 86400.0


def _record(home: Path) -> str:
    """The approval file as it is; empty for none."""
    path = home / boards.FILE
    return path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""


class BoardClaims(Source):
    """Say what is new at once, and repeat what is wrong every day until it isn't."""

    every = 300
    home: Path | None = None

    def poll(self, memory: dict) -> list:
        """Compare the initiatives' files with the approved record, and the record with the last look."""
        inst = instance.load(self.home)
        if inst.kind != "manager":
            return []
        now, record = time.time(), _record(inst.home)
        wrong = {name: "; ".join(why) for name, why in sorted(boards.problems(inst.home).items())}
        said = {} if now - memory.get("at", 0.0) >= DAY else memory["said"]
        lines = []
        if memory.get("record", record) != record:
            what = f"the approved boards ({boards.FILE}) changed" if record else f"{boards.FILE} is gone"
            lines.append(Signal("board_claims", what, APPROVED, level=IMPORTANT))
        lines += [
            Signal("board_claims", why, ACT, tag=name, level=IMPORTANT)
            for name, why in wrong.items()
            if said.get(name) != why
        ]
        ever = boards.ever_approved(inst.home)
        before = ever or memory.get("ever", False)
        if not ever and boards.current(inst.home):
            wrong[""] = LOST if before else NEVER
            if said.get("") != wrong[""]:
                level = IMPORTANT if before else INFO
                lines.append(Signal("board_claims", wrong[""], "hand the owner `cos board approve`", level=level))
        if record:
            boards.mark(inst.home)
        # Last: the watch keeps what a failed poll noted, but not its lines.
        at = {"at": now if not said else memory["at"]} if wrong else {}
        memory.clear()
        memory.update(record=record, said=wrong, ever=before, **at)
        return lines
