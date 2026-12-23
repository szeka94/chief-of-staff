"""Check that no board is claimed twice, and that each is the one the owner approved."""

from __future__ import annotations

from pathlib import Path

import boards
import initiative


def problems(home: Path) -> list[str]:
    """Name each board claimed twice or changed since it was approved."""
    notes = home / "initiatives"
    return [
        f"{notes / name / initiative.FILE}: {why}" for name, found in boards.problems(home).items() for why in found
    ]
