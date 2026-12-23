"""Find the code's root and the one manager home a command acts on."""

from __future__ import annotations

import os
import platform
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Union

ROOT = Path(__file__).resolve().parents[2]
_Path = Union[str, Path]


class NoHomeError(RuntimeError):
    """Package code was invoked without a home."""


NoHome = NoHomeError


def kind(root: Path = ROOT) -> str:
    """Distinguish a clone (including a Git worktree) from a package."""
    return "clone" if (root / ".git").exists() else "package"


def user_home(env: Mapping[str, str]) -> Path:
    """Find the user's machine home, using the supplied environment first."""
    configured = env.get("HOME")
    return Path(configured) if configured else Path.home()


def absolute(path: Path) -> Path:
    """Normalize a supplied path without following its links."""
    return Path(os.path.normpath(path.absolute()))


def config_home(env: Mapping[str, str], user: Path | None = None) -> Path:
    """Name the user's settings directory without reading its contents."""
    configured = Path(env.get("XDG_CONFIG_HOME", ""))
    if configured.is_absolute():
        return configured
    return (user if user is not None else user_home(env)) / ".config"


def machine() -> tuple[Mapping[str, str], Path, str, Path]:
    """Pass machine defaults to the explicit wiring command."""
    return os.environ, user_home(os.environ), platform.system(), Path(sys.executable)


def _package_home(pointer: Path) -> Path:
    try:
        value = pointer.read_text(encoding="utf-8").removesuffix("\n") if pointer.is_file() else ""
        selected = Path(value)
        if selected.is_absolute() and not any(char in value for char in "\r\n\0") and selected.is_dir():
            return selected
    except (OSError, UnicodeError):
        pass
    raise NoHome("no install found: run `cos install`, or pass --home")


def _installed_from(root: Path, pointer: Path) -> Path | None:
    """The recorded home, when it runs on the code in this checkout; never for another clone or a worktree."""
    try:
        found = _package_home(pointer)
        return found if (found / "core").resolve() == (root / "core").resolve() else None
    except (NoHome, OSError, RuntimeError):
        return None


def home(
    explicit: _Path | None = None,
    called: _Path | None = None,
    env: Mapping[str, str] = os.environ,
    root: Path = ROOT,
    *,
    pointer: Path | None = None,
) -> Path:
    """Prefer an explicit home, the environment, the call path, then the install's record or a clone's root.

    A clone that is a manager itself is its own home. One that only holds the code of an installed
    manager is not: a script called by its path there acts on that manager.
    """
    selected = explicit or env.get("MANAGER_HOME")
    if selected:
        return Path(selected)
    if called:
        # Normalise relative invocations without following the home's core link.
        script = absolute(Path(called))
        if script.parent.name == "bin" and script.parent.parent.name == "core":
            called_home = script.parents[2]
            if called_home != root:
                return called_home
    if pointer is None:
        pointer = config_home(env) / "chief-of-staff" / "home"
    if kind(root) == "clone":
        return root if (root / "manager.toml").exists() else _installed_from(root, pointer) or root
    return _package_home(pointer)
