"""Check initiative loop definitions without contacting a running stack."""

from __future__ import annotations

from pathlib import Path

import loops


def problems(home: Path) -> list[str]:
    """Report invalid loop entries in this home and its initiatives."""
    found: list[str] = []
    for path in (home / loops.FILE, *sorted((home / "initiatives").glob(f"*/{loops.FILE}"))):
        try:
            _, invalid = loops.read(path)
        except (OSError, ValueError):
            continue  # the initiative loader owns file-level diagnostics
        found.extend(f"{path}: {problem}" for problem in invalid)
    return found
