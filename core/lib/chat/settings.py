"""Read the owner's switch for the chat window: `[chat] enabled` in manager.toml, off by default."""

from __future__ import annotations

from pathlib import Path

import flat_toml


def enabled(home: Path) -> bool:
    """Whether chat is on in this home. A missing file or setting is off; a bad one raises ValueError."""
    path = home / "manager.toml"
    try:
        table = flat_toml.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return False
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from None
    section = table.get("chat", {})
    value = section.get("enabled", False) if isinstance(section, dict) else section
    if isinstance(section, dict) and isinstance(value, bool):
        return value
    raise ValueError(f"{path}: [chat] enabled must be true or false, not {value!r}")
