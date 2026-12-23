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
UNREADABLE = (OSError, ValueError, TypeError, LookupError, AttributeError, RecursionError)
MARK = Path(".signals") / "boards-approved"


def terms(found: board.Board) -> dict[str, Any]:
    """What a board lets its agents do, in a form to keep and compare."""
    return {**found._asdict(), "tools": sorted(found.tools), "names": sorted(found.names)}


def _load(home: Path, name: str) -> tuple[initiative.Initiative | None, str]:
    try:
        return initiative.load(home, name), ""
    except UNREADABLE as exc:
        return None, f"{initiative.FILE} can't be read ({type(exc).__name__})"


def _read(home: Path) -> tuple[dict[str, initiative.Initiative], dict[str, str]]:
    """The initiatives with a board in their file now, and why a file can't be read, by name."""
    found, broken = {}, {}
    for name in initiative.names(home):
        ini, why = _load(home, name)
        if ini is None:
            broken[name] = why
        elif ini.board is not None:
            found[name] = ini
    return found, broken


def current(home: Path) -> dict[str, board.Board]:
    """The boards the initiatives' files name now; one whose file can't be read is left out."""
    return {name: ini.board for name, ini in _read(home)[0].items() if ini.board is not None}


def ever_approved(home: Path) -> bool:
    """Whether the owner approved boards before; kept beside the record, so that deleting it gives nothing."""
    return (home / FILE).exists() or (home / MARK).exists()


def mark(home: Path) -> None:
    """Note that there is an approval to look for."""
    path = home / MARK
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()


def approved(home: Path) -> dict[str, Any] | None:
    """The approved boards by initiative; None when the owner never approved any, an error when it can't be read."""
    if not ever_approved(home):
        return None
    path = home / FILE
    kept = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(kept, dict):
        raise TypeError(f"{path} must hold the boards by initiative")
    return kept


def _kept(home: Path) -> dict[str, dict[str, Any]]:
    """What the record holds for each initiative; nothing when there is none, or it can't be read."""
    try:
        return {name: row for name, row in (approved(home) or {}).items() if isinstance(row, dict)}
    except UNREADABLE:
        return {}


def unapproved(home: Path, name: str, found: board.Board | None) -> str:
    """Why this board (None: its file has none) isn't the approved one; empty when it is, or when none was approved."""
    try:
        kept = approved(home)
    except FileNotFoundError:
        return f"{FILE}, with the approved boards, is gone"
    except UNREADABLE:
        return f"{FILE} can't be read"
    if kept is None or (found is None and name not in kept):
        return ""
    if name not in kept:
        return f"{name}'s [board] was never approved"
    if found is None:
        return f"{name}'s approved [board] is gone from {initiative.FILE}, or can't be read there"
    was, now = kept[name], terms(found)
    changed = [f"{key} {now[key]!r}" for key in now if not isinstance(was, dict) or was.get(key) != now[key]]
    return f"{name}'s [board] changed since it was approved: now {', '.join(changed)}" if changed else ""


def standing(home: Path, name: str) -> tuple[board.Board | None, str]:
    """The board to judge an initiative's calls by, and why its file's isn't the approved one.

    The approved one judges then, so a change of `tools` or `action_arg` takes no call out of the gate's sight.
    """
    ini, _ = _load(home, name)
    now = ini.board if ini is not None else None
    why = unapproved(home, name, now)
    kept = _kept(home).get(name, {}) if why else {}
    was, _ = board.parse({key: value for key, value in kept.items() if key in board.Board._fields})
    return was or now, why


def _places(ini: initiative.Initiative) -> list[Path]:
    return [ini.folder, *ini.repos]


def roots(home: Path) -> list[tuple[bool, str, Path]]:
    """The folders of each initiative: whether its file names them now, its name, the folder.

    Those noted at the approval count too, so that a broken file, or another `folder`, doesn't take its agents out.
    """
    found = [(False, name, Path(str(place))) for name, row in _kept(home).items() for place in row.get("places", [])]
    for name in initiative.names(home):
        ini, _ = _load(home, name)
        found += [(True, name, place) for place in (_places(ini) if ini is not None else [])]
    return found


def twice(found: dict[str, board.Board]) -> dict[str, list[str]]:
    """Each project id or name that more than one initiative claims, with who does."""
    claims: defaultdict[str, set[str]] = defaultdict(set)
    for name, one in found.items():
        for own in (one.project, *one.names):
            claims[board.fold(own)].add(name)
    return {own: sorted(names) for own, names in claims.items() if len(names) > 1}


def problems(home: Path) -> dict[str, list[str]]:
    """What is wrong with each initiative's board: claimed twice, not the approved one, or not readable."""
    inis, broken = _read(home)
    found = {name: ini.board for name, ini in inis.items() if ini.board is not None}
    wrong = defaultdict(list, {name: [why] for name, why in broken.items()})
    for own, names in twice(found).items():
        for name in names:
            others = " and ".join(other for other in names if other != name)
            wrong[name].append(f"[board] claims {own!r}, and so does {others}")
    for name in {*found, *_kept(home)} - set(broken):
        if why := unapproved(home, name, found.get(name)):
            wrong[name].append(why)
    return dict(wrong)


def approve(home: Path) -> None:
    """Keep the boards as they are now; the caller has the owner's word."""
    path = home / FILE
    tmp = path.with_name(f".{FILE}.tmp")
    kept = {
        name: {**terms(ini.board), "places": [str(place) for place in _places(ini)]}
        for name, ini in sorted(_read(home)[0].items())
        if ini.board is not None
    }
    tmp.write_text(json.dumps(kept, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)
    mark(home)
