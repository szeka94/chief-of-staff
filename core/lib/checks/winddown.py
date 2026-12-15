"""Check wind-down settings without contacting any sessions."""

from __future__ import annotations

from pathlib import Path

from winddown import settings


def problems(home: Path) -> list[str]:
    """Report invalid portfolio stop settings."""
    path = home / "manager.toml"
    try:
        settings(path)
    except (OSError, TypeError, ValueError) as exc:
        return [f"{path}: {exc}"]
    return []
