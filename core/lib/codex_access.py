"""What a Codex worker may do. It runs unattended: nothing asks, and what is closed fails.

A refused command is an error the worker reads, never a prompt that stops it. So the limits are in
what it can reach, not in anyone's judgment: it writes its own folder, its reports and a cache of its
own, and reaches package sites only. Commits, pushes and pull requests go through hub tools
(core/lib/hubtools/worker_git.py).

Git data is closed, a linked worktree's own too: git run there later, outside the sandbox, trusts it.
A worker that can write it can choose that git's settings (`commondir`), which name programs to run,
or have it write through a link into any file (the reflog, the commit message).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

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
# Sign-ins a commit or pull request could carry out, below the user's home.
SECRETS = (
    ".ssh",
    ".aws",
    ".azure",
    ".gnupg",
    ".kube",
    ".docker",
    ".netrc",
    ".npmrc",
    ".pypirc",
    ".git-credentials",
    ".claude/.credentials.json",
    ".claude.json",
    ".codex/auth.json",
    ".config/gh",
    ".config/gcloud",
    ".config/op",
    ".local/share/keyrings",
)
# `answer` is left out: it records a decision as the owner's.
HUB_TOOLS = (
    "send",
    "list_agents",
    "read_messages",
    "raise",
    "attention",
    "progress",
    "feedback_guide",
    "feedback",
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
}

BRIEF = (
    "You run unattended: nothing you do can ask for approval, and what you may not do fails. Git writes and "
    "GitHub are closed in your shell: use the cos tools commit, push, open_pr and github. Only package sites "
    "are reachable. For tests that need Postgres, install the npm package @embedded-postgres/linux-x64 and run "
    "it on 127.0.0.1 in the same command as the tests. When something you need is refused, don't look for a way "
    "round: finish what you can, then send your initiative manager what is missing and the exact error."
)


def hub_tools() -> str:
    """The MCP server settings that let these hub tools run without a prompt, as TOML."""
    return "{" + ",".join(f'{json.dumps(name)}={{approval_mode="approve"}}' for name in HUB_TOOLS) + "}"


def _table(values: dict[str, str]) -> str:
    return (
        "{"
        + ",".join(
            f"{json.dumps(k, ensure_ascii=False)}={json.dumps(v, ensure_ascii=False)}" for k, v in values.items()
        )
        + "}"
    )


def settings(notes: Path, folder: Path, user_home: Path, env: Mapping[str, str], *, proxy: bool) -> list[str]:
    """The Codex arguments for a worker in `folder`. Without the proxy feature it has no network."""
    reports = notes.resolve() / "reports"
    reports.mkdir(exist_ok=True)
    cache = user_home / ".cache/cos/codex-worker" / notes.name / folder.name
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    rules = {str(reports.resolve()): "write", str(cache.resolve()): "write"}
    rules |= {str(user_home / name): "deny" for name in SECRETS if (user_home / name).exists()}
    caches = {name: str(cache / sub) for name, sub in CACHES.items()}
    sites = _table(dict.fromkeys(SITES, "allow"))
    network = f"{{enabled=true,domains={sites}}}" if proxy else "{enabled=false}"
    lines = [
        'approval_policy="never"',
        "check_for_update_on_startup=false",
        'mcp_servers.codex_tui={command="false",enabled=false}',  # starts and writes to other conversations
        'web_search="cached"',  # answers from an index; a live fetch could carry text out
        f'permissions.{PROFILE}={{extends=":workspace",filesystem={_table(rules)},network={network}}}',
        f"default_permissions={json.dumps(PROFILE)}",
        f'projects={{{json.dumps(str(folder.resolve()), ensure_ascii=False)}={{trust_level="untrusted"}}}}',
        f'shell_environment_policy={{inherit="core",set={_table({**env, **caches})}}}',
    ]
    features = ["--enable", PROXY] if proxy else []
    features.extend(arg for name in OFF for arg in ("--disable", name))
    return [*features, *(arg for line in lines for arg in ("-c", line))]
