"""Whether a Codex worker has what a Claude worker of the same initiative has.

Skills are compared by name and content, tool servers by what the initiative's Claude launcher loads.
What is left out on purpose is named with the reason. What is wrong is apart from that: a skill or a
listed tool that a Codex worker doesn't get, or gets otherwise, and a server nobody decided about.

It asks Codex itself, with the settings a worker starts with, in a Codex home made for the question.
"""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import socket
import subprocess
import sys
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlsplit

import codex_access
import codex_ask
import codex_cli
import codex_home
import codex_skills
import initiative
import launcher_servers
import paths

RESULTS = ".local/state/cos/codex-check"  # one file per initiative, below the user's home
ONLY_CLAUDE = "Only Claude has, on purpose: claude.ai connectors, Claude in Chrome, Claude Code plugins."
SHOWN = 12  # names in one line


class Report(NamedTuple):
    """What the check found, and every tool each server offers (to see a new one the next day)."""

    fine: list[str]
    wrong: list[str]
    offered: dict[str, list[str]]

    def text(self) -> str:
        """For a preview: what is wrong first."""
        return "\n".join([*(f"WRONG: {line}" for line in self.wrong), *self.fine])


def _names(names: list[str]) -> str:
    more = f" and {len(names) - SHOWN} more" if len(names) > SHOWN else ""
    return ", ".join(sorted(names)[:SHOWN]) + more


def _digest(skill: Path) -> str:
    """The content of a skill's folder: every regular file with its path."""
    whole = hashlib.sha256()
    for at, folders, files in os.walk(skill, followlinks=True):
        folders.sort()
        for name in sorted(files):
            path = Path(at) / name
            if path.is_file():
                whole.update(str(path.relative_to(skill)).encode() + b"\0" + path.read_bytes() + b"\0")
    return whole.hexdigest()


def claude_skills(folder: Path, user_home: Path) -> dict[str, Path]:
    """The skill folders Claude Code reads, by name; the user's own wins over a project's of the same name."""
    found: dict[str, Path] = {}
    own = user_home / codex_skills.CLAUDE
    # `synced` holds the claude.ai account's skills, a folder per account (Claude shows them as anthropic-skills:…).
    for root in (*sorted(own.glob("synced/*")), folder / codex_skills.CLAUDE, own):
        if root.is_dir():
            found.update({skill.name: skill for skill in root.iterdir() if (skill / "SKILL.md").is_file()})
    return found


def skills(claude: dict[str, Path], codex: codex_ask.Loaded) -> tuple[list[str], list[str]]:
    """What is fine and what is wrong about the skills."""
    count = Counter(path.parent.name for path in codex.skills)
    folders = {path.parent.name: path.parent for path in codex.skills}
    errors = {Path(path).parent.name: why for path, why in codex.errors.items()}
    missing = [name + (f" ({errors[name]})" if name in errors else "") for name in claude if name not in folders]
    both = sorted(claude.keys() & folders.keys())
    other = [name for name in both if _digest(claude[name]) != _digest(folders[name])]
    wrong = [
        f"{what}: {_names(names)}"
        for what, names in (
            ("skills only Claude has", missing),
            ("skills only Codex has", [name for name in folders if name not in claude]),
            ("skills with other content in Codex", other),
            ("skills Codex shows twice", [name for name, times in count.items() if times > 1]),
        )
        if names
    ]
    return [f"Skills: {len(both) - len(other)} the same as Claude Code."], wrong


def _switched_off(server: launcher_servers.Server) -> bool:
    """Whether nothing listens at a local server's address: then a Claude worker doesn't have it either."""
    at = urlsplit(str(server.get("url", "")))
    if not at.hostname:
        return False
    try:
        with socket.create_connection((at.hostname, at.port or 80), timeout=5):
            return False
    except OSError:
        return True


def servers(
    found: dict[str, launcher_servers.Server], tools: dict[str, launcher_servers.Listed], codex: codex_ask.Loaded
) -> tuple[list[str], list[str]]:
    """What is fine and what is wrong about the tool servers, given what the launcher loads and the list allows."""
    fine: list[str] = []
    wrong = [
        f"{launcher_servers.LIST} lists {name}, which its Claude launcher doesn't load"
        for name in tools
        if name not in found
    ]
    for name, server in found.items():
        if why := launcher_servers.why_not(name, server):
            fine.append(f"{name}: left out on purpose, {why}.")
        elif name not in tools:
            wrong.append(f"{name}: nobody decided which of its tools a Codex worker gets ({launcher_servers.LIST})")
        elif not tools[name].names():
            fine.append(f"{name}: left out on purpose, its list in {launcher_servers.LIST} is empty.")
        elif not codex.servers.get(name) and _switched_off(server):
            fine.append(f"{name}: not running now, for Claude neither.")
        elif not (offered := codex.servers.get(name)):
            wrong.append(f"{name}: did not start for Codex, or offers no tools")
        else:
            gone = [tool for tool in tools[name].names() if tool not in offered]
            writes = [tool for tool in tools[name].tools if offered.get(tool) is False]
            given = len(tools[name].names()) - len(gone) - len(writes)
            fine.append(f"{name}: {given} of {len(offered)} tools, the ones its list names.")
            if gone:
                wrong.append(f"{name}: listed, but the server doesn't have: {_names(gone)}")
            if writes:
                wrong.append(
                    f"{name}: refused to a worker, since they don't declare a read (list them as checked): "
                    f"{_names(writes)}"
                )
    return fine, wrong


def check(root: Path, ini: initiative.Initiative, folder: Path, clock: Callable[[], float]) -> Report:
    """Compare a Codex worker and a Claude worker of this initiative in `folder`."""
    machine, user_home, *_ = paths.machine()
    binary = codex_cli.check(root).binary
    env = {**machine, **ini.env}
    tools = launcher_servers.allowed(ini.notes)
    found = launcher_servers.record(shlex.split(ini.launcher), ini.folder, env) if ini.launcher else {}
    given, _ = launcher_servers.split(found, tools)
    home = codex_home.new(user_home, ini.name)
    try:
        codex_home.prepare(user_home, home, launcher_servers.codex_settings(given, None, ini.folder))
        codex_skills.fill(home, folder, user_home)
        place = codex_access.Place(ini.notes, folder, user_home, home)
        settings = codex_access.settings(
            place, ini.env, machine=machine, proxy=codex_cli.has_feature(binary, codex_access.PROXY)
        )
        codex = codex_ask.loaded([binary, *settings], folder, {**env, "CODEX_HOME": str(home)}, clock)
        compared = (skills(claude_skills(folder, user_home), codex), servers(found, tools, codex))
    finally:
        shutil.rmtree(home, ignore_errors=True)
    return Report(
        [line for fine, _ in compared for line in fine] + [ONLY_CLAUDE],
        [line for _, wrong in compared for line in wrong],
        {name: sorted(offered) for name, offered in codex.servers.items() if name in given},
    )


def attempt(root: Path, ini: initiative.Initiative, folder: Path, clock: Callable[[], float]) -> Report:
    """The check, or as its one finding why it could not run."""
    try:
        return check(root, ini, folder, clock)
    except (OSError, ValueError) as exc:
        return Report([], [f"the check could not run: {exc}"], {})


def result(user_home: Path, name: str) -> Path:
    """Where the daily check of an initiative leaves what it found."""
    return user_home / RESULTS / f"{name}.json"


def start(root: Path, name: str) -> None:
    """Run the check on its own: a launcher and its servers can take minutes to start."""
    subprocess.Popen(
        [sys.executable, str(paths.ROOT / "core/bin/codex-check.py"), str(root), name],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def main(root: str, name: str, clock: Callable[[], float], now: Callable[[], float]) -> int:
    """Check one initiative in its own folder and leave the result for the signal source."""
    ini = initiative.load(Path(root), name)
    report = attempt(Path(root), ini, ini.folder, clock)
    path = result(paths.machine()[1], name)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fresh = path.with_suffix(f".{os.getpid()}")
    fresh.write_text(json.dumps({"when": now(), **report._asdict()}), encoding="utf-8")
    fresh.replace(path)
    return 0
