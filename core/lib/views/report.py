"""What cos says about the views.

Each space's (cos check, cos views) and a build's (cos views --build, an agent's start).
"""

from __future__ import annotations

import json
from pathlib import Path

from views.declare import collect
from views.layout import AREA, LAYOUT, build, find


def summary(home: Path, herdr_home: Path) -> tuple[list[str], bool]:
    """One line per problem, or one line of what each space's view shows; whether all is well."""
    found, problems = collect(home, herdr_home / "mods")
    if problems:
        return [f"view: {p}" for p in problems], False
    shown = "; ".join(f"{v.space}: {' + '.join([v.front, *(p.name for p in v.side)])}" for v in found)
    return [f"views: ok · {shown or 'none (chat is off and nothing declares one)'}"], True


def build_said(home: Path, herdr_home: Path) -> tuple[list[str], bool]:
    """Build the views; what was done or is wrong, and whether the views layout now holds them.

    A failure is said, never raised: the caller's agent runs either way.
    """
    try:
        said = build(home, herdr_home)
    except (OSError, ValueError) as exc:
        return [f"the views were not built: {exc}"], False
    target = herdr_home / "layouts" / f"{LAYOUT}.json"
    try:
        built = find(json.loads(target.read_text(encoding="utf-8")), AREA)[0] is not None
    except (OSError, ValueError):
        return said, False
    return said, built
