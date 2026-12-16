"""Read the owner's switches for the chat window in manager.toml: `[chat] enabled` (off by default) and
`[chat] dock` (where a thread's chat docks)."""

from __future__ import annotations

from dataclasses import dataclass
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


# The composer's voice settings in [chat], all off or empty by default:
#   voice = true                 the microphone (needs chat on, and an OpenAI key)
#   voice_send = false           true: what was heard is sent at once, not left in the box
#   voice_key_path = "/"         the secrets manager's folder holding COS_VOICE_OPENAI_API_KEY
#   voice_key_fallback = ""      another key to try, "/folder/NAME", when that one is missing
@dataclass(frozen=True)
class Voice:
    """The composer's voice settings: whether it is on, sends at once, and where its key is."""

    enabled: bool
    send: bool
    key_path: str
    key_fallback: str


def voice(home: Path) -> Voice:
    """The voice settings; on only when chat is on too. A bad value raises ValueError."""
    path = home / "manager.toml"
    try:
        table = flat_toml.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        table = {}
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from None
    section = table.get("chat", {})
    section = section if isinstance(section, dict) else {}

    def flag(key: str) -> bool:
        value = section.get(key, False)
        if isinstance(value, bool):
            return value
        raise ValueError(f"{path}: [chat] {key} must be true or false, not {value!r}")

    def text(key: str, default: str) -> str:
        value = section.get(key, default)
        if isinstance(value, str):
            return value.strip()
        raise ValueError(f"{path}: [chat] {key} must be a string, not {value!r}")

    key_path = text("voice_key_path", "/") or "/"
    fallback = text("voice_key_fallback", "")
    if not key_path.startswith("/"):
        raise ValueError(f"{path}: [chat] voice_key_path must start with /, not {key_path!r}")
    if fallback and (not fallback.startswith("/") or fallback.endswith("/")):
        raise ValueError(f"{path}: [chat] voice_key_fallback must be /folder/NAME, not {fallback!r}")
    return Voice(enabled(home) and flag("voice"), flag("voice_send"), key_path, fallback)
