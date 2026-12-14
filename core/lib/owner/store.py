"""Read and write the profile and seed a new one without replacing an existing file."""

from __future__ import annotations

import os
import re
from contextlib import suppress
from importlib import import_module
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import cast

from .model import Profile, profile_fields


def read(path: Path) -> Profile | None:
    """Read supported fields from [owner], or return None if the file is absent."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    data = cast(dict[str, object], import_module("flat_toml").loads(text))
    table = data.get("owner")
    if not isinstance(table, dict) or data.keys() != {"owner"}:
        raise ValueError("owner.toml must contain an [owner] table only")
    return profile_fields(table)


def _write(path: Path, profile: Profile, *, create: bool) -> None:
    text = cast(str, import_module("flat_toml").dumps({"owner": profile_fields(profile)}))
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as out:
        temporary = Path(out.name)
        out.write(text)
    try:
        if create:
            os.link(temporary, path)
        else:
            temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def write(path: Path, profile: Profile) -> None:
    """Atomically replace the profile with the supplied values."""
    _write(path, profile, create=False)


def _mission_name(mission: Path) -> str:
    try:
        text = mission.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return ""
    front = re.match(r"\A---[ \t]*\n(.*?)^---[ \t]*$", text, re.MULTILINE | re.DOTALL)
    if not front:
        return ""
    match = re.search(
        r"^description:[ \t]*(?:>[+-]?[ \t]*\n[ \t]+)?[\"']?([^\n]+?)[\u2019']s manager\b", front[1], re.MULTILINE
    )
    if match and "{{" not in match[1]:
        return match[1].strip()
    return ""


def init(path: Path, template: Path, mission: Path) -> None:
    """Create a blank profile with the old mission's owner name when available."""
    if path.exists() or path.is_symlink():
        return
    profile = read(template)
    if profile is None:
        raise FileNotFoundError(template)
    profile["name"] = _mission_name(mission)
    with suppress(FileExistsError):  # Another init may win the race.
        _write(path, profile, create=True)
