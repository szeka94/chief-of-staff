"""What no pi agent may do by a standing rule: reach a protected branch, a protected address or a browser.

Pure checks over words that policy.py has already split; policy.py decides what a hit means. They
catch a command that names what it does. An agent that runs code it wrote can still do any of this:
the wall is branch protection on the remote, a login on the gateway, or an OS sandbox.
"""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Iterable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import NamedTuple

from shell_split import SHELL_READS, Part, split

Words = tuple[str, ...]

BRANCHES = ("main", "master")  # refused everywhere, whatever an initiative's file says
BRANCH = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]*")
ENDPOINT = re.compile(r"(\[[0-9a-fA-F:.]+\]|[A-Za-z0-9.-]+):(\d{1,5})")

_GIT_VALUES = {
    "-C",
    "-c",
    "--git-dir",
    "--work-tree",
    "--namespace",
    "--config-env",
    "--attr-source",
    "--super-prefix",
    "--shallow-file",
}
_PUSH_FLAGS = {
    "--set-upstream",
    "--quiet",
    "--verbose",
    "--dry-run",
    "--porcelain",
    "--progress",
    "--no-progress",
    "--verify",
    "--no-verify",
    "--atomic",
    "--thin",
    "--no-thin",
    "--delete",
    "--follow-tags",
    "--ipv4",
    "--ipv6",
    "--",
}
_PUSH_SHORT = re.compile(r"-[uqvnd46]+")
_LOOPBACK = re.compile(
    r"(?i)(?<![\w.-])(?:(?:[\w-]+\.)*localhost|127(?:\.\d{1,3}){1,3}|0\.0\.0\.0|\[?::1\b|\[?::ffff:127\.|2130706433|0x7f)"
)
_API_PATH = re.compile(r"/(?:merge|merges|git/refs|contents)(?:$|[/?])")
_API_MUTATION = re.compile(
    r"(?i)\b(?:mergePullRequest|enablePullRequestAutoMerge|enqueuePullRequest|mergeBranch|updateRefs?|deleteRef|"
    r"createCommitOnBranch)\b|query=@"
)
_BROWSER = {
    "browser",
    "browsers",
    "chrome",
    "chromium",
    "devtools",
    "firefox",
    "playwright",
    "puppeteer",
    "selenium",
    "webdriver",
    "cdp",
}
_BROWSER_COMMAND = re.compile(
    r"(?:google-)?chrome(?:-[a-z-]+)?|chromium(?:-browser)?|firefox|brave-browser|microsoft-edge"
)
_BROWSER_SERVER = re.compile(r"chrome-devtools|playwright/mcp|playwright-mcp|server-puppeteer|puppeteer-mcp")
_SHELLS = {"sh", "bash", "dash", "zsh"}
_AGENT_CONFIG = {".claude", ".cursor", ".pi", ".vscode"}
_TALK = (("git", "commit"), ("gh", "pr"), ("gh", "issue"))  # commands whose text only mentions things
_MAX_PORT = 65535
_RUNNERS = {"npx", "bunx", "uvx", "pnpm", "yarn", "npm", "bun", "uv"}


class Limits(NamedTuple):
    """One initiative's protected branches and addresses, on top of what is refused everywhere."""

    branches: tuple[str, ...] = ()
    endpoints: tuple[str, ...] = ()


def valid_branch(name: object) -> bool:
    """A plain branch name: no pattern, no refs/heads/ prefix."""
    return isinstance(name, str) and bool(BRANCH.fullmatch(name)) and not name.startswith("refs/")


def valid_endpoint(address: object) -> bool:
    """A host:port."""
    match = ENDPOINT.fullmatch(address) if isinstance(address, str) else None
    return match is not None and 0 < int(match[2]) <= _MAX_PORT


def git_args(words: Sequence[str]) -> list[str]:
    """The subcommand and its arguments, past git's own options."""
    args = iter(words[1:])
    for word in args:
        if word in _GIT_VALUES:
            next(args, None)
        elif not word.startswith("-"):
            return [word, *args]
    return []


def git_folder(words: Sequence[str], cwd: Path) -> Path:
    """The folder `git -C <dir>…` runs in; each -C is relative to the one before."""
    args, folder = iter(words[1:]), cwd
    for word in args:
        if word == "-C":
            folder /= Path(next(args, "")).expanduser()
        elif word in _GIT_VALUES:
            next(args, None)
        elif not word.startswith("-"):
            break
    return folder


def default_branches(folders: Iterable[Path]) -> tuple[str, ...]:
    """The remotes' default branches, as far as these clones have them recorded; never asks the remote."""
    found = []
    for folder in dict.fromkeys(folders):
        command = ["git", "-C", str(folder), "for-each-ref", "--format=%(refname) %(symref)", "refs/remotes/*/HEAD"]
        try:
            run = subprocess.run(command, capture_output=True, text=True, timeout=2, check=False)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            continue
        for line in run.stdout.splitlines():
            name, _, target = line.partition(" ")
            found.append(target.removeprefix(name.removesuffix("HEAD")))
    return tuple(branch for branch in dict.fromkeys(found) if branch)


def push_blocked(words: Sequence[str], branches: Iterable[str]) -> str:
    """Why this git command may not run as a push ("" when it may, or isn't one)."""
    args = git_args(words)
    if args[:1] in (["send-pack"], ["http-push"]) or args[:2] == ["subtree", "push"]:
        return "only the owner can allow a push other than a plain git push"
    if args[:1] != ["push"]:
        return ""
    if any(word in ("-c", "--config-env") for word in words[1 : len(words) - len(args)]):
        return "only the owner can allow a push with its own git settings"
    refs, rest = [], iter(args[1:])
    for arg in rest:
        if arg in ("-o", "--push-option"):
            next(rest, None)
        elif not arg.startswith("-"):
            refs.append(arg)
        elif arg not in _PUSH_FLAGS and not _PUSH_SHORT.fullmatch(arg) and not arg.startswith("--push-option="):
            return "only the owner can allow a push with force, every branch or an unknown option"
    protected = {branch.lower() for branch in (*BRANCHES, *branches)}
    if not refs[1:]:
        return "only the owner can allow a push with no explicit branch"
    return next((why for ref in refs[1:] if (why := _ref_blocked(ref, protected))), "")


def _ref_blocked(ref: str, protected: set[str]) -> str:
    target = ref.rsplit(":", 1)[-1]
    if ref.startswith("+"):
        return "only the owner can allow a force push"
    if target in ("", "HEAD", "@") or "$" in ref or re.search(r"[*?\[\]{}~^\\]", target):
        return "only the owner can allow a push with no explicit branch"
    branch = target.removeprefix("refs/").removeprefix("heads/").lower()
    if branch in protected:
        return f"only the owner can allow a push to {branch}, a protected branch"
    return ""


def api_blocked(words: Sequence[str]) -> bool:
    """Whether a `gh api` call merges, moves a branch or commits to one, past `gh pr merge` and `git push`."""
    if tuple(words[:2]) != ("gh", "api"):
        return False
    if "graphql" in words:
        return any(_API_MUTATION.search(word) or word.startswith("--input") for word in words)
    text = " ".join(words)
    method = re.search(r"(?:^| )(?:-X|--method)[ =]?([A-Za-z]+)", text)
    fields = re.search(r" (?:-[fF]|--field|--raw-field|--input)", text)
    writes = method[1].upper() not in ("GET", "HEAD") if method else fields is not None
    return writes and any(_API_PATH.search(word) for word in words[2:])


class _Losing(NamedTuple):
    """The options that make a git command lose work: long ones, and the letters of short ones."""

    long: tuple[str, ...]
    letters: str = ""


_LOSING = {
    "reset": _Losing(("--hard", "--merge", "--keep")),
    "switch": _Losing(("--force", "--discard-changes", "--force-create"), "fC"),
    "branch": _Losing(("--force",), "DfMC"),
    "worktree": _Losing(("--force",), "f"),
    "rm": _Losing(("--force",), "f"),
    "mv": _Losing(("--force",), "f"),
    "checkout": _Losing(("--force", "--", "--pathspec-from-file", "--ours", "--theirs"), "fBp"),
    "checkout-index": _Losing(("--force",), "f"),
    "restore": _Losing(("--worktree",), "W"),
}


def loses_work(words: Sequence[str], cwd: Path) -> str:
    """The word that makes a git command drop uncommitted work or an unmerged branch ("" when none does).

    An allow rule covers such a command only when the rule has that word itself, so `Bash(git *)`
    or `Bash(git checkout *)` never does. An operand of `checkout` that exists as a file is a path.
    """
    verb, *args = git_args(words) or [""]
    operands = [arg for arg in args if not arg.startswith("-")]
    letters = set("".join(arg[1:] for arg in args if re.fullmatch(r"-[A-Za-z]+", arg)))
    if verb == "stash":
        return "" if operands[:1] in (["list"], ["show"]) else verb
    if verb == "clean":
        return "" if "--dry-run" in args or "n" in letters else verb
    if verb == "restore" and "--staged" not in args and "S" not in letters:
        return verb
    losing = _LOSING.get(verb, _Losing(()))
    found = next((arg for arg in args if _is_option(arg, losing)), "")
    if found or verb != "checkout" or "b" in letters or "--orphan" in args:
        return found
    folder = git_folder(words, cwd)
    paths = len(operands) > 1 or any(os.path.lexists(folder / operand) for operand in operands)
    return operands[-1] if paths else ""


def _is_option(arg: str, options: _Losing) -> bool:
    short = re.fullmatch(r"-[A-Za-z]+", arg) is not None and bool(set(arg[1:]) & set(options.letters))
    return short or arg.split("=", 1)[0] in options.long


def _reaches(text: str, endpoint: str) -> bool:
    host, port = endpoint.rsplit(":", 1)
    if not _LOOPBACK.match(host):
        return re.search(rf"(?i)(?<![\w.-]){re.escape(host)}:{port}(?!\d)", text) is not None
    if re.search(rf"[^\s:]:{port}(?!\w)", text):
        return True  # Any host with this port: this machine answers to more names than localhost.
    return _LOOPBACK.search(text) is not None and re.search(rf"(?<!\w){port}(?!\w)", text) is not None


def endpoint_in(texts: Iterable[str], endpoints: Sequence[str]) -> str:
    """The first protected address one of these texts names, "" for none."""
    if not endpoints:
        return ""
    return next((endpoint for text in texts for endpoint in endpoints if _reaches(text, endpoint)), "")


def strings(value: object, skip: frozenset[str] = frozenset()) -> Iterator[str]:
    """Every string inside a tool's input, except under the keys in `skip`."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for key, item in value.items():
            if key not in skip:
                yield from strings(item, skip)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from strings(item, skip)


def is_browser_tool(server: str, method: str) -> bool:
    """Whether an MCP tool drives a browser, its own server's or one behind a gateway."""
    return bool(_BROWSER & set(re.split(r"[^a-z]+", f"{server} {method}".lower())))


def is_browser_command(words: Sequence[str]) -> bool:
    """Whether a shell command starts a browser or a browser's MCP server."""
    return bool(words) and (
        _BROWSER_COMMAND.fullmatch(words[0]) is not None
        or _BROWSER_SERVER.search(words[0]) is not None
        or (words[0] in _RUNNERS and any(_BROWSER_SERVER.search(word) for word in words[1:]))
    )


def git_in(script: str) -> list[Words]:
    """The git commands in a `sh -c` script; one that can't be split counts as a push to anywhere."""
    try:
        return [git for _, words in split(script) for git in git_commands(words)]
    except ValueError:
        return [("git", "push")] if "push" in script else []


def git_commands(words: Sequence[str]) -> list[Words]:
    """The git commands a shell command runs: itself, or behind a wrapper (timeout, xargs, sh -c)."""
    if not words or words[0] in SHELL_READS or words[0] in ("echo", "printf"):
        return []
    if words[0] == "git":
        return [tuple(words)]
    if words[0] in _SHELLS:
        return [git for w in words[1:] if re.search(r"\bgit\s", w) for git in git_in(w)]
    return next(([("git", *words[i + 1 :])] for i, w in enumerate(words) if i and Path(w).name == "git"), [])


def covers(pattern: str, words: Words, cwd: Path) -> bool:
    """Whether an allow rule may cover this shell command.

    A git command that loses work, or brings its own settings (`-c alias.x='!…'` runs anything), must
    be named in the rule.
    """
    risky = {word for git in git_commands(words) for word in (loses_work(git, cwd), _own_settings(git)) if word}
    return risky <= set(pattern.split())


def _own_settings(words: Sequence[str]) -> str:
    before = words[1 : len(words) - len(git_args(words))]
    return next(
        (
            word
            for word in before
            if word in ("-c", "--config-env") or word.startswith(("--config-env=", "--exec-path="))
        ),
        "",
    )


def over(server: str, method: str, words: Words, limits: Limits) -> str:
    """Why a browser, or a change to a protected branch, is refused; "" when the call is neither."""
    if is_browser_tool(server, method) or is_browser_command(words):
        return "only the owner can allow a browser: it runs outside any sandbox and opens files and local addresses"
    if api_blocked(words):
        return "only the owner can allow a merge or a change to a branch through GitHub's API"
    return next(filter(None, (push_blocked(git, limits.branches) for git in git_commands(words))), "")


def with_default_branches(limits: Limits, parts: Sequence[Part], cwd: Path) -> Limits:
    """Add the remotes' default branches when the call has a push, from the folders it may run in."""
    pushes = [git for part in parts for git in git_commands(part.words) if "push" in git]
    if not pushes:
        return limits
    starts = [cwd, *(path for part in parts if part.words[:1] == ("cd",) for path in part.paths)]
    folders = [git_folder(git, start) for git in pushes for start in starts]
    return limits._replace(branches=(*limits.branches, *default_branches(folders)))


def endpoint_of(
    server: str, args: Mapping[str, object], parts: Sequence[Part], endpoints: Sequence[str], reach: str
) -> str:
    """The protected address this call goes to, or writes into an agent's or MCP config; "" for none.

    `reach` is where the call's MCP server itself is: its address, or the command that starts it.
    """
    texts: list[str] = []
    if server:
        # A ticket may mention an address; a URL, a command or a script goes there.
        runs = {key: value for key, value in args.items() if key in ("command", "code", "script", "function")}
        texts = [reach, *strings(runs), *(text for text in strings(args) if not re.search(r"\s", text))]
    elif any(part.words for part in parts):
        acting = [p for p in parts if p.words[:1] and p.words[0] not in SHELL_READS and p.words[:2] not in _TALK]
        # All of them at once: one part can name the port and another the host.
        texts = [" ".join(" ".join((part.command, *part.words)) for part in acting)]
    elif any("mcp" in path.name.lower() or _AGENT_CONFIG & set(path.parts) for part in parts for path in part.paths):
        texts = list(strings(args, frozenset(("path", "file_path", "oldText", "old_string"))))
    return endpoint_in(texts, endpoints)
