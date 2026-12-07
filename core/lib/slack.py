"""Which Slack workspaces a session may use, and how: the rules behind core/bin/slack-guard.py.

Each Slack workspace is its own MCP server (the Slack MCP, signed in to that workspace). They are
usually added at user scope, so every Claude session on the machine sees all of them. The manager
keeps two lists, in its own private files:

    manager.toml                         initiatives/<i>/initiative.toml
    [slack]                              slack = ["slack-shop"]     # absent: none
    slack-shop = "write"
    slack-acme-client = "read"

**Who.** A session belongs to an initiative by its folder: the folder, resolved through git so a
worktree counts as its repository's, is in the initiative's `folder`, one of its `repos`, or its
notes folder (`initiatives/<i>/`, an initiative manager's home). The deepest folder wins. The
manager's home is the manager's, and the manager gets every listed server. A folder that is no
one's gets every listed server, read only.

**What.** A server not in the session's list is refused. A `read` server allows only the tools in
READ_TOOLS, so a write tool Slack adds later is refused until someone lists it. A Slack server not
in [slack] at all (any server with "slack" in its name) is refused everywhere. A config that can't
be read refuses every Slack call and says why.

**Hiding.** The sessions the framework starts (an initiative's agent parts, open_agent, the
Attention assistant) also get `--disallowedTools` rules (`hide_args`): a server not in the list,
and a read server's known write tools, are removed from the session's tools, so it never sees them.
The hook stays the enforcement: ticket agents a repository's own skills start never pass here.

Python 3.9+, standard library only.
"""

from __future__ import annotations

import json
import os
import re
import shlex
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import flat_toml
import toml_lite

SECTION = "slack"                  # manager.toml [slack]: server = "read" | "write"
KEY = "slack"                      # initiative.toml: slack = ["server", …]
MODES = ("read", "write")
MANAGER = "the manager"            # who: the manager's own sessions
NOBODY = ""                        # who: a folder that is no initiative's
GUARD = "slack-guard.py"

# The Slack MCP's tools that only read. Exact names: a prefix would let in slack_get_file_upload_url,
# a step of posting a file. Taken from the Slack MCP's tool list (docs/design/slack.md).
READ_TOOLS = frozenset({
    "slack_get_reactions",
    "slack_list_channel_members",
    "slack_list_user_channels",
    "slack_read_canvas",
    "slack_read_channel",
    "slack_read_file",
    "slack_read_list",
    "slack_read_list_comments",
    "slack_read_thread",
    "slack_read_user_profile",
    "slack_search_channels",
    "slack_search_emojis",
    "slack_search_public",
    "slack_search_public_and_private",
    "slack_search_users",
})
# Its tools that post or change something, hidden from a read server's sessions. Only for hiding:
# the hook refuses anything not in READ_TOOLS, listed here or not.
WRITE_TOOLS = (
    "slack_add_list_comment",
    "slack_add_list_record",
    "slack_add_reaction",
    "slack_complete_file_upload",
    "slack_create_canvas",
    "slack_create_conversation",
    "slack_create_list",
    "slack_get_file_upload_url",
    "slack_schedule_message",
    "slack_send_message",
    "slack_send_message_draft",
    "slack_update_canvas",
    "slack_update_list",
    "slack_update_list_comment",
    "slack_update_list_record",
)


class ConfigError(Exception):
    """The Slack config can't be read: every Slack call is refused, with this as the reason."""


def _path(value: str, base: Path) -> Path:
    p = Path(os.path.expanduser(value))
    return Path(os.path.realpath(p if p.is_absolute() else base / p))


class Config:
    def __init__(self, home: Path, servers: Dict[str, str], roots: Dict[str, List[Path]],
                 lists: Dict[str, List[str]]) -> None:
        self.home = home
        self.servers = servers          # server → read | write
        self.roots = roots              # who → their folders
        self.lists = lists              # initiative → its servers

    def access(self, who: str) -> Dict[str, str]:
        """server → mode, for every server `who` may use."""
        if who == MANAGER:
            return dict(self.servers)
        if who == NOBODY:
            return {s: "read" for s in self.servers}
        return {s: self.servers[s] for s in self.lists.get(who, []) if s in self.servers}


def servers(home: Path) -> Dict[str, str]:
    """manager.toml [slack]: server → mode. Raises ConfigError."""
    path = home / "manager.toml"
    try:
        section = flat_toml.loads(path.read_text(encoding="utf-8")).get(SECTION)
    except (OSError, ValueError) as exc:
        raise ConfigError(f"{path} can't be read: {exc}") from None
    if not isinstance(section, dict):
        raise ConfigError(f"{path} has no [{SECTION}] section listing the Slack servers")
    for name, mode in section.items():
        if mode not in MODES:
            raise ConfigError(f"{path} [{SECTION}] {name} = {mode!r}: it must be \"read\" or \"write\"")
    return dict(section)


def initiative_slack(raw: dict, where: str) -> List[str]:
    """An initiative.toml's `slack` list; raises ValueError when it isn't a list of names."""
    value = raw.get(KEY, [])
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise ValueError(f"{where}: {KEY} must be a list of server names, like [\"slack-shop\"]")
    return [v.strip() for v in value]


def load(home: Path) -> Config:
    """The whole config: [slack], and each initiative's folders and list. Raises ConfigError."""
    home = Path(os.path.realpath(home))
    found = servers(home)
    roots: Dict[str, List[Path]] = {MANAGER: [home]}
    lists: Dict[str, List[str]] = {}
    for notes in sorted((home / "initiatives").iterdir()) if (home / "initiatives").is_dir() else []:
        if not notes.is_dir():
            continue
        name, toml = notes.name, notes / "initiative.toml"
        roots[name], lists[name] = [notes], []
        if not toml.is_file():
            continue
        try:
            raw = toml_lite.loads(toml.read_text(encoding="utf-8"))
            lists[name] = initiative_slack(raw, str(toml))
            for key in ("folder", "repos"):
                value = raw.get(key, [] if key == "repos" else "")
                for v in ([value] if key == "folder" else value):
                    if not isinstance(v, str):
                        raise ValueError(f"{toml}: {key} must be a path" + ("s" if key == "repos" else ""))
                    if v.strip():
                        roots[name].append(_path(v.strip(), notes))
        except (OSError, ValueError, TypeError) as exc:
            raise ConfigError(f"{toml} can't be read: {exc}") from None
    return Config(home, found, roots, lists)


def place(config: Config, folder: str, git=None) -> str:
    """Whose sessions run in `folder`: an initiative, MANAGER, or NOBODY."""
    import hub                       # its Folders: the same rule as the hub's, worktrees included
    folders = hub.Folders(config.roots, git or hub.git_info)
    return folders.initiative([folder]) or NOBODY


def split(tool: str) -> Optional[Tuple[str, str]]:
    """(server, tool) of an MCP tool name, mcp__<server>__<tool>; None for any other tool."""
    m = re.fullmatch(r"mcp__(.+?)__(.+)", tool)
    return (m.group(1), m.group(2)) if m else None


def is_slack(config: Optional[Config], server: str) -> bool:
    return (config is not None and server in config.servers) or "slack" in server.lower()


def decide(config: Config, who: str, tool: str) -> str:
    """"" when the call may go ahead; otherwise the one-line reason it is refused."""
    parts = split(tool)
    if parts is None or not is_slack(config, parts[0]):
        return ""
    server, name = parts
    whose = "the manager's sessions" if who == MANAGER else (
        f"{who}'s sessions" if who else "a session outside every initiative")
    if server not in config.servers:
        return (f"Slack server {server} is not in the manager's manager.toml [{SECTION}], so no session "
                f"may use it. Ask the owner to list it there, as \"read\" or \"write\".")
    mode = config.access(who).get(server)
    if mode is None:
        return (f"Slack server {server} is not one of {whose}' workspaces (initiative.toml `{KEY}`). "
                f"Don't try it another way; ask the owner if this session needs it.")
    if mode == "read" and name not in READ_TOOLS:
        return (f"Slack server {server} is read only for {whose}: {name} posts or changes something. "
                f"Draft the text for the owner instead.")
    return ""


def guard(home: Path, payload: dict, git=None) -> str:
    """The hook's decision for one PreToolUse payload: "" to let it go ahead, else why not."""
    tool = str(payload.get("tool_name") or "")
    parts = split(tool)
    if parts is None:
        return ""
    try:
        config = load(home)
    except ConfigError as exc:
        if not is_slack(None, parts[0]):
            return ""
        return f"Slack is refused until the config is fixed: {exc}"
    if not is_slack(config, parts[0]):
        return ""
    folder = str(payload.get("cwd") or os.getcwd())
    return decide(config, place(config, folder, git), tool)


def hide_args(home: Path, initiative: str) -> List[str]:
    """The argument that removes from a session of `initiative` the Slack tools it may not use: every
    tool of a server not in its list, a read server's known write tools. [] when there is nothing to
    hide or the config can't be read (the hook refuses then). `=`: Herdr appends the first message."""
    try:
        config = load(home)
    except ConfigError:
        return []
    mine = config.access(initiative)
    rules = []
    for server in config.servers:
        if server not in mine:
            rules.append(f"mcp__{server}__*")
        elif mine[server] == "read":
            rules += [f"mcp__{server}__{t}" for t in WRITE_TOOLS]
    return ["--disallowedTools=" + ",".join(rules)] if rules else []


# --- the hook in the owner's ~/.claude/settings.json ---------------------------------------------

def settings_path() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "settings.json"


def matcher(config: Config) -> str:
    """Every tool of a server with "slack" in its name, and of each listed server without."""
    extra = sorted(s for s in config.servers if "slack" not in s.lower())
    def escape(name: str) -> str:            # for a JavaScript regex: not re.escape, which escapes "-"
        return re.sub(r"([.^$*+?()\[\]{}|\\/])", r"\\\1", name)

    return "|".join(["^mcp__.*[Ss][Ll][Aa][Cc][Kk]"] + [f"^mcp__{escape(s)}__" for s in extra])


def hook_entry(home: Path, config: Config) -> dict:
    home = Path(os.path.realpath(home))
    command = f"python3 {shlex.quote(str(home / 'core' / 'bin' / GUARD))} --home {shlex.quote(str(home))}"
    return {"matcher": matcher(config), "hooks": [{"type": "command", "command": command, "timeout": 10}]}


def _ours(entry) -> bool:
    return isinstance(entry, dict) and any(isinstance(h, dict) and GUARD in str(h.get("command", ""))
                                           for h in entry.get("hooks") or [])


def installed(settings: dict, want: dict) -> str:
    """"" when the settings hold exactly the wanted hook; otherwise what is wrong."""
    entries = (settings.get("hooks") or {}).get("PreToolUse") or []
    ours = [e for e in entries if _ours(e)]
    if not ours:
        return "the Slack guard hook is not installed"
    if len(ours) > 1:
        return f"the Slack guard hook is installed {len(ours)} times"
    if ours[0] != want:
        return "the Slack guard hook is installed, but not as it should be now (another home, or [slack] changed)"
    return ""


def with_hook(settings: dict, want: dict) -> dict:
    """The settings with every earlier copy of the guard replaced by `want`, everything else kept."""
    out = json.loads(json.dumps(settings))
    hooks = out.setdefault("hooks", {})
    entries = [e for e in hooks.get("PreToolUse") or [] if not _ours(e)]
    hooks["PreToolUse"] = entries + [want]
    return out
