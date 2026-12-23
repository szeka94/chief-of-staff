"""Git for a worker whose sandbox has none: commit its folder and push its own branch.

These commands run outside the worker's sandbox, on files the worker can still change while they run.
A check first is no protection: a file can become a link to a secret between the check and the read.
So every command that reads the folder runs where only the folder, its git data and the system's
programs exist, without a network (`_inside`). The rest (`_run`) reads git data alone, which is closed
to the worker (codex_access.py). Fetch and push (`_online`) have the owner's sign-in, so they run from
an empty repository of their own and never read the checkout's settings. Hooks and file
watchers are off, and so are filters, but for Git's large files (LFS) inside: without that filter an
unchanged large file could look changed. A changed file with a filter, and a change to what has one, are
refused: a large file needs an upload that a push without hooks doesn't make.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import NamedTuple

import own_repos
import watched_files

BRANCH = re.compile(r"(?:feat|fix)/[A-Za-z0-9][\w.-]*(?:/[\w.-]+)*")
WORD = re.compile(r"[\w.-]+(?:/[\w.-]+)*")
SCRIPT = re.compile(r".+\.(?:sh|bash|py|js|cjs|mjs|ts|rb|pl)\b")  # the longest part of a word that ends as one
SHELL = (".sh", ".bash")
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
    "diff.ignoreSubmodules": "all",  # else git runs in a submodule, by the settings the submodule has
    "push.followTags": "false",
    "protocol.ext.allow": "never",
}
TIMEOUT = 120.0
SYSTEM = ("/usr", "/bin", "/lib", "/lib64")
WRITES = ("add", "reset", "commit")  # the only commands on the worker's folder that may write git data
LFS = Path("/usr/bin/git-lfs")
RULES = (".gitattributes", ".lfsconfig")  # what git runs on files, and where large files are uploaded
SCRATCH = "/scratch"  # a folder in memory, inside
IGNORES = "/ignores"  # where the owner's global ignore file is, inside
BY_HAND = "Don't run git by hand in the folder: files there could run as you"


class NotAllowedError(Exception):
    """A limit the worker hit; the text says which and what to do."""


def clean_env(env: Mapping[str, str]) -> dict[str, str]:
    """The environment outward commands get: a sign-in, never a git or gh setting."""
    return (
        {k: env[k] for k in KEEP if k in env}
        | {"GIT_TERMINAL_PROMPT": "0", "GH_PROMPT_DISABLED": "1"}
        | {
            "GIT_NO_LAZY_FETCH": "1",  # a missing object is an error, never a download with the checkout's settings
            "GIT_NO_REPLACE_OBJECTS": "1",  # every commit is read as it is pushed
        }
    )


def git_dirs(folder: Path, env: Mapping[str, str]) -> tuple[Path, Path] | None:
    """The git data of the checkout whose top is `folder`: its own, and the clone's it belongs to."""
    dot = folder / ".git"
    if dot.is_symlink() or not dot.exists():
        return None
    ask = ["git", "-C", str(folder), "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir"]
    done = subprocess.run(ask, env=clean_env(env), capture_output=True, text=True, timeout=TIMEOUT, check=False)
    found = [Path(line).resolve() for line in done.stdout.splitlines()]
    if done.returncode or len(found) != len(("own", "common")):
        return None
    own, common = found
    # A linked worktree's git data names the folder back; a `.git` that points elsewhere is not its own.
    back = own / "gitdir"
    mine = own == dot if dot.is_dir() else back.is_file() and Path(back.read_text().strip()) == dot
    return (own, common) if mine else None


def repo_name(folder: Path, env: Mapping[str, str], repos: list[own_repos.Repo]) -> str:
    """The initiative's repo this folder is a checkout of, or empty."""
    try:
        return Tree(folder, env, repos).repo().name
    except NotAllowedError:
        return ""


class Outgoing(NamedTuple):
    """What a push would send, the changed files that wait for a manager, and those a reviewer is shown."""

    branch: str
    repo: own_repos.Repo
    base: str
    sha: str
    held: list[str]
    shown: list[str]
    named: list[str]  # those of `shown` a message always names


class Tree:
    """The worker's folder: the top of a clone or of a linked worktree."""

    def __init__(
        self, folder: Path, env: Mapping[str, str], repos: list[own_repos.Repo], closed: Sequence[str] = ()
    ) -> None:
        """Refuse a folder whose git data is not its own. A change to `closed` paths is never pushed."""
        self.folder, self.env, self.repos = folder.resolve(), clean_env(env), repos
        self.closed = tuple(f"{path.strip('/')}/".casefold() for path in closed)
        dirs = git_dirs(self.folder, env)
        if dirs is None:
            raise NotAllowedError(f"{self.folder} is not the top of a git checkout")
        self.own, self.common = dirs
        # Filters named in .gitattributes run the owner's configured programs: name each one, empty.
        names = self._run("config", "-z", "--name-only", "--get-regexp", r"^filter\.", ok=(0, 1)).split("\0")
        self.filters = {name: "false" if name.endswith(".required") else "" for name in names if name}

    def _run(self, *args: str, ok: tuple[int, ...] = (0,)) -> str:
        """Git on the git data alone, from a folder that holds nothing of the worker's."""
        return self._git([], {}, args, None, ok, {**self.env, "GIT_DIR": str(self.own)})

    def _online(self, known: str, *args: str) -> str:
        """Git with the owner's sign-in, from an empty repository that has only this one's objects.

        `known` is a commit both sides have, so a fetch doesn't download the history again. Prints the
        commit fetched to refs/got, if any.
        """
        with tempfile.TemporaryDirectory(prefix="cos-git-") as tmp:
            env = {**self.env, "GIT_DIR": tmp, "GIT_OBJECT_DIRECTORY": str(self.common / "objects")}

            def run(*args: str) -> str:
                return self._git([], {}, args, None, (0,), env)

            run("init", "-q", "--bare", "--template=")
            if known:
                run("update-ref", "refs/known", known)
            run(*args)
            return run("for-each-ref", "--format=%(objectname)", "refs/got").strip()

    def _inside(self, *args: str, text: str | None = None) -> str:
        """Git on the worker's folder, where no other file of the owner's exists."""
        bwrap, git = shutil.which("bwrap", path=self.env.get("PATH")), Path("/usr/bin/git")
        if bwrap is None or not git.is_file():
            raise NotAllowedError("committing needs bubblewrap (`bwrap`) and /usr/bin/git on this machine")
        config = {key: self._run("config", "--get", key, ok=(0, 1)).strip() for key in ("user.name", "user.email")}
        jail = [bwrap, "--unshare-all", "--die-with-parent", "--new-session", "--clearenv"]
        jail += [arg for path in SYSTEM for arg in ("--ro-bind-try", path, path)]
        jail += ["--dev", "/dev", "--ro-bind", str(self.folder), str(self.folder)]
        # git-lfs keeps a copy of what it reads: where nothing may be written, in memory.
        jail += [*(["--bind"] if args[0] in WRITES else ["--tmpfs", SCRATCH, "--ro-bind"]), *[str(self.common)] * 2]
        said = self._run("config", "--type=path", "--get", "core.excludesFile", ok=(0, 1)).strip()
        ignores = Path(said or Path(self.env.get("HOME", "/")) / ".config/git/ignore")
        if ignores.is_file():
            jail += ["--ro-bind", str(ignores.resolve()), IGNORES]
            config["core.excludesFile"] = IGNORES
        if LFS.is_file():
            config |= {
                "filter.lfs.clean": "git-lfs clean -- %f",
                "filter.lfs.process": "git-lfs filter-process",
                "filter.lfs.required": "true",
            } | ({} if args[0] in WRITES else {"lfs.storage": SCRATCH})
        config["core.quotePath"] = "true"  # so a name that is not UTF-8 comes escaped, whatever the repository sets
        shown = {"PATH": "/usr/bin:/bin", "HOME": "/", "GIT_DIR": str(self.own), "GIT_WORK_TREE": str(self.folder)}
        shown["GIT_ATTR_SOURCE"] = "HEAD"  # not a .gitattributes in the folder: an ignored one is never staged
        jail += [arg for key, value in shown.items() for arg in ("--setenv", key, value)]
        return self._git([*jail, "--chdir", str(self.folder), "--"], config, args, text, (0,), self.env)

    def _git(
        self,
        before: list[str],
        config: dict[str, str],
        args: tuple[str, ...],
        text: str | None,
        ok: tuple[int, ...],
        env: dict[str, str],
    ) -> str:
        settings = SAFE | getattr(self, "filters", {}) | config
        program = "/usr/bin/git" if before else "git"
        argv = [*before, program, *(a for k, v in settings.items() for a in ("-c", f"{k}={v}")), *args]
        try:
            done = subprocess.run(
                argv,
                env=env,
                cwd="/",
                input=None if text is None else text.encode(),
                capture_output=True,
                timeout=TIMEOUT,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise NotAllowedError(f"git {args[0]} took too long") from None
        if done.returncode not in ok:
            raise NotAllowedError(f"git {args[0]} failed: {done.stderr.decode(errors='replace').strip()[-800:]}")
        return done.stdout.decode()  # not `text=True`: that turns a carriage return into a line break

    def branch(self) -> str:
        """The worker's own branch, when it is one it may commit to."""
        name = self._run("symbolic-ref", "-q", "--short", "HEAD", ok=(0, 1)).strip()
        if not BRANCH.fullmatch(name) or ".." in name:
            where = name or "no branch"
            raise NotAllowedError(f"this folder is on {where}: only a feat/ or fix/ branch is a worker's own")
        return name

    def _no_nested(self) -> None:
        links = [
            e.split("\t", 1)[1] for e in self._inside("ls-files", "-s", "-z").split("\0") if e.startswith("160000 ")
        ]
        if links:
            raise NotAllowedError(f"{links[0]!a} is a repository inside this one: delete it, then commit again")

    def _no_filtered(self) -> None:
        """Refuse what is staged when it needs a filter's program, or changes which files have one."""
        names = [n for n in self._inside("diff", "--cached", "--name-only", "--no-renames", "-z").split("\0") if n]
        if rules := [n for n in names if n.rsplit("/", 1)[-1].casefold() in RULES]:
            raise NotAllowedError(
                f"{rules[0]!a} decides what git runs on files or where it sends them: undo your change to it"
            )
        kept = self._inside("diff", "--cached", "--name-only", "--no-renames", "--diff-filter=d", "-z")
        if not kept:
            return
        said = self._inside("check-attr", "--cached", "-z", "--stdin", "filter", text=kept).split("\0")
        filtered = [name for name, value in zip(said[::3], said[2::3]) if value not in ("unspecified", "unset")]
        if filtered:
            raise NotAllowedError(
                f"these changed files go through a git filter (like LFS), which a Codex worker can't push: "
                f"{watched_files.listed(filtered)}. Undo the change to them, or hand it to your initiative manager"
            )

    def changes(self) -> str:
        """Every changed and new file, one a line, with a name that could be read as two quoted."""
        self._no_nested()
        only = ("--untracked-files=all", "--no-renames", "--ignore-submodules=all")
        return self._inside("status", "--short", *only) or "nothing changed"

    def commit(self, message: str) -> str:
        """Commit everything changed in the folder, without hooks."""
        branch = self.branch()
        if not message.strip():
            raise NotAllowedError("give a commit message")
        self._no_nested()
        try:
            self._inside("add", "-A", "--", ".")
            self._no_nested()
            self._no_filtered()
        except UnicodeDecodeError:
            self._inside("reset", "-q")
            raise NotAllowedError("a file name is not UTF-8: rename the file") from None
        except BaseException:
            self._inside("reset", "-q")
            raise
        if not self._inside("diff", "--cached", "--name-only", "--no-ext-diff"):
            raise NotAllowedError("nothing to commit")
        self._inside("commit", "-q", "--no-verify", "-F", "-", text=message)
        return f"{self._run('rev-parse', '--short', 'HEAD').strip()} on {branch}"

    def _origin(self) -> tuple[str, own_repos.Repo]:
        """The address this checkout pushes to, and the initiative's repo it is."""
        said = [self._run("config", "--get-all", f"remote.origin.{key}", ok=(0, 1)) for key in ("pushurl", "url")]
        urls = set((said[0] or said[1]).split())
        url = urls.pop() if len(urls) == 1 else ""
        found = own_repos.of_remote(url, self.repos)
        if found is None:
            raise NotAllowedError("origin is not one of this initiative's own repos")
        return url, found

    def repo(self) -> own_repos.Repo:
        """The initiative's repo this checkout pushes to."""
        return self._origin()[1]

    def messages(self, base: str) -> str:
        """What the branch's own commits say: none that came with a merge, or that another branch on GitHub has."""
        others = ("--not", f"refs/remotes/origin/{base}", f"--exclude=origin/{self.branch()}", "--remotes")
        try:
            return self._run("log", "--format=%B", "--first-parent", "--no-merges", "HEAD", *others, ok=(0, 128))
        except UnicodeDecodeError as exc:
            return exc.object.decode(errors="replace")

    def _ci_files(self, base: str) -> tuple[set[str], set[str]]:
        """The base's CI and deploy files with the scripts they start, and what else is named along the way.

        A name in a workflow or a shell script is mostly a command. Elsewhere it is mostly an import or
        a comment, so what follows from it isn't held, only shown to whoever reviews the change.
        """
        files = set(self._run("ls-tree", "-r", "--name-only", "-z", base).split("\0")) - {""}
        held = {f for f in files if watched_files.is_held(f)}
        started = held | self._named(base, files, SHELL)
        return started, self._named(base, files, ("",)) - started

    def _named(self, base: str, files: set[str], follow: tuple[str, ...]) -> set[str]:
        """What the workflows name, on through the named files whose ending is in `follow`."""
        found: set[str] = set()
        queue = [f for f in files if f.startswith(".github/")]
        while queue:
            text = self._run("show", f"{base}:{queue.pop()}")
            named = {n[0].removeprefix("./") for word in WORD.findall(text) if (n := SCRIPT.match(word))}
            new = {f for f in files if f in named or any(f.endswith("/" + n) for n in named if "/" in n)} - found
            found |= new
            queue.extend(f for f in new if f.endswith(follow))
        return found

    def pushed(self) -> Outgoing:
        """What the branch on GitHub changes, whatever was committed here since."""
        (url, _), known = self._origin(), self._run("rev-parse", "HEAD").strip()
        fetch = ("fetch", "-q", "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head", url)
        return self.outgoing(self._online(known, *fetch, f"+refs/heads/{self.branch()}:refs/got"))

    def _texts(self, base: str, sha: str, name: str) -> tuple[str, str]:
        """A changed file before and after; empty where it isn't there, a zero byte where it isn't text."""

        def text(at: str) -> str:
            try:
                return self._run("show", f"{at}:{name}", ok=(0, 128))
            except UnicodeDecodeError:
                return "\0"

        return text(base), text(sha)

    def _is_infra(self, base: str, sha: str, name: str) -> bool:
        return watched_files.may_be_infra(name) and any(map(watched_files.is_infra, self._texts(base, sha, name)))

    def _is_shown(self, base: str, sha: str, name: str) -> bool:
        return watched_files.is_shown(name) and not watched_files.only_dependencies(name, *self._texts(base, sha, name))

    def outgoing(self, sha: str = "") -> Outgoing:
        """Read what a push of `sha`, or of what is committed, sends, against the base on GitHub now."""
        if (self.common / "info/grafts").exists() or (self.common / "shallow").exists():
            raise NotAllowedError("this checkout hides part of its history (grafts, or a shallow clone)")
        branch, (url, repo) = self.branch(), self._origin()
        if not repo.base:
            raise NotAllowedError(f"no base branch is set for {repo.name} in bin/projects.toml")
        tracked = f"refs/remotes/origin/{repo.base}"
        known = self._run("rev-parse", "-q", "--verify", f"{tracked}^{{commit}}", ok=(0, 1)).strip()
        fetch = ("fetch", "-q", "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head", url)
        base = self._online(known, *fetch, f"+refs/heads/{repo.base}:refs/got")
        self._run("update-ref", tracked, base)
        sha = sha or self._run("rev-parse", "HEAD").strip()
        diff = ("diff", "--name-only", "--no-renames", "--no-ext-diff", "-z")
        changed = set(self._run(*diff, f"{base}...{sha}").split("\0")) - {""}
        # Every commit, not only what they come to: one that is undone later is pushed all the same.
        log = ("log", "--format=", "--name-only", "-c", "--no-renames", "--no-ext-diff", "-z", f"{base}..{sha}")
        touched = changed | set(self._run(*log).split("\0")) - {""}
        if shut := sorted(f for f in touched if f"{f}/".casefold().startswith(self.closed)):
            raise NotAllowedError(
                "Codex workers may not change these files here, and nobody can approve it: "
                f"{watched_files.listed(shut)}"
            )
        started, named = self._ci_files(base)
        fork = self._run("merge-base", base, sha).strip()
        held = {f for f in changed if f in started or watched_files.is_held(f) or self._is_infra(fork, sha, f)}
        shown = sorted(f for f in changed - held if f in named or self._is_shown(fork, sha, f))
        always = [f for f in shown if f in named or watched_files.steers(f)]
        if watched_files.too_many(shown, always):
            held, shown, always = held.union(shown), [], []
        return Outgoing(branch, repo, base, sha, sorted(held), shown, always)

    def push(self, approved: str = "") -> tuple[str, own_repos.Repo, str]:
        """Push the branch as it is committed: never forced, no tags.

        A change to CI or deploy files goes only as the commit its initiative manager `approved`.
        """
        branch, repo, _, sha, held, *_ = self.outgoing()
        if held and approved != sha:
            raise NotAllowedError(
                "these files run in CI or deploy, so your initiative manager pushes them (push_worker): "
                f"{watched_files.listed(held)}"
            )
        url = self._origin()[0]
        self._online("", "push", "-q", "--no-verify", "--no-recurse-submodules", url, f"{sha}:refs/heads/{branch}")
        return branch, repo, sha

    def held(self) -> tuple[str, str]:
        """The commit a push would send, and its changes to CI and deploy files."""
        _, _, base, sha, held, *_ = self.outgoing()
        diff = (
            "diff",
            "--text",
            "--no-color",
            "--no-ext-diff",
            "--no-textconv",
            "--no-renames",
            f"{base}...{sha}",
            "--",
        )
        try:
            return sha, self._run(*diff, *(f":(literal,top){name}" for name in held)) if held else ""
        except UnicodeDecodeError:
            raise NotAllowedError(f"a change to CI or deploy files is not text: {watched_files.listed(held)}") from None
