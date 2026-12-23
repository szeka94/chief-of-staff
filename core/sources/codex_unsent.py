"""Pass on what a Codex worker's hub could not tell its initiative manager.

When a worker opens a pull request, its manager is told which files to look at before merging. When that
message fails, the hub writes it to the log of refusals in the initiative's notes, and this reads it there:

    IMPORTANT codex_unsent: t5: <pull request>: its manager was not told what to look at: … → …
"""

from __future__ import annotations

import json
from pathlib import Path

import instance
from hubtools import worker_repo
from watch import IMPORTANT, Signal, Source

ACT = "read the whole change yourself before you merge it"


def _plain(text: str) -> str:
    """The text with what doesn't show, or turns the rest round, written out."""
    return "".join(c if c.isprintable() else ascii(c)[1:-1] for c in text)


class CodexUnsent(Source):
    """Say each one once."""

    every = 60
    home: Path | None = None

    def poll(self, memory: dict) -> list:
        """Read what was added to the log since the last poll."""
        inst = instance.load(self.home)
        path = inst.home / worker_repo.LOG
        if inst.kind != "initiative" or not path.is_file():
            return []
        lines = path.read_text(encoding="utf-8").split("\n")[:-1]  # the last one may still be being written
        seen = memory.get("seen", 0)
        memory["seen"] = len(lines)
        rows = [json.loads(line) for line in lines[seen if seen <= len(lines) else 0 :]]
        return [
            Signal("codex_unsent", _plain(f"{row['agent']}: {row['why']}"), ACT, level=IMPORTANT)
            for row in rows
            if row["tool"] == worker_repo.UNSENT
        ]
