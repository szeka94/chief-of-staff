"""Git for a worker whose sandbox has none: commit its folder and push its own branch.

These commands run outside the worker's sandbox, on files the worker wrote. So nothing in those files
may decide what runs: hooks, filters and file watchers are off, nested repositories are refused, and
the git data itself is closed to the worker (codex_access.py).
"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Mapping
from pathlib import Path

import own_repos

BRANCH = re.compile(r"(?:feat|fix)/[A-Za-z0-9][\w.-]*(?:/[\w.-]+)*")
SCRIPT = re.compile(r"[\w.-]+(?:/[\w.-]+)*\.(?:sh|bash|py|js|cjs|mjs|ts|rb|pl)\b")
CI = re.compile(r"\.github/|\.gitlab-ci|\.circleci/|(?:.*/)?[^/]*deploy", re.IGNORECASE)
KEEP = (
    "PATH",
    "HOME",
    "USER",
    "LANG",
    "SSH_AUTH_SOCK",
    "XDG_RUNTIME_DIR",
    "XDG_CONFIG_HOME",
    "DBUS_SESSION_BUS_ADDRESS",
)
SAFE = {
    "core.hooksPath": "/dev/null",
    "core.fsmonitor": "false",
    "rerere.enabled": "false",
    "commit.gpgSign": "false",
    "gc.auto": "0",
    "maintenance.auto": "false",
    "submodule.recurse": "false",
    "push.followTags": "false",
    "protocol.ext.allow": "never",
}
TIMEOUT = 120.0


class NotAllowedError(Exception):
    """A limit the worker hit; the text says which and what to do."""


def clean_env(env: Mapping[str, str]) -> dict[str, str]:
    """The environment outward commands get: a sign-in, never a git or gh setting."""
    return {k: env[k] for k in KEEP if k in env} | {"GIT_TERMINAL_PROMPT": "0", "GH_PROMPT_DISABLED": "1"}


class Tree:
    """The worker's folder: the top of a clone or of a linked worktree."""

    def __init__(self, folder: Path, env: Mapping[str, str], repos: list[own_repos.Repo]) -> None:
        """Refuse a folder whose git data is not its own."""
        self.folder, self.env, self.repos = folder.resolve(), clean_env(env), repos
        dot = self.folder / ".git"
        if dot.is_symlink() or not dot.exists():
            raise NotAllowedError(f"{self.folder} is not the top of a git checkout")
        # Filters named in .gitattributes run the owner's configured programs: name each one, empty.
        names = self._run("config", "--name-only", "--get-regexp", r"^filter\.", ok=(0, 1)).split()
        self.filters = {name: "false" if name.endswith(".required") else "" for name in names}

    def _run(self, *args: str, text: str | None = None, ok: tuple[int, ...] = (0,)) -> str:
        settings = SAFE | getattr(self, "filters", {})
        argv = ["git", "-C", str(self.folder), *(a for k, v in settings.items() for a in ("-c", f"{k}={v}")), *args]
        try:
            done = subprocess.run(
                argv, env=self.env, input=text, capture_output=True, text=True, timeout=TIMEOUT, check=False
            )
        except subprocess.TimeoutExpired:
            raise NotAllowedError(f"git {args[0]} took too long") from None
        if done.returncode not in ok:
            raise NotAllowedError(f"git {args[0]} failed: {done.stderr.strip()[-800:]}")
        return done.stdout

    def branch(self) -> str:
        """The worker's own branch, when it is one it may commit to."""
        name = self._run("symbolic-ref", "-q", "--short", "HEAD", ok=(0, 1)).strip()
        if not BRANCH.fullmatch(name) or ".." in name:
            where = name or "no branch"
            raise NotAllowedError(f"this folder is on {where}: only a feat/ or fix/ branch is a worker's own")
        return name

    def _no_nested(self) -> None:
        links = [e.split("\t", 1)[1] for e in self._run("ls-files", "-s", "-z").split("\0") if e.startswith("160000 ")]
        if links:
            raise NotAllowedError(f"{links[0]} is a repository inside this one: ask your initiative manager to commit")

    def commit(self, message: str) -> str:
        """Commit everything changed in the folder, without hooks."""
        branch = self.branch()
        if not message.strip():
            raise NotAllowedError("give a commit message")
        self._no_nested()
        if "filter=" in self._run("show", "HEAD:.gitattributes", ok=(0, 128)):
            raise NotAllowedError("this repository uses git filters: ask your initiative manager to commit")
        self._run("add", "-A", "--", ".")
        try:
            self._no_nested()
        except NotAllowedError:
            self._run("reset", "-q")
            raise
        if not self._run("diff", "--cached", "--name-only", "--no-ext-diff"):
            raise NotAllowedError("nothing to commit")
        self._run("commit", "-q", "--no-verify", "-F", "-", text=message)
        return f"{self._run('rev-parse', '--short', 'HEAD').strip()} on {branch}"

    def repo(self) -> own_repos.Repo:
        """The initiative's repo this checkout pushes to."""
        said = [self._run("config", "--get-all", f"remote.origin.{key}", ok=(0, 1)) for key in ("pushurl", "url")]
        urls = set((said[0] or said[1]).split())
        found = own_repos.of_remote(urls.pop(), self.repos) if len(urls) == 1 else None
        if found is None:
            raise NotAllowedError("origin is not one of this initiative's own repos")
        return found

    def _guarded(self, base: str) -> set[str]:
        """The files CI runs, from the base branch: its workflows, and the scripts they name in turn."""
        files = set(self._run("ls-tree", "-r", "--name-only", "-z", base).split("\0")) - {""}
        found = {f for f in files if CI.match(f)}
        queue = [f for f in found if f.startswith(".github/")]
        while queue:
            text = self._run("show", f"{base}:{queue.pop()}")
            named = {n.removeprefix("./") for n in SCRIPT.findall(text)}
            new = {f for f in files if f in named or any(f.endswith("/" + n) for n in named if "/" in n)} - found
            found |= new
            queue.extend(new)
        return found

    def push(self) -> tuple[str, own_repos.Repo, str]:
        """Push the branch as it is committed: never forced, no tags, no CI files."""
        branch, repo = self.branch(), self.repo()
        if not repo.base:
            raise NotAllowedError(f"no base branch is set for {repo.name}: ask your initiative manager to push")
        base = f"refs/remotes/origin/{repo.base}"
        fetch = ("fetch", "-q", "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head", "origin")
        self._run(*fetch, f"+refs/heads/{repo.base}:{base}")
        sha = self._run("rev-parse", "HEAD").strip()
        diff = ("diff", "--name-only", "--no-renames", "--no-ext-diff", "-z")
        changed = set(self._run(*diff, f"{base}...{sha}").split("\0"))
        guarded = self._guarded(base)
        held = sorted(f for f in changed if f and (f in guarded or CI.match(f)))
        if held:
            names = ", ".join(held[:10])
            raise NotAllowedError(f"these files run in CI or deploy, so your initiative manager pushes them: {names}")
        self._run("push", "-q", "--no-verify", "--no-recurse-submodules", "origin", f"{sha}:refs/heads/{branch}")
        return branch, repo, sha
