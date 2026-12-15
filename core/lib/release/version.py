"""Read the framework version and keep the install's version stamp."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from importlib import import_module
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import cast


def parse(value: str) -> tuple[int, int, int]:
    """Return the three numbers of a stable release, ordered for comparison."""
    number = r"(0|[1-9][0-9]*)"
    match = re.fullmatch(rf"{number}\.{number}\.{number}", value)
    if match is None:
        raise ValueError(f"expected a version N.N.N, got {value!r}")
    major, minor, patch = match.groups()
    return int(major), int(minor), int(patch)


def current(root: Path) -> str:
    """Read and validate the framework version at this root."""
    path = root / "core" / "VERSION"
    value = path.read_text(encoding="utf-8").removesuffix("\n")
    try:
        parse(value)
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from exc
    return value


@dataclass(frozen=True)
class Stamp:
    """The last completed install or update, apart from owner settings."""

    version: str
    previous: str
    installed: str
    updated: str
    layout: int

    def __post_init__(self) -> None:
        parse(self.version)
        if self.previous:
            parse(self.previous)
        for value in (self.installed, self.updated):
            if date.fromisoformat(value).isoformat() != value:
                raise ValueError("expected a date YYYY-MM-DD")
        if self.layout not in (1, 2) or isinstance(self.layout, bool):
            raise ValueError("layout must be 1 or 2")


def _text(data: Mapping[str, object], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str):
        raise TypeError(f"{key} must be a string")
    return value


def _decode(text: str) -> Stamp:
    data = cast(Mapping[str, object], import_module("flat_toml").loads(text))
    layout = data.get("layout")
    if not isinstance(layout, int):
        raise TypeError("layout must be an integer")
    return Stamp(
        version=_text(data, "version"),
        previous=_text(data, "previous"),
        installed=_text(data, "installed"),
        updated=_text(data, "updated"),
        layout=layout,
    )


def read_stamp(home: Path) -> Stamp | None:
    """Read the install's stamp; return None only if the file is absent."""
    path = home / ".cos" / "version.toml"
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    try:
        return _decode(text)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{path}: {exc}") from exc


def write_stamp(home: Path, stamp: Stamp) -> None:
    """Atomically replace the install's stamp with the supplied record."""
    path = home / ".cos" / "version.toml"
    data = {
        "version": stamp.version,
        "previous": stamp.previous,
        "installed": stamp.installed,
        "updated": stamp.updated,
        "layout": stamp.layout,
    }
    text = cast(str, import_module("flat_toml").dumps(data))
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as out:
            temp = Path(out.name)
            out.write(text)
        temp.replace(path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
