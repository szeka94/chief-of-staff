"""Check shared bus settings, the tree and program declarations without polling."""

from __future__ import annotations

import re
from collections.abc import Mapping
from importlib import import_module
from pathlib import Path
from typing import cast

from bus import schedule, tree_loader
from bus.listeners import MANAGER, im


def _sidecar(path: Path, *, lookup: bool) -> None:
    if not path.with_suffix(".py").is_file():
        raise ValueError("missing adjacent .py program")
    raw = _read(path)
    allowed = {"access", "secrets", "timeout"}
    if not lookup:
        allowed.update({"schedule", "on_missed", "replaces"})
    if unknown := sorted(raw.keys() - allowed):
        raise ValueError(f"unknown setting: {', '.join(unknown)}")
    if raw.get("access", "read") != "read":
        raise ValueError('access must be "read"')
    timeout = raw.get("timeout", 1)
    if type(timeout) is not int or timeout <= 0:
        raise ValueError("timeout must be a positive integer")
    _names(raw.get("secrets", []), "secrets", r"[a-zA-Z_][a-zA-Z_0-9]*")
    if not lookup:
        _source_settings(raw)


def _read(path: Path) -> Mapping[str, object]:
    return cast(Mapping[str, object], import_module("flat_toml").loads(path.read_text(encoding="utf-8")))


def _is_data(path: Path) -> bool:
    """A .toml beside no program of its name that declares no schedule: a file some source reads."""
    if path.with_suffix(".py").is_file():
        return False
    try:
        return "schedule" not in _read(path)
    except (OSError, ValueError):
        return True  # Only a declaration has to be flat TOML.


def _names(value: object, field: str, pattern: str) -> None:
    if not isinstance(value, list) or not all(isinstance(name, str) and re.fullmatch(pattern, name) for name in value):
        raise ValueError(f"{field} must list valid names")


def _source_settings(raw: Mapping[str, object]) -> None:
    when = raw.get("schedule")
    if not isinstance(when, str):
        raise TypeError("schedule must be a string")
    schedule.parse(when)
    if raw.get("on_missed", "once") not in ("once", "skip"):
        raise ValueError('on_missed must be "once" or "skip"')
    _names(raw.get("replaces", []), "replaces", r"[a-zA-Z0-9][a-zA-Z0-9_-]*")


def _check_tree(home: Path, initiatives: dict[str, Path]) -> list[str]:
    path = home / "signals" / "tree.py"
    if not path.exists():
        return []
    root, problem = tree_loader.load(path)
    if problem:
        return [problem]
    return [f"{path}: {p}" for p in tree_loader.check(root, known_listeners={MANAGER, *(im(i) for i in initiatives)})]


def check(home: Path) -> list[str]:
    """Report invalid bus files, including declarations in initiative homes."""
    try:
        instance = import_module("instance")
        inst = instance.load(home)
        if inst.kind == "initiative":
            home = cast(Path, inst.parent)
        instance.message_mode(home)
        scopes = {path.parent.parent for path in home.glob("initiatives/*/sources/*.toml")}
        if (home / "signals" / "tree.py").exists():
            initiatives = cast(dict[str, Path], instance.initiative_managers(home))
            found = _check_tree(home, initiatives)
        else:
            found = []
    except (OSError, ValueError) as exc:
        return [str(exc)]
    for scope in (home, *sorted(scopes)):
        for path in sorted((scope / "sources").glob("*.toml")):
            if not _is_data(path):
                _check_sidecar(path, found, lookup=False)
    for path in sorted((home / "signals" / "lookups").glob("*.toml")):
        _check_sidecar(path, found, lookup=True)
    return found


def _check_sidecar(path: Path, found: list[str], *, lookup: bool) -> None:
    try:
        _sidecar(path, lookup=lookup)
    except (OSError, TypeError, ValueError) as exc:
        found.append(f"{path}: {exc}")


problems = check  # The check discovery protocol.
