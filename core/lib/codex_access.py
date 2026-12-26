"""What a Codex worker may do. It runs unattended: nothing asks, and what is closed fails.

A refused command is an error the worker reads, never a prompt that stops it. So the limits are in
what it can reach, not in anyone's judgment. The profile starts from nothing: a file that isn't listed
in `_files` doesn't exist for the worker, the rest of the home folder and /tmp included. It downloads
from package sites and sends nothing there. Commits, pushes and pull requests go through hub tools
(core/lib/hubtools/worker_repo.py).

Git data is closed, a linked worktree's own too: git run there later, outside the sandbox, trusts it.
A worker that can write it can choose that git's settings (`commondir`), which name programs to run,
or have it write through a link into any file (the reflog, the commit message).
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Mapping
from pathlib import Path
from typing import NamedTuple

import codex_skills
import worker_git
import worker_reports

PROFILE = "cos-worker"
# The owner's account apps, plugins and desktop tools act outside the sandbox.
OFF = (
    "apps",
    "plugins",
    "browser_use",
    "computer_use",
    "in_app_browser",
    "image_generation",
    "memories",
    "hooks",
)
PROXY = "network_proxy"  # the Codex feature that holds the site list; without it any site is open
SITES = ("pypi.org", "files.pythonhosted.org", "registry.npmjs.org")
SYSTEM = ("/usr", "/bin", "/sbin", "/lib", "/lib64", "/opt", "/etc")
# Where language tools keep their programs, below the user's home; none of these holds a sign-in.
TOOLS = (".pyenv/versions", ".pyenv/shims", ".pyenv/bin", ".pyenv/libexec", ".pyenv/version", ".nvm/versions")
PROGRAMS = ("python3", "node", "npm", "uv", "uvx", "pnpm", "bun", "deno", "go", "cargo")
# `answer` is left out: it records a decision as the owner's. So is `show`: the worker's manager decides
# which of its reports the owner sees.
HUB_TOOLS = (
    "send",
    "list_agents",
    "read_messages",
    "raise",
    "attention",
    "progress",
    "feedback_guide",
    "feedback",
    "ticket",
    "app_logs",
    "review_guide",
    "changes",
    "commit",
    "push",
    "open_pr",
    "github",
)
CACHES = {
    "npm_config_cache": "npm",
    "PIP_CACHE_DIR": "pip",
    "UV_CACHE_DIR": "uv",
    "XDG_CACHE_HOME": "other",
    "TMPDIR": "tmp",
    "TMPPREFIX": "tmp/zsh",  # where zsh writes a heredoc: with /tmp closed it empties the file it goes to
}


class Place(NamedTuple):
    """Where a worker is: its initiative's notes, its folder, the user's home, and its Codex home.

    The Codex home is closed to it, but for the skills.
    """

    notes: Path
    folder: Path
    user_home: Path
    home: Path


BRIEF = (
    "You run unattended: nothing you do can ask for approval, and what you may not do fails. Git writes and "
    "GitHub are closed in your shell: use the cos tools changes (what a commit "
    "would take), commit, push, open_pr and github. Before open_pr, load review_guide and do what it says. "
    "Only package sites "
    "are reachable, for downloads. Of the home folder you see your own folder, your initiative's briefs and "
    "reports, and the language tools; /tmp and /dev/shm are closed, so use $TMPDIR. Unix sockets are closed too: run "
    "a TypeScript file with node --import tsx, not with the tsx command. For tests that need Postgres, "
    "install the npm package @embedded-postgres/linux-x64 and run it on 127.0.0.1 in the same command as the tests, "
    "with dynamic_shared_memory_type=mmap and no unix socket. A test that calls its own server on 127.0.0.1 needs "
    "NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost in front of its command. "
    "When a report is done, send your initiative manager its path: it shows the owner what they should see. "
    "When something you need is refused, don't look for a "
    "way round: finish what you can, then send your initiative manager what is missing and the exact error."
)


def hub_tools() -> str:
    """The MCP server settings that show a worker these hub tools only and run them without a prompt, as TOML.

    Any other tool would need an approval nobody gives. A worker that sees one tries it and fails.
    """
    approved = ",".join(f'{json.dumps(name)}={{approval_mode="approve"}}' for name in HUB_TOOLS)
    return f"enabled_tools={json.dumps(HUB_TOOLS)},tools={{{approved}}}"


def _table(values: dict[str, str]) -> str:
    return (
        "{"
        + ",".join(
            f"{json.dumps(k, ensure_ascii=False)}={json.dumps(v, ensure_ascii=False)}" for k, v in values.items()
        )
        + "}"
    )


def _programs(user_home: Path, path: str | None) -> set[Path]:
    """The folders of the language tools found on PATH that are below the home folder."""
    found = (shutil.which(name, path=path) for name in PROGRAMS)
    folders = {Path(name).resolve().parent for name in found if name}
    return {f for f in folders if f.is_relative_to(user_home) and len(f.relative_to(user_home).parts) > 1}


def own_reports(at: Place) -> Path:
    """The one folder in the initiative's reports a worker writes to.

    While its command runs, the sandbox keeps an empty `.git` in each folder it may write to. In `reports/`
    itself that would stop the managers' commits.
    """
    return worker_reports.folder(at.notes, at.folder)


def _make(reports: Path) -> None:
    reports.mkdir(parents=True, exist_ok=True)
    if reports.resolve() != reports:  # a link would open the folder it leads to
        raise ValueError(f"{reports} is a link, and a worker would write where it leads: have its owner look at it")


def _files(at: Place, folder: Path, cache: Path, env: Mapping[str, str]) -> dict[str, str]:
    """All a worker can reach. Its folder's git data is read-only, wherever it is."""
    read = {Path(name) for name in SYSTEM} | {at.user_home / name for name in TOOLS}
    read |= _programs(at.user_home, env.get("PATH")) | {at.notes.resolve() / "briefs", at.home / "skills"}
    skills = codex_skills.readable(at.user_home)
    read |= skills
    # Here Codex reads a pattern, so a name that looks like one is written out.
    closed = {codex_skills.GLOB.sub(r"[\g<0>]", str(path)) for skill in skills for path in codex_skills.secrets(skill)}
    read |= {folder / ".git", *(worker_git.git_dirs(folder, env) or ())}
    read |= {own_reports(at).parent}
    write = (folder, own_reports(at), cache)
    rules = {str(path): "write" for path in write}
    rules |= {str(path): "read" for path in sorted(read) if path.exists()}
    return {":minimal": "read"} | rules | dict.fromkeys(sorted(closed), "deny")


def settings(at: Place, env: Mapping[str, str], *, machine: Mapping[str, str], proxy: bool) -> list[str]:
    """The Codex arguments for a worker; `env` is what its shell gets, `machine` finds the tools.

    Without the proxy feature it has no network.
    """
    folder = at.folder.resolve()
    _make(own_reports(at))
    cache = at.user_home / ".cache/cos/codex-worker" / at.notes.name / at.folder.name
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    (cache / CACHES["TMPDIR"]).mkdir(exist_ok=True)
    rules = _files(at, folder, cache.resolve(), machine)
    caches = {name: str(cache / sub) for name, sub in CACHES.items()}
    sites = _table(dict.fromkeys(SITES, "allow"))
    network = f'{{enabled=true,mode="limited",domains={sites}}}' if proxy else "{enabled=false}"
    lines = [
        'approval_policy="never"',
        "check_for_update_on_startup=false",
        'mcp_servers.codex_tui={command="false",enabled=false}',  # starts and writes to other conversations
        'web_search="cached"',  # answers from an index; a live fetch could carry text out
        f"permissions.{PROFILE}={{filesystem={_table(rules)},network={network}}}",
        f"default_permissions={json.dumps(PROFILE)}",
        f'projects={{{json.dumps(str(folder), ensure_ascii=False)}={{trust_level="untrusted"}}}}',
        f'shell_environment_policy={{inherit="core",set={_table({**env, **caches})}}}',
    ]
    features = ["--enable", PROXY] if proxy else []
    features.extend(arg for name in OFF for arg in ("--disable", name))
    features.extend(codex_skills.settings(at.home, folder, at.user_home))
    return [*features, *(arg for line in lines for arg in ("-c", line))]
