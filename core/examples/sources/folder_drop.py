"""Folder drop: a new file in a watched folder (an export, a scan, a saved email) is a signal.

A worked example of core/templates/source.py, runnable as it is. Copy it to sources/ to use it.
It shows: identity per event (the file name), the first-poll baseline, a wait chosen by asking
"how long may this wait?" (a dropped file can wait an hour, like an email), and capped memory.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import List

from watch import IMPORTANT, Signal, Source

FOLDER = Path(os.environ.get("FOLDER_DROP_DIR") or Path(__file__).resolve().parents[1] / "inbox")
TAG = ""        # global; set an initiative's folder name to tag its lines
KEEP = 500


class FolderDrop(Source):
    every = 120

    def poll(self, memory: dict) -> List[Signal]:
        if not FOLDER.is_dir():
            raise FileNotFoundError(f"{FOLDER} does not exist (create it, or set FOLDER_DROP_DIR)")
        names = sorted(p.name for p in FOLDER.iterdir() if p.is_file() and not p.name.startswith("."))
        seen = list(memory.get("seen", []))
        first_run = "seen" not in memory

        signals: List[Signal] = []
        for name in names:
            if name in seen:
                continue
            seen.append(name)
            if first_run:
                continue
            signals.append(Signal(
                kind="new_file",
                text=f"{name} dropped in {FOLDER.name}/",
                action="read it; file what it asks for (TODO, commitments) and tell the owner if it needs them",
                tag=TAG,
                level=IMPORTANT,
                within=3600,  # like an email: can wait an hour, rides along with anything sooner
            ))
        memory["seen"] = seen[-KEEP:]
        return signals
