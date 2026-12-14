"""Render the fields a session receives, without exposing the stored profile."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from .model import visible_fields
from .store import read
from .zones import Offset, timezone


def instructions(home: Path | None, role: str | None, env: Mapping[str, str], *, root: Path, offset: Offset) -> str:
    """Return the profile paragraph, or no text if there is no usable profile."""
    if home is None:
        return ""
    try:
        profile = read(home / "owner.toml")
    except (OSError, TypeError, ValueError):
        return ""  # A bad profile must not break a session's hub or expose private fields in an error.
    if profile is None:
        return ""
    info = visible_fields(profile, role)
    correction = str(info.get("timezone", ""))
    zone, _ = timezone(correction, env, root, offset)
    parts = [
        f"The owner is {info['name']}." if info.get("name") else "",
        f"Answer in {info['language']}." if info.get("language") else "",
        f"Their time zone is {zone} ({'owner correction' if correction else 'from this machine'}).",
        f"Their company is {info['company']}." if info.get("company") else "",
    ]
    tools = info.get("tools")
    if isinstance(tools, list) and tools:
        parts.append(f"Their daily tools are: {', '.join(tools)}.")
    return "\n\n" + " ".join(filter(None, parts))
