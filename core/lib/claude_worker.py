"""What a Claude worker is started with beside its launcher, and what in its folder could undo that."""

from __future__ import annotations

import json
import os
import re
import stat
import string
from collections.abc import Iterator, Mapping
from pathlib import Path

import launcher_servers
import paths
from initiative import Initiative

HUB_PROGRAM = "cos-mcp.py"
WORD = string.ascii_letters + string.digits + "_"
MADE = frozenset(WORD + "-+=.~/")  # what a value made at each start is written with, like a token
Leaves = dict[tuple[str, ...], str]
SPLIT = re.compile(r"[\s=:,;\"'()|&<>]+")
# python -m server.main: the first of its names
MODULE = re.compile(r"(?<!\S)[\"']?-[bBdEiIOPqsSuvx]{0,5}m\s*[\"']?(\w+)")
ENDINGS = (".py", ".js", ".mjs", ".cjs", ".ts", ".sh")  # what `node ./server` finds without it
STARTS = ("__main__.py", "package.json", "index.js", "index.mjs", "index.cjs", "index.ts")
FOLDER = re.compile(r"\$PWD\b|\$\{PWD\b[^}]{0,100}\}|\$\(pwd\)|`pwd`")
SEARCHED = (
    "RUBYLIB",
    "PERL5LIB",
    "CLASSPATH",
    "PATH",
    "PYTHONPATH",
    "PYTHONHOME",
    "NODE_PATH",
    "LD_LIBRARY_PATH",
    "LD_PRELOAD",
)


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


def _mode(path: str) -> int:
    """What kind of file is there; 0 for none, also when a token is no possible name."""
    try:
        return Path(path).stat().st_mode
    except OSError:
        return 0


def _supplies(word: str, here: Path, root: Path) -> bool:
    """Whether a program that is given this word finds a file of the worker's checkout `root` by it."""
    path = os.path.realpath(here / word)
    if not Path(path).is_relative_to(root):
        return False
    if Path(word).is_absolute() or any(stat.S_ISREG(_mode(path + ending)) for ending in ("", *ENDINGS)):
        return True
    # A bare word is often a command that a folder shares its name with: then only a folder that can be run counts.
    runs = re.search(r"[./]", word) or any(_mode(f"{path}/{name}") for name in STARTS)
    return stat.S_ISDIR(_mode(path)) and bool(runs)


def _runs_here(server: launcher_servers.Server, here: Path, root: Path) -> bool:
    """Whether a server leads into the worker's checkout `root`, where a branch writes the files.

    It starts in the worker's folder, so a file or a module named without its whole path is one there. What a
    program looks up in that folder by itself, as `npx` does, can't be seen from here.
    """
    texts = [FOLDER.sub(lambda _: str(here), text) for _, text in _leaves(server) if text[:1] != "\0"]
    if any(_supplies(word, here, root) for text in texts for word in filter(None, (text, *SPLIT.split(text)))):
        return True
    line = " ".join(str(text) for text in (server.get("command", ""), *server.get("args", ())))
    if any(_mode(str(here / name)) or _mode(str(here / f"{name}.py")) for name in MODULE.findall(line)):
        return True
    env = server.get("env") or {}
    # A place to look for code that isn't a whole path, or is empty, is below the worker's folder.
    return any(not Path(part).is_absolute() for name in SEARCHED if name in env for part in str(env[name]).split(":"))


def _fits(said: str, first: str, again: str) -> bool:
    """Whether a value differs from two of the same launcher's only in the part that is new at each start.

    That part is never an option or a file: a branch could choose it.
    """
    start = os.path.commonprefix((first, again)).rstrip(WORD)
    rest, other = first[len(start) :], again[len(start) :]
    end = os.path.commonprefix((rest[::-1], other[::-1])).rstrip(WORD)[::-1]
    if first == again or len(said) < len(start) + len(end) or not (said.startswith(start) and said.endswith(end)):
        return False
    new = said[len(start) : len(said) - len(end)]
    return MADE.issuperset(new) and not new.startswith("-") and ".." not in new and not _mode(new)


def _differ(ini: Initiative, said: Leaves, env: Mapping[str, str]) -> bool:
    """Whether these servers are others than the launcher loads in the initiative's own folder.

    Only a variable or a header may differ, in what is made anew at each start, like a token: for that the
    launcher is asked there twice.
    """

    def ask() -> Leaves:
        return dict(_leaves(launcher_servers.loaded(ini.launcher, ini.folder.resolve(), env)[1]))

    first = ask()
    if said.keys() != first.keys():
        return True
    left = [at for at in said if first[at] != said[at]]
    if any(at[1:2] not in (("env",), ("headers",)) for at in left):
        return True
    again = ask() if left else first
    return again.keys() != first.keys() or not all(_fits(said[at], first[at], again[at]) for at in left)


def _refused(ini: Initiative, here: Path, env: Mapping[str, str]) -> str:
    """Why a branch may decide what the launcher starts in `here`; empty when it can't."""
    home = ini.folder.resolve()
    named, servers = launcher_servers.loaded(ini.launcher, here, env)
    root = _top(here) if _top(here) != _top(home) else here
    # A link in the worktree can be replaced, and one elsewhere can lead there.
    inside = [path for path in named if any(p.is_relative_to(root) for p in (_at(path), path.resolve()))]
    if inside:
        return (
            f"takes its tool servers from the worker's own checkout ({inside[0]}), where a branch can change them: "
            "let it name a file outside, or take the line out"
        )
    if runs := [name for name, server in servers.items() if _runs_here(server, here, root)]:
        return (
            f"starts {runs[0]} from the worker's own checkout, where a branch can change what it runs: let it name "
            "the main checkout's file, or take the line out"
        )
    if _differ(ini, dict(_leaves(servers)), env):
        return (
            f"loads other tool servers in {here} than in {home}, so a branch may decide which: let it take them "
            "from one place, or take the line out"
        )
    return ""


def args(ini: Initiative, folder: Path, machine: Mapping[str, str]) -> list[str]:
    """The arguments that keep it to its own tool servers; none unless `worker_servers` is set.

    A launcher may take its list of servers from the folder it starts in. In a worktree the branch decides
    what that file says, so then the worker doesn't start. The launcher is asked, since most are scripts: once
    there, and once in the initiative's own folder, since it may pass on what the file says without its name.
    """
    own, here = ini.worker_args(), folder.resolve()
    if not own or here == ini.folder.resolve():
        return own
    env = {**machine, **ini.env}
    # Asked again before it is refused: a token new at each start can happen to look like an option.
    if _refused(ini, here, env) and (why := _refused(ini, here, env)):
        raise ValueError(f"worker_servers is set, but {ini.launcher} {why}")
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
