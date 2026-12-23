"""The Codex home of each unattended worker, apart from the owner's own.

The owner's Codex home brings things that run outside a worker's sandbox: "always allow" command
rules, plugins, and MCP servers such as a browser. A worker's home has none of them, only its own skills
(codex_skills.py) and tool servers (launcher_servers.py). It shares only the login, through a link, so
there is one sign-in. Conversations stay the worker's own: Codex gives every session tools that read,
rename and archive any conversation in its home, and nothing turns them off.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import time
import uuid
from collections.abc import Mapping
from pathlib import Path

import codex_proxy
import launcher_servers
import own_ticket

SHARED = ("auth.json", "auth.lock")
HOME = ".local/state/cos/codex-worker"  # in it a folder per initiative, in that one per worker
UNUSED = 14 * 86400.0  # seconds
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


def new(user_home: Path, initiative: str) -> Path:
    """The Codex home of a worker about to start."""
    return user_home / HOME / initiative / uuid.uuid4().hex[:12]


def of_record(user_home: Path, initiative: str, record: Path) -> Path | None:
    """The home a conversation of this initiative's workers is in; None when it is elsewhere."""
    home = next((p.parent for p in record.parents if p.name == "sessions"), None)
    return home if home and home.is_relative_to(user_home / HOME / initiative) else None


def stores(user_home: Path) -> list[Path]:
    """Where Codex conversations are kept: each worker's, then the owner's.

    Between them, folders shared by an initiative's workers at first (still resumable), and the one
    all workers shared before that: read, never resumed.
    """
    workers = user_home / HOME
    kept = [*workers.glob("*/*/sessions"), *workers.glob("*/sessions")]
    return [*sorted(kept), workers / "sessions", user_home / ".codex/sessions"]


def _in_use() -> str:
    """The environments of the owner's running processes: a worker's names its home."""
    found = []
    for path in Path("/proc").glob("[0-9]*/environ"):
        with contextlib.suppress(OSError):  # not the owner's, or gone
            found.append(path.read_bytes().decode(errors="replace"))
    return "\n".join(found)


def _tidy(homes: Path) -> None:
    """Take the skills and the settings (they may hold keys) out of homes long unused; a resume makes them anew."""
    old = [c for c in homes.glob("*/config.toml") if time.time() - c.stat().st_mtime > UNUSED]
    running = _in_use() if old else ""
    for config in old:
        if str(config.parent) not in running:
            shutil.rmtree(config.parent / "skills", ignore_errors=True)
            for name in (codex_proxy.FILE, own_ticket.WAY, config.name):
                (config.parent / name).unlink(missing_ok=True)


def prepare(user_home: Path, home: Path, servers: Mapping[str, codex_proxy.Server] | None = None) -> None:
    """Make a worker's Codex home, or bring it back to what it should be. `servers` are its tool servers."""
    own = user_home / ".codex"
    if not (own / "auth.json").is_file():
        raise ValueError("Codex has no saved sign-in (~/.codex/auth.json): run `codex login` once")
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    _tidy(home.parent)
    (own / "auth.lock").touch()
    for name in SHARED:
        _link(home / name, own / name)
    if (home / "sessions").is_symlink():
        raise ValueError(f"{home / 'sessions'} is a link: workers would reach the conversations behind it")
    rules = home / "rules"
    if rules.is_symlink() or (rules.is_dir() and any(rules.iterdir())):
        raise ValueError(f"{rules} must be empty: its rules would run commands outside the workers' sandbox")
    codex_proxy.write(home, servers or {})
    settings = launcher_servers.codex_settings(servers or {}, home)
    fresh = home / f"config.toml.{os.getpid()}"
    fresh.touch(mode=0o600)
    fresh.write_text(CONFIG + _defaults(own / "config.toml") + settings, encoding="utf-8")
    fresh.replace(home / "config.toml")
