"""Check the settings that give a manager home its own place."""

from __future__ import annotations

from pathlib import Path

import place


def problems(home: Path) -> list[str]:
    """Explain invalid machine settings without making any directories."""
    try:
        place.current(home)
    except (OSError, ValueError) as exc:
        return [str(exc)]
    return []
