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
import re
import shlex
import shutil
import socket
import subprocess
import sys
from collections import Counter
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import urlsplit

import codex_access
import codex_ask
import codex_cli
import codex_home
import codex_proxy
import codex_skills
import initiative
import launcher_servers
import mcp_ask
import paths

RESULTS = ".local/state/cos/codex-check"  # one file per initiative, below the user's home
ONLY_CLAUDE = (
    "Only Claude has, on purpose: Claude Code's own skills (like code-review) and plugins, the project's workflows, "
    "claude.ai connectors, Claude in Chrome."
)
SHOWN = 12  # names in one line
PLAIN = re.compile(r"[\w .:()-]+")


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
    return ", ".join(name if PLAIN.fullmatch(name) else ascii(name) for name in sorted(names)[:SHOWN]) + more


def _digest(skill: Path) -> str:
    """The content of a skill's folder: every regular file with its path."""
    whole = hashlib.sha256()
    for at, folders, files in os.walk(skill):
        folders.sort()
        for name in sorted(files):
            path = Path(at) / name
            if path.is_file():
                whole.update(str(path.relative_to(skill)).encode() + b"\0" + path.read_bytes() + b"\0")
    return whole.hexdigest()


def claude_skills(folder: Path, user_home: Path, scratch: Path) -> dict[str, Path]:
    """The skills Claude Code reads, by name; the user's own wins over a project's of the same name.

    The project's are copied to `scratch` first: a worker can leave a link there, and none is followed.
    """
    codex_skills.unpack(folder, scratch / "skills")
    codex_skills.commands(folder, scratch / "commands")
    own = user_home / codex_skills.CLAUDE
    # `synced` holds the claude.ai account's skills, a folder per account (Claude shows them as anthropic-skills:…).
    roots = (*sorted(own.glob("synced/*")), scratch / "commands", scratch / "skills", own)
    found = {skill.name: skill for root in roots for skill in codex_skills.skills_in(root)}
    left_out = {skill.resolve() for skill in codex_skills.mixed(user_home)}
    return {
        name: skill
        for name, skill in found.items()
        if skill.resolve() not in left_out and not codex_skills.for_owner(skill / "SKILL.md")
    }


def _offers(path: Path) -> bool:
    """Whether Codex shows this skill to the model: its own setting can keep it for the user."""
    setting = path.parent / "agents/openai.yaml"
    text = setting.read_text(encoding="utf-8", errors="replace") if setting.is_file() else ""
    return re.search(r"allow_implicit_invocation[\"']?\s*:\s*false", text, re.IGNORECASE) is None


def skills(claude: dict[str, Path], codex: codex_ask.Loaded) -> tuple[list[str], list[str]]:
    """What is fine and what is wrong about the skills."""
    offered = [path for path in codex.skills if _offers(path)]
    count = Counter(path.parent.name for path in offered)
    folders = {path.parent.name: path.parent for path in offered}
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
    same = ", ".join(name if PLAIN.fullmatch(name) else ascii(name) for name in sorted(set(both) - set(other)))
    return [f"Skills: {len(both) - len(other)} the same as Claude Code" + (f": {same}." if same else ".")], wrong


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


class Given(NamedTuple):
    """One server a worker gets: what it offers, and what Codex really has of it."""

    offered: list[dict[str, Any]]
    loaded: list[str]


def _one(name: str, listed: launcher_servers.Listed, given: Given) -> tuple[list[str], list[str]]:
    declared = {tool["name"]: (tool.get("annotations") or {}).get("readOnlyHint") is True for tool in given.offered}
    gone = [tool for tool in listed.names() if tool not in declared]
    writes = [tool for tool in listed.tools if declared.get(tool) is False]
    due = [tool for tool in listed.names() if tool not in {*gone, *writes}]
    fine = f"{name} ({listed.environment}): {len(due)} of {len(declared)} tools, the ones its list names."
    found = (
        ("listed, but the server doesn't have", gone),
        ("refused to a worker, since they don't declare a read (list them as checked)", writes),
        ("listed, but Codex doesn't load", [tool for tool in due if tool not in given.loaded]),
        ("Codex loads, though not listed", [tool for tool in given.loaded if tool not in due]),
    )
    return [fine], [f"{name}: {what}: {_names(tools)}" for what, tools in found if tools]


def servers(
    found: dict[str, launcher_servers.Server], lists: dict[str, launcher_servers.Listed], given: dict[str, Given]
) -> tuple[list[str], list[str]]:
    """What is fine and what is wrong about the tool servers, given what the launcher loads and the list allows."""
    fine: list[str] = []
    wrong = [
        f"{launcher_servers.LIST} lists {name}, which its Claude launcher doesn't load"
        for name in lists
        if name not in found
    ]
    for name, server in found.items():
        if why := launcher_servers.why_not(name, server):
            fine.append(f"{name}: left out on purpose, {why}.")
        elif name not in lists:
            at = ascii(launcher_servers.where(server))
            wrong.append(f"{name}: nobody decided what of it a Codex worker gets ({launcher_servers.LIST}, at = {at})")
        elif not lists[name].names():
            fine.append(f"{name}: left out on purpose, its list in {launcher_servers.LIST} is empty.")
        elif lists[name].at != launcher_servers.where(server):
            at = ascii(launcher_servers.where(server))
            wrong.append(f"{name}: refused, it is at {at} now, not where {launcher_servers.LIST} has it")
        elif not given[name].offered and _switched_off(server):
            fine.append(f"{name}: not running now, for Claude neither.")
        elif not given[name].offered:
            wrong.append(f"{name}: did not start, or offers no tools")
        else:
            said = _one(name, lists[name], given[name])
            fine += said[0]
            wrong += said[1]
    return fine, wrong


def _offered(server: codex_proxy.Server, env: Mapping[str, str], clock: Callable[[], float]) -> list[dict[str, Any]]:
    try:
        with mcp_ask.tools(server.server, mcp_ask.Place(Path(server.folder), env, clock)) as tools:
            return tools.listing()
    except ValueError:
        return []


def check(root: Path, ini: initiative.Initiative, folder: Path, clock: Callable[[], float]) -> Report:
    """Compare a Codex worker and a Claude worker of this initiative in `folder`."""
    machine, user_home, *_ = paths.machine()
    binary = codex_cli.check(root).binary
    env = {**machine, **ini.env}
    lists = launcher_servers.allowed(ini.notes)
    found = launcher_servers.record(shlex.split(ini.launcher), ini.folder, env) if ini.launcher else {}
    behind = launcher_servers.proxied(launcher_servers.split(found, lists)[0], lists, ini.folder)
    offered = {name: _offered(server, env, clock) for name, server in behind.items()}
    home = codex_home.new(user_home, ini.name)
    try:
        codex_home.prepare(user_home, home, behind)
        left_out = codex_skills.fill(home, folder, user_home)
        mixed = [skill.name for skill in codex_skills.mixed(user_home)]
        place = codex_access.Place(ini.notes, folder, user_home, home)
        settings = codex_access.settings(
            place, ini.env, machine=machine, proxy=codex_cli.has_feature(binary, codex_access.PROXY)
        )
        codex = codex_ask.loaded([binary, *settings], folder, {**env, "CODEX_HOME": str(home)}, clock)
        given = {name: Given(offered[name], codex.servers.get(name, [])) for name in behind}
        compared = (
            skills(claude_skills(folder, user_home, home / "claude-skills"), codex),
            servers(found, lists, given),
        )
    finally:
        shutil.rmtree(home, ignore_errors=True)
    return Report(
        [line for fine, _ in compared for line in fine] + [ONLY_CLAUDE],
        [line for _, wrong in compared for line in wrong]
        + ([f"commands whose name can't be a skill's: {_names(left_out)}"] if left_out else [])
        + (
            [f"skills left out, as one inside is only yours to start or can't be read: {_names(mixed)}"]
            if mixed
            else []
        ),
        {name: sorted(tool["name"] for tool in tools) for name, tools in offered.items()},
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
