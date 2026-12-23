"""Choose the Codex CLI that workers run on, and check that it can do what a start asks."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import NamedTuple

import flat_toml
import paths

EFFORT = re.compile(r"[a-z][a-z0-9_-]{0,31}")
NEEDED = "--no-daemon"  # without it a worker may join a shared server that has another tab's hub
TIMEOUT = 15.0  # s: each question to the CLI is answered from its own files


class Wanted(NamedTuple):
    """The model and effort a start asks for; empty means Codex's own settings."""

    model: str = ""
    effort: str = ""


DEFAULTS = Wanted()


class Cli(NamedTuple):
    """The checked executable and how it names its version."""

    binary: str
    version: str


def _ask(binary: str, *args: str) -> str:
    """What the CLI prints; "" when it doesn't answer."""
    try:
        done = subprocess.run(
            [binary, *args], stdin=subprocess.DEVNULL, capture_output=True, timeout=TIMEOUT, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout.decode("utf-8", errors="replace") if done.returncode == 0 else ""


def _binary(home: Path) -> str:
    """`[codex] command` in the manager's manager.toml, or the `codex` on PATH."""
    settings = home / "manager.toml"
    section = flat_toml.loads(settings.read_text(encoding="utf-8")).get("codex") if settings.is_file() else None
    command = section.get("command", "") if isinstance(section, dict) else ""
    env, _, _, _ = paths.machine()
    if not command:
        found = shutil.which("codex", path=env.get("PATH", ""))
        if not found:
            raise ValueError("codex is not on PATH; install it, or set [codex] command in manager.toml to its path")
        return found
    path = Path(str(command)).expanduser()
    if not path.is_absolute() or not path.is_file() or not os.access(path, os.X_OK):
        raise ValueError(f"manager.toml [codex] command: {command} is not an executable file's full path")
    return str(path)


def _efforts(binary: str) -> dict[str, list[str]]:
    """The efforts of each model this CLI and its account know; empty when it can't say."""
    try:
        models = json.loads(_ask(binary, "debug", "models"))["models"]
        return {m["slug"]: [e["effort"] for e in m.get("supported_reasoning_levels") or []] for m in models}
    except (ValueError, TypeError, KeyError):
        return {}


def has_feature(binary: str, name: str) -> bool:
    """Whether this CLI knows the feature; no when it can't say, or has removed it."""
    rows = [line.split() for line in _ask(binary, "features", "list").splitlines()]
    return any(row[0] == name and "removed" not in row for row in rows if row)


def check(home: Path, wanted: Wanted = DEFAULTS) -> Cli:
    """Refuse, before any tab opens, a CLI, model or effort that would end in a dead worker."""
    model, effort = wanted
    if effort and not EFFORT.fullmatch(effort):
        raise ValueError("effort must be one word, e.g. medium")
    binary = _binary(home)
    version = _ask(binary, "--version").strip() or "unknown version"
    if NEEDED not in _ask(binary, "--help"):
        raise ValueError(
            f"{binary} ({version}) can't run a worker: it has no {NEEDED}. "
            "Use a newer codex: update this one, or name another in manager.toml, [codex] command"
        )
    known = _efforts(binary)
    if model and known and model not in known:
        raise ValueError(f"{binary} ({version}) doesn't offer {model}; it has {', '.join(sorted(known))}")
    levels = known.get(model, [])
    if effort and levels and effort not in levels:
        raise ValueError(f"{model} has no effort {effort}; it has {', '.join(levels)}")
    return Cli(binary, version)
