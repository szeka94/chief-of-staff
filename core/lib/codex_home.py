"""The Codex home that unattended workers share, apart from the owner's own.

The owner's Codex home brings things that run outside a worker's sandbox: "always allow" command
rules, plugins, and MCP servers such as a browser. A worker's home has none of them. It shares only
the login (through a link, so there is one sign-in) and the conversations (so a worker can be read
and resumed like any other).
"""

from __future__ import annotations

import os
import re
from pathlib import Path

SHARED = ("auth.json", "auth.lock", "sessions")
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


def prepare(user_home: Path) -> Path:
    """Make the workers' Codex home, or bring it back to what it should be, and return it."""
    own = user_home / ".codex"
    if not (own / "auth.json").is_file():
        raise ValueError("Codex has no saved sign-in (~/.codex/auth.json): run `codex login` once")
    home = user_home / ".local/state/cos/codex-worker"
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    (own / "sessions").mkdir(exist_ok=True)
    (own / "auth.lock").touch()
    for name in SHARED:
        _link(home / name, own / name)
    rules = home / "rules"
    if rules.is_symlink() or (rules.is_dir() and any(rules.iterdir())):
        raise ValueError(f"{rules} must be empty: its rules would run commands outside the workers' sandbox")
    fresh = home / f"config.toml.{os.getpid()}"
    fresh.write_text(CONFIG + _defaults(own / "config.toml"), encoding="utf-8")
    fresh.replace(home / "config.toml")
    return home
