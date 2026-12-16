"""What each space shows in its viewer, beside its slot: a file an agent showed, until someone closes it.

It is kept in Herdr's home (`cos-overlays.json`, by space name) so it waits for a space that isn't
on screen; the header mod reads it and shows it the next time the space is.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

OVERLAYS = "cos-overlays.json"


def overlays(herdr_home: Path) -> dict[str, Any]:
    """What each space's viewer shows, by space name: {"path", "title", "at"}."""
    try:
        data = json.loads((herdr_home / OVERLAYS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_json(target: Path, data: object) -> None:
    """Replace a JSON file whole, so a reader never sees half of it."""
    tmp = target.with_name(f".{target.name}.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(target)


def show(herdr_home: Path, space: str, path: str, at: float) -> None:
    """Show a file in a space's viewer: at once when the space is on screen, else the next time it is."""
    data = overlays(herdr_home)
    data[space] = {"path": path, "title": Path(path).name, "at": at}
    write_json(herdr_home / OVERLAYS, data)


def close(herdr_home: Path, space: str) -> bool:
    """Take what a space's viewer shows away; whether it showed something."""
    data = overlays(herdr_home)
    if data.pop(space, None) is None:
        return False
    write_json(herdr_home / OVERLAYS, data)
    return True
