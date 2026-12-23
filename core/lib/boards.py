"""Which board each initiative may write to with no prompt, as the owner approved it.

An initiative's agents can edit its `initiative.toml`, so a changed `[board]` gives them nothing by itself: the
board gate allows a write only while the table is the one in `boards.json`, in the manager's home, and asks the
owner otherwise. `cos board approve` writes that file, in a terminal, once the owner has read what it lists.
A home without the file works as before; `cos board` and the daily `board_claims` line say so.
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

import board
import initiative

FILE = "boards.json"


def terms(found: board.Board) -> dict[str, Any]:
    """What a board lets its agents do, in a form to keep and compare."""
    return {**found._asdict(), "tools": sorted(found.tools), "names": sorted(found.names)}


def current(home: Path) -> dict[str, board.Board]:
    """The boards the initiatives' files name now."""
    loaded = {name: initiative.load(home, name).board for name in initiative.names(home)}
    return {name: found for name, found in loaded.items() if found is not None}


def approved(home: Path) -> dict[str, Any] | None:
    """The approved boards by initiative; None when the owner never approved any, an error when unreadable."""
    path = home / FILE
    if not path.exists():
        return None
    kept = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(kept, dict):
        raise TypeError(f"{path} must hold the boards by initiative")
    return kept


def unapproved(home: Path, name: str, found: board.Board) -> str:
    """Why this board isn't the approved one; empty when it is, or when there is no record."""
    try:
        kept = approved(home)
    except (OSError, ValueError, TypeError):
        return f"{FILE} can't be read"
    if kept is None:
        return ""
    if name not in kept:
        return f"{name}'s [board] was never approved"
    was, now = kept[name], terms(found)
    changed = [f"{key} {now[key]!r}" for key in now if not isinstance(was, dict) or was.get(key) != now[key]]
    return f"{name}'s [board] changed since it was approved: now {', '.join(changed)}" if changed else ""


def twice(found: dict[str, board.Board]) -> dict[str, list[str]]:
    """Each project id or name that more than one initiative claims, with who does."""
    claims: defaultdict[str, set[str]] = defaultdict(set)
    for name, one in found.items():
        for own in (one.project, *one.names):
            claims[board.fold(own)].add(name)
    return {own: sorted(names) for own, names in claims.items() if len(names) > 1}


def problems(home: Path) -> dict[str, list[str]]:
    """What is wrong with each initiative's board: claimed twice, or not the approved one."""
    found, wrong = current(home), defaultdict(list)
    for own, names in twice(found).items():
        for name in names:
            others = " and ".join(other for other in names if other != name)
            wrong[name].append(f"[board] claims {own!r}, and so does {others}")
    for name, one in found.items():
        if why := unapproved(home, name, one):
            wrong[name].append(why)
    return dict(wrong)


def approve(home: Path) -> None:
    """Keep the boards as they are now; the caller has the owner's word."""
    path = home / FILE
    tmp = path.with_name(f".{FILE}.tmp")
    kept = {name: terms(found) for name, found in sorted(current(home).items())}
    tmp.write_text(json.dumps(kept, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)
