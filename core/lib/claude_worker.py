"""What a Claude worker is started with beside its launcher, and what in its folder could undo that."""

from __future__ import annotations

import json
import os
import string
from collections.abc import Container, Iterator, Mapping
from pathlib import Path

import launcher_servers
import paths
from initiative import Initiative

HUB_PROGRAM = "cos-mcp.py"
WORD = string.ascii_letters + string.digits + "_"
# What a value made at each start is written with, like a token or a port. A / only where it leads nowhere.
MADE = frozenset(WORD + "-+=.~")
MADE_IN = {"env": MADE | {"/"}, "headers": MADE | {"/"}}
Leaves = dict[tuple[str, ...], str]


def _at(path: Path) -> Path:
    """Where the file itself is, not what it links to."""
    return path.parent.resolve() / path.name


def _top(folder: Path) -> Path:
    """The checkout this folder is in, or the folder itself."""
    return next((at for at in (folder, *folder.parents) if (at / ".git").exists()), folder)


def _leaves(value: object, at: tuple[str, ...] = ()) -> Iterator[tuple[tuple[str, ...], str]]:
    """Every single value in what a launcher loads, with its place."""
    inside = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ()
    if value and inside:
        for key, inner in inside:
            yield from _leaves(inner, (*at, str(key)))
    else:
        yield at, value if isinstance(value, str) else f"\0{json.dumps(value)}"


def _moved(text: str, here: Path, home: Path) -> set[str]:
    """What this value would be, had the launcher been started in `home` instead of `here`."""
    tops = str(_top(here)), str(_top(home))
    return {text, *(text.replace(str(here), to).replace(*tops) for to in (str(home), tops[1]))}


def _fits(said: str, first: str, again: str, made: Container[str]) -> bool:
    """Whether a value differs from two of the same launcher's only in the part that is new at each start.

    That part may hold only characters in `made`.
    """
    start = os.path.commonprefix((first, again)).rstrip(WORD)
    rest, other = first[len(start) :], again[len(start) :]
    end = os.path.commonprefix((rest[::-1], other[::-1])).rstrip(WORD)[::-1]
    if len(said) < len(start) + len(end) or not (said.startswith(start) and said.endswith(end)):
        return False
    new = said[len(start) : len(said) - len(end)]
    return ".." not in new and all(letter in made for letter in new)


def _differ(ini: Initiative, here: Path, servers: object, env: Mapping[str, str]) -> bool:
    """Whether the launcher loads other servers in `here` than in the initiative's own folder.

    Its own place may differ, and so may what it makes anew at each start: for that it is asked there twice.
    """
    home = ini.folder.resolve()

    def ask() -> Leaves:
        return dict(_leaves(launcher_servers.loaded(ini.launcher, home, env)[1]))

    said = {at: _moved(text, here, home) for at, text in _leaves(servers)}
    first = ask()
    if said.keys() != first.keys():
        return True
    left = [at for at in said if first[at] not in said[at]]
    again = ask() if left else first
    if again.keys() != first.keys():
        return True
    return not all(
        first[at] != again[at]
        and any(_fits(text, first[at], again[at], MADE_IN.get("".join(at[1:2]), MADE)) for text in said[at])
        for at in left
    )


def args(ini: Initiative, folder: Path, machine: Mapping[str, str]) -> list[str]:
    """The arguments that keep it to its own tool servers; none unless `worker_servers` is set.

    A launcher may take its list of servers from the folder it starts in. In a worktree the branch decides
    what that file says, so then the worker doesn't start. The launcher is asked, since most are scripts: once
    there, and once in the initiative's own folder, since it may pass on what the file says without its name.
    """
    own, here, home = ini.worker_args(), folder.resolve(), ini.folder.resolve()
    if not own or here == home:
        return own
    env = {**machine, **ini.env}
    named, servers = launcher_servers.loaded(ini.launcher, here, env)
    root = _top(here) if _top(here) != _top(home) else here
    # A link in the worktree can be replaced, and one elsewhere can lead there.
    inside = [path for path in named if any(p.is_relative_to(root) for p in (_at(path), path.resolve()))]
    if inside:
        raise ValueError(
            f"worker_servers is set, but {ini.launcher} takes its tool servers from the worker's own checkout "
            f"({inside[0]}), where a branch can change them: let it name a file outside, or take the line out"
        )
    if _differ(ini, here, servers, env):
        raise ValueError(
            f"worker_servers is set, but {ini.launcher} loads other tool servers in {here} than in {home}, so a "
            "branch may decide which: let it take them from one place, or take the line out"
        )
    return own


def resumed(ini: Initiative, folder: Path, harness: str) -> list[str]:
    """The same for a worker that is resumed, which no `cos check` came before."""
    if ini.problems:  # one may be the very line that keeps its workers to their own servers
        raise ValueError(f"{ini.name}: initiative.toml has {len(ini.problems)} problem(s): {'; '.join(ini.problems)}")
    return args(ini, folder, paths.machine()[0]) if harness == "claude" else []


def _rows(settings: Mapping[str, object], key: str) -> list[object] | None:
    rows = settings.get(key)
    return rows if isinstance(rows, list) else None


def _is_hub(row: object, server: str) -> bool:
    command = row.get("serverCommand") if isinstance(row, dict) else None
    named = isinstance(row, dict) and row.get("serverName") == server
    return named or (isinstance(command, list) and any(HUB_PROGRAM in str(word) for word in command))


def without_hub(folder: Path, user_home: Path, server: str) -> str:
    """A note for whoever opens it when Claude Code's settings would take the hub from it; empty otherwise."""
    for path in (*(folder / ".claude" / name for name in ("settings.json", "settings.local.json")),
                 user_home / ".claude/settings.json"):  # fmt: skip
        try:
            settings = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue  # not there, or not read by Claude Code either
        if not isinstance(settings, dict):
            continue
        allowed, denied = _rows(settings, "allowedMcpServers"), _rows(settings, "deniedMcpServers")
        if (allowed is not None and not any(_is_hub(row, server) for row in allowed)) or any(
            _is_hub(row, server) for row in denied or []
        ):
            return (
                f"\nIt probably has no hub: {path} doesn't allow the server {server!r} (allowedMcpServers, "
                "deniedMcpServers). Then it can't report or be messaged: look with read_agent"
            )
    return ""
