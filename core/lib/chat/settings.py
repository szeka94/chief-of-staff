"""Read the owner's switches for the chat window in manager.toml: `[chat] enabled` (off by default) and
`[chat] dock` (where a thread's chat docks)."""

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


DOCKS = ("tab", "pane")
DEFAULT_DOCK = "pane"   # one tab per thread: the chat and the agent's terminal share it, one zoomed over the other


def dock_mode(home: Path) -> str:
    """Where a thread's chat docks, `[chat] dock` in manager.toml: "pane" (default: in the agent's own tab,
    zoomed over its terminal) or "tab" (a chat tab beside the agent's). A bad value raises ValueError."""
    path = home / "manager.toml"
    try:
        table = flat_toml.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return DEFAULT_DOCK
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from None
    section = table.get("chat", {})
    value = section.get("dock", DEFAULT_DOCK) if isinstance(section, dict) else DEFAULT_DOCK
    if value in DOCKS:
        return str(value)
    raise ValueError(f"{path}: [chat] dock must be one of {', '.join(DOCKS)}, not {value!r}")
