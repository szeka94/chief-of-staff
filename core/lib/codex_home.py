"""The Codex home of an initiative's unattended workers, apart from the owner's own.

The owner's Codex home brings things that run outside a worker's sandbox: "always allow" command
rules, plugins, and MCP servers such as a browser. A worker's home has none of them. It shares only
the login, through a link, so there is one sign-in. Conversations stay within the initiative: Codex
gives every session tools that read, rename and archive any conversation in its home, and nothing turns
them off.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

SHARED = ("auth.json", "auth.lock")
HOME = ".local/state/cos/codex-worker"  # one folder per initiative in it
DEFAULT = re.compile(r'^(?:model|model_reasoning_effort)\s*=\s*"[\w./:-]+"', re.MULTILINE)
CONFIG = """# Written by the hub at every worker start (core/lib/codex_home.py); edits are lost.
# What a worker may do is passed on its command line (core/lib/codex_access.py).
"""


def _defaults(config: Path) -> str:
    """The owner's model and effort, the only settings taken from his configuration."""
    text = config.read_text(encoding="utf-8") if config.is_file() else ""
    top = re.split(r"^\s*\[", text, maxsplit=1, flags=re.MULTILINE)[0]
    return "".join(f"{m.group(0)}\n" for m in DEFAULT.finditer(top))


def _link(link: Path, target: Path) -> None:
    """Point the worker's file at the owner's, also when Codex left a file in the link's place.

    A newer sign-in in its place may have used up the owner's: only the owner can sign in again, and
    that makes his the newer one, so the next start puts the link back.
    """
    if link.is_symlink() and link.readlink() == target:
        return
    if (
        link.is_file()
        and not link.is_symlink()
        and link.stat().st_mtime > target.stat().st_mtime
        and link.stat().st_size
    ):
        raise ValueError(f"Codex kept a newer sign-in in {link}, apart from the owner's: he runs `codex login` once")
    fresh = link.with_name(f"{link.name}.{os.getpid()}")
    fresh.symlink_to(target)
    fresh.replace(link)


def store(user_home: Path, initiative: str) -> Path:
    """Where the conversations of an initiative's workers are kept."""
    return user_home / HOME / initiative / "sessions"


def stores(user_home: Path) -> list[Path]:
    """Where Codex conversations are kept: the workers' of each initiative, then the owner's.

    Between them, the one folder all workers shared at first: read, never resumed.
    """
    workers = user_home / HOME
    return [*sorted(workers.glob("*/sessions")), workers / "sessions", user_home / ".codex/sessions"]


def prepare(user_home: Path, initiative: str) -> Path:
    """Make the Codex home of an initiative's workers, or bring it back to what it should be."""
    own = user_home / ".codex"
    if not (own / "auth.json").is_file():
        raise ValueError("Codex has no saved sign-in (~/.codex/auth.json): run `codex login` once")
    home = store(user_home, initiative).parent
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    (own / "auth.lock").touch()
    for name in SHARED:
        _link(home / name, own / name)
    if (home / "sessions").is_symlink():
        raise ValueError(f"{home / 'sessions'} is a link: workers would reach the conversations behind it")
    rules = home / "rules"
    if rules.is_symlink() or (rules.is_dir() and any(rules.iterdir())):
        raise ValueError(f"{rules} must be empty: its rules would run commands outside the workers' sandbox")
    fresh = home / f"config.toml.{os.getpid()}"
    fresh.write_text(CONFIG + _defaults(own / "config.toml"), encoding="utf-8")
    fresh.replace(home / "config.toml")
    return home
