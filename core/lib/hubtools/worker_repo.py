"""Register `commit`, `push`, `open_pr` and `github`: what an unattended worker may do with its repo.

The worker's sandbox has no git data and no GitHub. These four do the narrow things a ticket needs,
outside it. There is no merge, comment, tag or force here, so a worker has no way to do them.
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Callable
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, cast

import hub
import initiative as ini_lib
import own_repos
import paths
import worker_git
from herdr import HerdrError
from worker_git import NotAllowedError, Tree

from .base import HubBase, Refused, _schema, _specs
from .catalog import ToolSpec

if TYPE_CHECKING:
    from .messages import Messages

FOLDER = "COS_WORKER_FOLDER"  # set by codex_worker.py for the worker's own hub
LOG = ".signals/worker-refused.jsonl"  # in the initiative's notes
LIMIT = 60_000  # characters of GitHub output a worker gets
# Code is matched first and kept as it is: GitHub notifies nobody named in it.
MENTION = re.compile(r"(```.*?```|`[^`\n]*`)|(?<![\w/.])@(?=[A-Za-z0-9])", re.DOTALL)
READS: dict[str, tuple[str, ...]] = {
    "pr": ("pr", "view", "--json", "number,title,state,isDraft,headRefName,baseRefName,body,url,comments,reviews"),
    "pr_diff": ("pr", "diff"),
    "pr_checks": ("pr", "checks"),
    "issue": ("issue", "view", "--json", "number,title,state,body,url,comments"),
    "run": ("run", "view", "--json", "name,status,conclusion,headBranch,url,jobs"),
    "run_log": ("run", "view", "--log-failed"),
}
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


def _repos(h: HubBase) -> list[own_repos.Repo]:
    return own_repos.load(h.manager_home, h.initiative) if h.manager_home else []


def _tree(h: HubBase) -> Tree:
    env = paths.machine()[0]
    return Tree(Path(env[FOLDER]), env, _repos(h))


def commit(h: HubBase, message: str) -> str:
    """Commit the worker's folder."""
    return "committed " + _tree(h).commit(message)


def push(h: HubBase) -> str:
    """Push the worker's own branch."""
    branch, repo, sha = _tree(h).push()
    return f"pushed {sha[:9]} to {branch} in {repo.name}. Open its pull request with open_pr"


def open_pr(h: HubBase, title: str, body: str) -> str:
    """Open the branch's pull request into the repo's usual base, or name the open one."""
    if not title.strip() or "\n" in title:
        raise NotAllowedError("give a one-line title")
    tree = _tree(h)
    branch, repo = tree.branch(), tree.repo()
    if not repo.base:
        raise NotAllowedError(f"no base branch is set for {repo.name}: ask your initiative manager to open it")
    rows = _gh(["pr", "list", "--repo", repo.name, "--head", branch, "--state", "open", "--json", "url"])
    if found := json.loads(rows):
        return f"already open: {found[0]['url']}"
    # Sent as data, so no text in it is a flag; a name after @ would notify that person.
    texts = {"title": title.strip(), "body": body}
    request = {k: MENTION.sub(lambda m: m.group(1) or "@\u200b", v) for k, v in texts.items()} | {
        "head": branch,
        "base": repo.base,
    }
    made = _gh(["api", f"repos/{repo.name}/pulls", "--method", "POST", "--input", "-"], text=json.dumps(request))
    return f"opened {json.loads(made)['html_url']} into {repo.base}"


def github(h: HubBase, what: str, number: int = 0, search: str = "", repo: str = "") -> str:
    """Read one thing from the initiative's own repos."""
    repos = _repos(h)
    names = {r.name.lower(): r.name for r in repos}
    name = names.get(repo.lower()) if repo else _tree(h).repo().name
    if name is None:
        raise NotAllowedError(f"{repo} is not one of this initiative's repos: {', '.join(names.values()) or 'none'}")
    if what in LISTS:
        args = [*LISTS[what], f"--search={search}"] if search else [*LISTS[what]]
    elif what in READS and isinstance(number, int) and number > 0:
        head, verb, *rest = READS[what]
        args = [head, verb, str(number), *rest]
    else:
        raise NotAllowedError(f"{what} needs a number" if what in READS else f"unknown read {what!r}")
    said = _gh([*args, f"--repo=github.com/{name}"], ok=(0, 1, 8) if what == "pr_checks" else (0,))
    return said if len(said) <= LIMIT else said[:LIMIT] + "\n[cut: the rest is longer than this tool returns]"


def _refused(h: HubBase, tool: str, why: str) -> None:
    """Write the refusal down and tell the initiative manager; the worker gets it either way."""
    if h.manager_home is None:
        return
    row = {"at": datetime.fromtimestamp(h.now(), timezone.utc).isoformat(timespec="seconds"), "agent": h.me}
    path = ini_lib.load(h.manager_home, h.initiative).notes / LOG
    path.parent.mkdir(exist_ok=True)
    with path.open("a", encoding="utf-8") as log:
        log.write(json.dumps(row | {"tool": tool, "why": why}, ensure_ascii=False) + "\n")
    text = f"The hub refused {h.me}'s `{tool}`: {why}\nIt was told why. Do this step yourself if it is right."
    # Not h.call: this runs inside a tool call, which holds the hub's lock.
    cast("Messages", h).send(h.initiative, text, "refused", f"{tool} refused")


def _guard(h: HubBase, tool: str, run: Callable[..., str], **args: object) -> str:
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


def specs(session: HubBase) -> dict[str, ToolSpec]:
    """Offer them only to a worker the hub started with a folder of its own."""
    if session.role != hub.AGENT or not session.initiative or not paths.machine()[0].get(FOLDER):
        return {}
    text: dict[str, object] = {"type": "string"}
    number: dict[str, object] = {"type": "integer", "minimum": 1}
    entries: tuple[tuple[str, Callable[..., str], dict[str, dict[str, object]], list[str], str], ...] = (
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
            "Open your pushed branch's pull request into the project's usual base branch.",
        ),
        (
            "github",
            github,
            {"what": {**text, "enum": [*LISTS, *READS]}, "number": number, "search": text, "repo": text},
            ["what"],
            "Read pull requests, issues and CI runs of this initiative's repos. Lists take search; the rest take the "
            "number (a run's id for run and run_log). repo is owner/name when it isn't your folder's.",
        ),
    )
    return _specs(
        (n, says, _schema(dict(p), need), partial(_guard, session, n, run)) for n, run, p, need, says in entries
    )
