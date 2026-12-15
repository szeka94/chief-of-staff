"""Resolve the owner zone against a supplied machine tree and clock."""

from __future__ import annotations

import struct
from collections.abc import Callable, Mapping
from datetime import timedelta
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

Offset = Callable[[], Optional[timedelta]]
_ZONE_DIRS = ("usr/share/zoneinfo", "var/db/timezone/zoneinfo")


def known_zone(name: str, root: Path) -> bool:
    """Check the given zone name against the system's zoneinfo files under root."""
    if any(part in ("", ".", "..") for part in name.split("/")) or "\0" in name:
        return False
    for folder in _ZONE_DIRS:
        try:
            with (root / folder / name).open("rb") as data:
                ZoneInfo.from_file(data, key=name)
        except (OSError, ValueError, EOFError, struct.error):
            continue
        return True
    return False


def _configured(root: Path) -> str:
    try:
        lines = (root / "etc/timezone").read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return ""
    return lines[0].strip() if lines else ""


def _linked(root: Path) -> str:
    try:
        return (root / "etc/localtime").readlink().as_posix().partition("zoneinfo/")[2]
    except OSError:
        return ""


def infer_timezone(env: Mapping[str, str], root: Path, offset: Offset) -> tuple[str, str]:
    """Use TZ, the system's zone name, the localtime link, or the clock's offset."""
    candidates: tuple[tuple[str, Callable[[], str]], ...] = (
        ("TZ", lambda: env.get("TZ", "").removeprefix(":")),
        ("/etc/timezone", lambda: _configured(root)),
        ("/etc/localtime", lambda: _linked(root)),
    )
    for source, read in candidates:
        name = read()
        if known_zone(name, root):
            return name, source
    minutes = int((offset() or timedelta()).total_seconds() / 60)
    hours, rest = divmod(abs(minutes), 60)
    sign = "-" if minutes < 0 else "+"
    return f"UTC{sign}{hours:02}:{rest:02}", "clock offset"


def timezone(correction: str, env: Mapping[str, str], root: Path, offset: Offset) -> tuple[str, str]:
    """Use the owner's stored correction when present, otherwise infer a fresh zone."""
    return (correction, "owner correction") if correction else infer_timezone(env, root, offset)
