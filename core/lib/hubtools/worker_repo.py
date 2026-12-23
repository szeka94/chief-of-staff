"""Register what an unattended worker may do with its repo, and `push_worker` for its manager.

The worker's sandbox has no git data and no GitHub. These do the narrow things a ticket needs,
outside it. There is no merge, comment, tag or force here, so a worker has no way to do them.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
import subprocess
import unicodedata
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import hub
import initiative as ini_lib
import own_repos
import paths
import quiet_text
import watched_files
import worker_git
from herdr import HerdrError
from worker_git import NotAllowedError, Tree

from .base import HubBase, Refused, _schema, _specs
from .catalog import ToolSpec

if TYPE_CHECKING:
    from .messages import Messages

FOLDER = "COS_WORKER_FOLDER"  # set by codex_worker.py for the worker's own hub
LOG = ".signals/worker-refused.jsonl"  # in the initiative's notes
PRS = ".signals/worker-prs.jsonl"  # beside it: each pull request opened here, and the text it was given last
MARK = "*Written by a Codex worker (automatic).*\n\n"  # first: nothing in the text can hide it there
TITLE, BODY = 256, 65_536  # characters GitHub takes
UNSENT = "review"  # its `tool` for a manager that was not told what to look at (core/sources/codex_unsent.py)
OPEN_SAYS = (
    "Open your pushed branch's pull request into the project's usual base branch. When it is open already, this "
    "replaces its title and text: call it again after a change that makes them wrong."
)
GITHUB_SAYS = (
    "Read pull requests, issues and CI runs of this initiative's repos. Lists take search; the rest take the "
    "number (a run's id for run and run_log). repo is owner/name when it isn't your folder's."
)
BY_MANAGER = "Read it with github, and send your initiative manager what should change"
LIMIT = 60_000  # characters of GitHub output a worker gets
READS: dict[str, tuple[str, ...]] = {
    "pr": ("pr", "view", "--json", "number,title,state,isDraft,headRefName,baseRefName,body,url,comments,reviews"),
    "pr_diff": ("pr", "diff"),
    "pr_checks": ("pr", "checks"),
    "issue": ("issue", "view", "--json", "number,title,state,body,url,comments"),
    "run": ("run", "view", "--json", "name,status,conclusion,headBranch,url,jobs"),
    "run_log": ("run", "view", "--log-failed"),
}
# What makes a search leave the repo it was asked for.
ELSEWHERE = re.compile(r"\b(?:repo|org|user|owner|enterprise)\s*:|\b(?:OR|AND|NOT)\b|[()]", re.IGNORECASE)
LISTS: dict[str, tuple[str, ...]] = {
    "prs": ("pr", "list", "--limit", "30", "--state", "all", "--json", "number,title,state,headRefName,url"),
    "issues": ("issue", "list", "--limit", "30", "--state", "all", "--json", "number,title,state,url"),
}


def _gh(args: list[str], *, text: str | None = None, ok: tuple[int, ...] = (0,)) -> str:
    env = worker_git.clean_env(paths.machine()[0])
    try:
        done = subprocess.run(
            ["gh", *args], env=env, cwd="/", input=text, capture_output=True, text=True, timeout=60, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise NotAllowedError(f"gh: {exc}") from None
    if done.returncode not in ok:
        raise NotAllowedError(f"gh failed: {done.stderr.strip()[-800:]}")
    return done.stdout


def _initiative(h: HubBase) -> str:
    """Whose repos these are: a manager's initiative is its home's, an agent's is given at its start."""
    return h.inst.initiative if h.role == hub.INITIATIVE_MANAGER else h.initiative


def _repos(h: HubBase) -> list[own_repos.Repo]:
    return own_repos.load(h.manager_home, _initiative(h)) if h.manager_home else []


def _tree(h: HubBase, folder: Path | None = None) -> Tree:
    env, repos = paths.machine()[0], _repos(h)
    folder = folder or Path(env[FOLDER])
    name = worker_git.repo_name(folder, env, repos)
    closed = own_repos.closed_to_codex(h.manager_home, _initiative(h), name) if h.manager_home else []
    return Tree(folder, env, repos, closed)


def changes(h: HubBase) -> str:
    """What a commit would take: the worker's own `git status` can stop at a large file."""
    said = _tree(h).changes()
    return said if len(said) <= LIMIT else said[:LIMIT] + "\n[cut: the rest is longer than this tool returns]"


def commit(h: HubBase, message: str) -> str:
    """Commit the worker's folder."""
    tree = _tree(h)
    if name := worker_git.repo_name(tree.folder, tree.env, tree.repos):  # a commit needs no origin
        _closes_only_here(message, name)
    return "committed " + tree.commit(message)


def _closes_only_here(text: str, repo: str) -> None:
    if words := quiet_text.closes_elsewhere(text, repo):
        raise NotAllowedError(
            f"{words!r} would close something in another repository when this is merged. Name it without the closing "
            "word, like: see owner/name#5"
        )


def _open_url(repo: str, branch: str) -> str:
    """The branch's open pull request, or empty."""
    rows = json.loads(_gh(["pr", "list", "--repo", repo, "--head", branch, "--state", "open", "--json", "url"]))
    return str(rows[0]["url"]) if rows else ""


def _look(out: worker_git.Outgoing) -> str:
    return (
        "changes files that run, build or configure something, that CI scripts mention, or that steer agents: "
        f"{watched_files.listed(out.shown, out.named)}. They were not held, so look there before you merge."
    )


def _show(h: HubBase, tree: Tree, url: str) -> str:
    """Tell the initiative manager which files of this pull request to look at: they were not held.

    What was opened or pushed stays so whatever fails here. Then it is written down with the refusals,
    and the worker is asked to pass it on.
    """
    try:
        out = tree.pushed()
        if out.shown:
            cast("Messages", h).send(_initiative(h), f"{url} {_look(out)}", "review", "look at these files first")
    except (NotAllowedError, OSError, ValueError, Refused, HerdrError) as exc:
        with contextlib.suppress(OSError):
            log(h, UNSENT, f"{url}: its manager was not told what to look at: {exc}")
        return (
            f". Your initiative manager could not be told which of its files to look at ({exc}): send it the pull "
            "request and say so"
        )
    return ""


def push(h: HubBase) -> str:
    """Push the worker's own branch."""
    tree = _tree(h)
    branch, repo, sha = tree.push()
    try:
        url = _open_url(repo.name, branch)
    except (NotAllowedError, ValueError):
        url = f"{repo.name}, {branch}"  # not known to be without one: say it once too often
    if url:
        return f"pushed {sha[:9]} to {branch} in {repo.name}{_show(h, tree, url)}"
    return f"pushed {sha[:9]} to {branch} in {repo.name}. Open its pull request with open_pr"


def _texts(title: str, body: str) -> dict[str, str]:
    """A pull request's title and body as they are sent: as data, so no text in it is a flag."""
    # A text read back from GitHub has the breaks and the mark it was given here.
    title, body = (quiet_text.unbroken(text) for text in (title.strip(), body.replace("\r\n", "\n")))
    body = body.removeprefix(MARK)
    if not title or "\n" in title or len(title) > TITLE:
        raise NotAllowedError(f"give a one-line title of up to {TITLE} characters")
    if why := _hidden(title + body):
        raise NotAllowedError(f"this text can't go on a pull request: {why}")
    texts = {"title": quiet_text.quiet(title), "body": MARK + quiet_text.quiet(body)}
    if len(texts["title"]) > TITLE or len(texts["body"]) > BODY:
        raise NotAllowedError(
            f"this text is too long for GitHub ({TITLE} characters for a title, {BODY} for a body) once every @ in it "
            "has a break, so that it names nobody: make it shorter, or use fewer @"
        )
    return texts


def _print(row: Mapping[str, str | None]) -> str:
    """Tells one pull request text from another, whichever line ends GitHub gives back."""
    text = "\n".join((row["title"] or "", row["body"] or "")).replace("\r\n", "\n").strip()
    return hashlib.sha256(text.encode()).hexdigest()


def _prs(h: HubBase) -> Path | None:
    return ini_lib.load(h.manager_home, _initiative(h)).notes / PRS if h.manager_home else None


def _wrote(h: HubBase, url: str, row: Mapping[str, str | None]) -> str:
    """Keep what the pull request says now, so an edit by somebody else is seen. It is out, whatever fails here."""
    try:
        if path := _prs(h):
            path.parent.mkdir(exist_ok=True)
            with path.open("a", encoding="utf-8") as out:  # a line of its own, also after a torn one
                out.write("\n" + json.dumps({"url": url, "text": _print(row)}) + "\n")
    except (OSError, KeyError) as exc:
        return f" (open_pr can't change its text later: {type(exc).__name__})"
    return ""


def _written(path: Path | None) -> tuple[dict[str, str], int]:
    """The last text given to each pull request opened here, and how many lines of the record can't be read."""
    lines = path.read_text(encoding="utf-8", errors="replace").split("\n") if path and path.is_file() else []
    rows = [_row(line) for line in lines if line.strip()]
    return {url: text for url, text in rows if url}, sum(not url for url, _ in rows)


def _row(line: str) -> tuple[str, str]:
    try:
        row = json.loads(line)
        return str(row["url"]), str(row["text"])
    except (ValueError, KeyError, TypeError):  # torn, as when the disk was full
        return "", ""


def _rewrite(h: HubBase, repo: str, found: list[dict[str, Any]], texts: dict[str, str]) -> str:
    """Give the open pull request this title and body; never one opened elsewhere, or edited by somebody since."""
    last, torn = _written(_prs(h))
    also = f" ({torn} line(s) of the hub's record {PRS} can't be read, and one may be about this)" if torn else ""
    ours = next((row for row in found if row["url"] in last), None)
    if ours is None:
        return f"already open: {found[0]['url']}. Its text stays: it wasn't opened with this tool{also}. {BY_MANAGER}"
    url, where = ours["url"], f"repos/{repo}/pulls/{ours['number']}"
    # Read right before it is written. GitHub takes no condition, so an edit in between is still lost.
    if _print(json.loads(_gh(["api", where]))) != last[url]:
        return f"already open: {url}. Its text stays: somebody changed it since you wrote it{also}. {BY_MANAGER}"
    # Only these two fields: base, draft state, labels and reviewers can't change here.
    made = _gh(["api", where, "--method", "PATCH", "--input", "-"], text=json.dumps(texts))
    return f"already open: {url}. It has your new title and text{_wrote(h, url, json.loads(made))}"


def open_pr(h: HubBase, title: str, body: str) -> str:
    """Open the branch's pull request into the repo's usual base, or give the open one this text."""
    texts = _texts(title, body)
    tree = _tree(h)
    branch, repo = tree.branch(), tree.repo()
    if not repo.base:
        raise NotAllowedError(f"no base branch is set for {repo.name} in bin/projects.toml")
    _closes_only_here("\n".join(texts.values()), repo.name)
    if words := quiet_text.closes_elsewhere(tree.messages(repo.base), repo.name):
        raise NotAllowedError(
            f"a commit message on this branch says {words!r}, which closes something in another repository when "
            "this is merged. You can't change it: tell your initiative manager"
        )
    fields = "url,number,isCrossRepository"
    listed = _gh(["pr", "list", "--repo", repo.name, "--head", branch, "--state", "open", "--json", fields])
    if found := [row for row in json.loads(listed) if not row["isCrossRepository"]]:  # a fork may use the name too
        return _rewrite(h, repo.name, found, texts)
    request = texts | {"head": branch, "base": repo.base}
    made = _gh(["api", f"repos/{repo.name}/pulls", "--method", "POST", "--input", "-"], text=json.dumps(request))
    url = json.loads(made)["html_url"]
    return f"opened {url} into {repo.base}{_wrote(h, url, json.loads(made))}{_show(h, tree, url)}"


def github(h: HubBase, what: str, number: int = 0, search: str = "", repo: str = "") -> str:
    """Read one thing from the initiative's own repos."""
    repos = _repos(h)
    names = {r.name.lower(): r.name for r in repos}
    name = names.get(repo.lower()) if repo else _tree(h).repo().name
    if name is None:
        raise NotAllowedError(f"{repo} is not one of this initiative's repos: {', '.join(names.values()) or 'none'}")
    if what in LISTS:
        if ELSEWHERE.search(search):
            raise NotAllowedError(
                "a search covers one repo of this initiative: no repo:, org:, user:, OR, AND, NOT or ()"
            )
        args = [*LISTS[what], f"--search={search}"] if search else [*LISTS[what]]
    elif what in READS and isinstance(number, int) and number > 0:
        head, verb, *rest = READS[what]
        args = [head, verb, str(number), *rest]
    else:
        raise NotAllowedError(f"{what} needs a number" if what in READS else f"unknown read {what!r}")
    said = _gh([*args, f"--repo=github.com/{name}"], ok=(0, 1, 8) if what == "pr_checks" else (0,))
    if what in LISTS:
        own = f"https://github.com/{name}/".lower()
        said = json.dumps([row for row in json.loads(said) if row["url"].lower().startswith(own)], ensure_ascii=False)
    return said if len(said) <= LIMIT else said[:LIMIT] + "\n[cut: the rest is longer than this tool returns]"


def log(h: HubBase, tool: str, why: str) -> None:
    """Write down for the initiative manager what a worker's tool refused or could not do."""
    if h.manager_home is None:
        return
    row = {"at": datetime.fromtimestamp(h.now(), timezone.utc).isoformat(timespec="seconds"), "agent": h.me}
    row["folder"] = paths.machine()[0].get(FOLDER, "")  # what push_worker goes by
    path = ini_lib.load(h.manager_home, _initiative(h)).notes / LOG
    path.parent.mkdir(exist_ok=True)
    path.touch(mode=0o600)
    path.chmod(0o600)  # what a board or git said may hold a key
    with path.open("a", encoding="utf-8") as out:
        out.write(json.dumps(row | {"tool": tool, "why": why}) + "\n")


def _refused(h: HubBase, tool: str, why: str) -> None:
    """Write the refusal down and tell the initiative manager; the worker gets it either way."""
    if h.manager_home is None:
        return
    log(h, tool, why)
    folder = paths.machine()[0].get(FOLDER, "no checkout")
    text = (
        f"The hub refused {h.me}'s `{tool}`: {why}\nIts folder: {folder}\nIt was told why. {worker_git.BY_HAND}. "
        f"To push CI or deploy files for it, use push_worker with worker = {h.me}."
    )
    # Not h.call: this runs inside a tool call, which holds the hub's lock.
    cast("Messages", h).send(_initiative(h), text, "refused", f"{tool} refused")


def guard(h: HubBase, tool: str, run: Callable[..., str], **args: object) -> str:
    """Run a worker's tool; what it refuses is written down and its initiative manager told."""
    try:
        return run(h, **args)
    except (NotAllowedError, OSError, ValueError, KeyError) as exc:
        why = str(exc)
    try:
        _refused(h, tool, why)
        told = "Your initiative manager has been told."
    except (OSError, ValueError, Refused, HerdrError) as exc:
        told = f"Your initiative manager could not be told ({exc}): use send."
    raise Refused(f"{why}. {told} Go on with what doesn't need it")


def _held_folder(h: HubBase, worker: str) -> Path:
    """The folder the hub started this worker in, as its own hub wrote it down when it refused the push.

    Never a path from the caller: a worker can plant a repository and name it in a message.
    """
    path = ini_lib.load(h.manager_home, _initiative(h)).notes / LOG if h.manager_home else None
    lines = path.read_text(encoding="utf-8").split("\n") if path and path.is_file() else []
    for row in map(json.loads, filter(None, reversed(lines))):
        if row["agent"] == worker and row["tool"] == "push" and "folder" in row:
            return Path(row["folder"])
    raise NotAllowedError(f"no push of a worker {worker!r} was refused here: give the id from the hub's message")


def _hidden(changes: str) -> str:
    """Why this diff can't be judged by reading it; empty when it can."""
    if len(changes) > LIMIT:
        return f"it is longer than {LIMIT} characters"
    found = {c for c in changes if unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") and c not in "\n\t"}
    return f"it holds characters that don't show ({', '.join(sorted(map(ascii, found))[:5])})" if found else ""


def push_worker(h: HubBase, worker: str, approve: str = "") -> str:
    """Show an initiative manager what a worker's push was held for, then push the commit it approves."""
    tree = _tree(h, _held_folder(h, worker))
    sha, changes = tree.held()
    if why := _hidden(changes):
        raise NotAllowedError(
            f"this change to CI or deploy files can't be approved here: {why}. It stays unpushed. Have the worker "
            "take it out or make it smaller, or raise it to the owner"
        )
    if not approve:
        if not changes:
            return f"{sha}: no CI or deploy files changed, so the worker's own push works"
        return f"{changes}\n\nThis runs in CI or deploys. To push it: approve = {sha}"
    if approve != sha:
        raise NotAllowedError(f"the worker's commit is now {sha}, not the one approved: look again")
    out = tree.outgoing()
    branch, repo, sha = tree.push(approved=approve)
    also = f". It also {_look(out)}" if out.shown else ""
    return f"pushed {sha[:9]} to {branch} in {repo.name}{also}"


def _manager_specs(session: HubBase) -> dict[str, ToolSpec]:
    def run(worker: str, approve: str = "") -> str:
        try:
            return push_worker(session, worker, approve)
        except (NotAllowedError, OSError, ValueError, KeyError) as exc:
            raise Refused(str(exc)) from None

    says = (
        "Push a Codex worker's branch when its own push was refused for CI or deploy files. worker is its id, from "
        "the hub's message. Without approve it shows those changes and the commit; with approve set to that commit "
        "it pushes exactly it. A change that can't be shown whole can't be approved. Never run git by hand in a "
        "worker's folder."
    )
    fields: dict[str, dict[str, object]] = {"worker": {"type": "string"}, "approve": {"type": "string"}}
    return _specs([("push_worker", says, _schema(dict(fields), ["worker"]), run)])


def specs(session: HubBase) -> dict[str, ToolSpec]:
    """Offer them to a worker the hub started in a checkout, and `push_worker` to an initiative manager."""
    if session.role == hub.INITIATIVE_MANAGER and _initiative(session):
        return _manager_specs(session)
    if session.role != hub.AGENT or not _initiative(session) or not paths.machine()[0].get(FOLDER):
        return {}
    text: dict[str, object] = {"type": "string"}
    number: dict[str, object] = {"type": "integer", "minimum": 1}
    entries: tuple[tuple[str, Callable[..., str], dict[str, dict[str, object]], list[str], str], ...] = (
        (
            "changes",
            changes,
            {},
            [],
            "Every changed and new file in your folder, as git status shows it: what commit would take.",
        ),
        (
            "commit",
            commit,
            {"message": text},
            ["message"],
            "Commit everything changed in your folder to its feat/ or fix/ branch. Git hooks don't run: run the "
            "project's checks yourself first.",
        ),
        (
            "push",
            push,
            {},
            [],
            "Push your branch as it is committed. Never forced. A change to CI or deploy files is refused and goes "
            "to your initiative manager.",
        ),
        (
            "open_pr",
            open_pr,
            {"title": text, "body": text},
            ["title", "body"],
            OPEN_SAYS,
        ),
        (
            "github",
            github,
            {"what": {**text, "enum": [*LISTS, *READS]}, "number": number, "search": text, "repo": text},
            ["what"],
            GITHUB_SAYS,
        ),
    )
    return _specs(
        (n, says, _schema(dict(p), need), partial(guard, session, n, run)) for n, run, p, need, says in entries
    )
