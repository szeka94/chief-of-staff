"""Read-only completion check for the default backup reminder ask."""

from __future__ import annotations

import subprocess
from collections.abc import Mapping
from importlib import import_module
from pathlib import Path
from typing import cast

ASK_ID = "backup"
DECLINED = "declined"
_GIT_TIMEOUT = 15
_COMPLETION_CHECK = (
    "PYTHONPATH=core/lib python3 -c 'from pathlib import Path; from backup_ask import is_done; "
    "raise SystemExit(not is_done(Path()))'"
)


def _read_table(path: Path) -> Mapping[str, object]:
    return cast(Mapping[str, object], import_module("flat_toml").loads(path.read_text(encoding="utf-8")))


def _git(home: Path, *args: str) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(
            ["git", "-C", str(home), *args],
            capture_output=True,
            text=True,
            timeout=_GIT_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def has_remote(home: Path) -> bool:
    """Return True when ``home`` is the root of a Git worktree with a remote."""
    prefix = _git(home, "rev-parse", "--show-prefix")
    if prefix is None or prefix.returncode != 0 or prefix.stdout.strip():
        return False
    result = _git(home, "remote")
    return result is not None and result.returncode == 0 and bool(result.stdout.strip())


def is_declined(home: Path) -> bool:
    """Return True when ``home/manager.toml`` sets ``[backup].choice`` to ``"declined"``."""
    config = home / "manager.toml"
    if not config.is_file():
        return False
    try:
        data = _read_table(config)
    except (OSError, ValueError):
        return False
    backup = data.get("backup")
    if not isinstance(backup, dict):
        return False
    return backup.get("choice") == DECLINED


def is_done(home: Path) -> bool:
    """Return True when the backup ask's completion condition is met for ``home``."""
    return has_remote(home) or is_declined(home)


def is_seeded_backup_ask(ask: Mapping[str, object]) -> bool:
    """Recognize the core backup reminder by its origin and completion check."""
    return (
        ask.get("id") == ASK_ID
        and ask.get("origin") == "core"
        and ask.get("done_when") == _COMPLETION_CHECK
    )


def needs_backup_reminder(home: Path) -> bool:
    """Return True when ``home`` has an open core backup ask whose check fails."""
    ask_path = home / "asks" / f"{ASK_ID}.toml"
    if not ask_path.is_file():
        return False
    try:
        data = _read_table(ask_path)
    except (OSError, ValueError):
        return False
    return is_seeded_backup_ask(data) and not is_done(home)
