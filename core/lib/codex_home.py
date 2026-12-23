"""The Codex home that unattended workers share, apart from the owner's own.

The owner's Codex home brings things that run outside a worker's sandbox: "always allow" command
rules, plugins, and MCP servers such as a browser. A worker's home has none of them. It shares only
the login, through a link, so there is one sign-in. Conversations are the workers' own: Codex gives
every session tools that rename and archive any conversation in its home, and nothing turns them off.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

SHARED = ("auth.json", "auth.lock")
HOME = ".local/state/cos/codex-worker"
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
    if link.is_symlink() and link.readlink() == target:
        return
    if link.is_symlink() or link.exists():
        raise ValueError(f"{link} should be a link to {target}: move it away")
    link.symlink_to(target)


def stores(user_home: Path) -> tuple[Path, Path]:
    """Where Codex conversations are kept: the workers', then the owner's."""
    return user_home / HOME / "sessions", user_home / ".codex/sessions"


def prepare(user_home: Path) -> Path:
    """Make the workers' Codex home, or bring it back to what it should be, and return it."""
    own = user_home / ".codex"
    if not (own / "auth.json").is_file():
        raise ValueError("Codex has no saved sign-in (~/.codex/auth.json): run `codex login` once")
    home = user_home / HOME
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
