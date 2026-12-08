"""Which MCP servers a session may use, and how: the rules behind core/bin/mcp-guard.py.

Strictly opt-in. Some MCP servers are signed in to one account each (a Slack workspace, a client's
CRM), and added at user scope, so every Claude session on the machine sees every account. The
owner can scope any of them, in the manager's private files:

    manager.toml                                initiatives/<i>/initiative.toml
    [scoped_mcp]                                scoped_mcp = ["slack-shop"]    # absent: none
    slack-shop = "all"                          # every tool
    slack-acme = "read:slack"                   # read only: a preset's read tools
    crm-acme   = ["get_contact", "search"]      # read only: exactly these tools

A server's name is the one in its tool names, `mcp__<name>__<tool>`: a claude.ai connector's is
`claude_ai_<Name>` (`claude_ai_Slack`). A server not listed in [scoped_mcp] is not touched: every
session uses it as before. With no [scoped_mcp] at all, nothing changes.

**Who.** A session belongs to an initiative by its folder: the folder, resolved through git so a
worktree counts as its repository's, is in the initiative's `folder`, one of its `repos`, or its
notes folder (`initiatives/<i>/`, an initiative manager's home). The deepest folder wins. The
manager's home is the manager's, and the manager gets every scoped server. A folder that is no
one's gets none of them, like an initiative without a list.

**What.** A scoped server not in the session's list is refused. A read server allows only its
read tools, named exactly (never guessed from a name: `slack_get_file_upload_url` posts a file),
so a tool the server adds later is refused until someone lists it. A server whose line can't be
used (`"read"` with no tools, an unknown preset) is refused everywhere and `cos check` says why.
A config that can't be read refuses every call that reached the hook, and says why.

**Hiding.** The sessions the framework starts (an initiative's agent parts, open_agent, the
Attention assistant) also get `--disallowedTools` rules (`hide_args`): a scoped server not in the
list, and a preset's known write tools on a read server, are removed from the session's tools. The
hook stays the enforcement: ticket agents a repository's own skills start never pass here.

Python 3.9+, standard library only.
"""

from __future__ import annotations

import json
import os
import re
import shlex
from pathlib import Path
from typing import Dict, FrozenSet, List, Optional, Tuple

import flat_toml
import toml_lite

SECTION = "scoped_mcp"             # manager.toml [scoped_mcp]: server = access
KEY = "scoped_mcp"                 # initiative.toml: scoped_mcp = ["server", …]
ALL = "all"
READ = "read:"                     # "read:<preset>"
MANAGER = "the manager"            # who: the manager's own sessions
NOBODY = ""                        # who: a folder that is no initiative's
GUARD = "mcp-guard.py"


class Preset:
    """A server's read tools, by exact name, and its known write tools (only for hiding: the hook
    refuses anything not in `read`, listed in `write` or not)."""

    def __init__(self, read, write) -> None:
        self.read: FrozenSet[str] = frozenset(read)
        self.write: Tuple[str, ...] = tuple(write)


# The Slack MCP (one server per workspace; also the claude.ai Slack connector). Taken from its tool
# list; docs/design/mcp-scoping.md has the table.
PRESETS: Dict[str, Preset] = {
    "slack": Preset(
        read=(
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
        ),
        write=(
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
        ),
    ),
}


class ConfigError(Exception):
    """The config can't be read: the calls that reach the hook are refused, with this as the reason.
    `servers`: the scoped servers, when manager.toml could be read (only theirs are refused then)."""

    def __init__(self, message: str, servers: Optional[List[str]] = None) -> None:
        super().__init__(message)
        self.servers = servers


class Access:
    """How a scoped server may be used: every tool (`read` None), or only the tools in `read`."""

    def __init__(self, read: Optional[FrozenSet[str]] = None, hide: Tuple[str, ...] = (),
                 preset: str = "") -> None:
        self.read, self.hide, self.preset = read, hide, preset

    def describe(self) -> str:
        if self.read is None:
            return "every tool"
        return (f"read only (the {self.preset} preset's {len(self.read)} read tools)" if self.preset else
                f"read only ({', '.join(sorted(self.read))})")


def access(value) -> Access:
    """One [scoped_mcp] value; raises ValueError saying what is wrong with it."""
    if value == ALL:
        return Access()
    if isinstance(value, str) and value.startswith(READ):
        name = value[len(READ):]
        if name not in PRESETS:
            raise ValueError(f"{value!r}: there is no preset {name!r} (presets: {', '.join(sorted(PRESETS))})")
        return Access(PRESETS[name].read, PRESETS[name].write, name)
    if isinstance(value, list):
        if not value or not all(isinstance(v, str) and v.strip() and "__" not in v for v in value):
            raise ValueError("a read-only list names its read tools, bare (\"get_contact\", not "
                             "\"mcp__crm__get_contact\"), at least one")
        return Access(frozenset(v.strip() for v in value))
    if value == "read":
        raise ValueError("\"read\" needs its read tools, by exact name: \"read:<preset>\" (presets: "
                         f"{', '.join(sorted(PRESETS))}) or a list, [\"get_contact\", …]")
    raise ValueError(f"{value!r}: use \"all\", \"read:<preset>\" or a list of read tools")


def servers(home: Path) -> Tuple[Dict[str, Access], Dict[str, str]]:
    """manager.toml [scoped_mcp]: (server → Access, server → why its line can't be used). Both empty
    when there is no [scoped_mcp]. Raises ConfigError when manager.toml can't be read."""
    path = home / "manager.toml"
    try:
        section = flat_toml.loads(path.read_text(encoding="utf-8")).get(SECTION, {})
    except (OSError, ValueError) as exc:
        raise ConfigError(f"{path} can't be read: {exc}") from None
    if not isinstance(section, dict):
        raise ConfigError(f"{path}: {SECTION} must be a [{SECTION}] section")
    good: Dict[str, Access] = {}
    broken: Dict[str, str] = {}
    for name, value in section.items():
        try:
            good[name] = access(value)
        except ValueError as exc:
            broken[name] = str(exc)
    return good, broken


def initiative_list(raw: dict, where: str) -> List[str]:
    """An initiative.toml's `scoped_mcp` list; raises ValueError when it isn't a list of names."""
    value = raw.get(KEY, [])
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise ValueError(f"{where}: {KEY} must be a list of server names, like [\"slack-shop\"]")
    return [v.strip() for v in value]


def _path(value: str, base: Path) -> Path:
    p = Path(os.path.expanduser(value))
    return Path(os.path.realpath(p if p.is_absolute() else base / p))


class Config:
    def __init__(self, home: Path, good: Dict[str, Access], broken: Dict[str, str],
                 roots: Dict[str, List[Path]], lists: Dict[str, List[str]]) -> None:
        self.home = home
        self.good = good                # server → Access
        self.broken = broken            # server → why its line can't be used
        self.roots = roots              # who → their folders
        self.lists = lists              # initiative → its scoped servers

    @property
    def scoped(self) -> List[str]:
        return list(self.good) + list(self.broken)

    def access(self, who: str) -> Dict[str, Access]:
        """server → Access, for every scoped server `who` may use."""
        if who == MANAGER:
            return dict(self.good)
        return {s: self.good[s] for s in self.lists.get(who, []) if s in self.good}

    def server(self, tool: str) -> Optional[Tuple[str, str]]:
        """(server, tool) when `tool` is a scoped server's, mcp__<server>__<tool>; else None."""
        found = [s for s in self.scoped if tool.startswith(f"mcp__{s}__") and len(tool) > len(s) + 7]
        if not found:
            return None
        server = max(found, key=len)
        return server, tool[len(server) + 7:]


def load(home: Path) -> Config:
    """The whole config: [scoped_mcp], and each initiative's folders and list. Raises ConfigError.
    With no [scoped_mcp], the initiatives are not read: nothing is scoped."""
    home = Path(os.path.realpath(home))
    good, broken = servers(home)
    roots: Dict[str, List[Path]] = {MANAGER: [home]}
    lists: Dict[str, List[str]] = {}
    if not good and not broken:
        return Config(home, good, broken, roots, lists)
    folder = home / "initiatives"
    for notes in sorted(folder.iterdir()) if folder.is_dir() else []:
        if not notes.is_dir():
            continue
        name, toml = notes.name, notes / "initiative.toml"
        roots[name], lists[name] = [notes], []
        if not toml.is_file():
            continue
        try:
            raw = toml_lite.loads(toml.read_text(encoding="utf-8"))
            lists[name] = initiative_list(raw, str(toml))
            for key in ("folder", "repos"):
                value = raw.get(key, [] if key == "repos" else "")
                for v in ([value] if key == "folder" else value):
                    if not isinstance(v, str):
                        raise ValueError(f"{toml}: {key} must be a path" + ("s" if key == "repos" else ""))
                    if v.strip():
                        roots[name].append(_path(v.strip(), notes))
        except (OSError, ValueError, TypeError) as exc:
            raise ConfigError(f"{toml} can't be read: {exc}", list(good) + list(broken)) from None
    return Config(home, good, broken, roots, lists)


def place(config: Config, folder: str, git=None) -> str:
    """Whose sessions run in `folder`: an initiative, MANAGER, or NOBODY."""
    import hub                       # its Folders: the same rule as the hub's, worktrees included
    folders = hub.Folders(config.roots, git or hub.git_info)
    return folders.initiative([folder]) or NOBODY


def decide(config: Config, who: str, tool: str) -> str:
    """"" when the call may go ahead; otherwise the one-line reason it is refused."""
    parts = config.server(tool)
    if parts is None:
        return ""
    server, name = parts
    if server in config.broken:
        return (f"MCP server {server} is refused until its line in the manager's manager.toml "
                f"[{SECTION}] is fixed: {config.broken[server]}. Tell the owner.")
    whose = "the manager's sessions" if who == MANAGER else f"{who}'s sessions"
    mine = config.access(who).get(server)
    if mine is None and who == NOBODY:
        return (f"MCP server {server} is scoped to initiatives, and this session's folder is no "
                f"initiative's. Don't try it another way; work from the initiative's folder, or ask the owner.")
    if mine is None:
        return (f"MCP server {server} is not one of {whose}' servers (initiative.toml `{KEY}`). "
                f"Don't try it another way; ask the owner if this session needs it.")
    if mine.read is not None and name not in mine.read:
        return (f"MCP server {server} is read only for {whose}, and {name} is not one of its read "
                f"tools. Don't try it another way; draft what you meant to do for the owner instead.")
    return ""


def guard(home: Path, payload: dict, git=None) -> str:
    """The hook's decision for one PreToolUse payload: "" to let it go ahead, else why not."""
    tool = str(payload.get("tool_name") or "")
    if not tool.startswith("mcp__"):
        return ""
    try:
        config = load(home)
    except ConfigError as exc:
        if exc.servers is not None and not any(tool.startswith(f"mcp__{s}__") for s in exc.servers):
            return ""
        return f"MCP scoping refuses this call until the config is fixed: {exc}"
    if config.server(tool) is None:
        return ""
    folder = str(payload.get("cwd") or os.getcwd())
    return decide(config, place(config, folder, git), tool)


def hide_args(home: Path, initiative: str) -> List[str]:
    """The argument that removes from a session of `initiative` the scoped tools it may not use:
    every tool of a scoped server not in its list, a read server's known write tools. [] when there
    is nothing to hide or the config can't be read (the hook refuses then). `=`: Herdr appends the
    first message."""
    try:
        config = load(home)
    except ConfigError:
        return []
    mine = config.access(initiative)
    rules = []
    for server in config.scoped:
        if server not in mine:
            rules.append(f"mcp__{server}__*")
        else:
            rules += [f"mcp__{server}__{t}" for t in mine[server].hide]
    return ["--disallowedTools=" + ",".join(rules)] if rules else []


def problems(home: Path) -> List[str]:
    """What is wrong with manager.toml [scoped_mcp], for `cos check`."""
    try:
        _, broken = servers(home)
    except ConfigError as exc:
        return [str(exc)]
    return [f"{s}: {why}; until it is fixed, every call to {s} is refused" for s, why in broken.items()]


# --- the hook in the owner's ~/.claude/settings.json ---------------------------------------------

def settings_path() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "settings.json"


def matcher(config: Config) -> str:
    """Every tool of every scoped server, and nothing else: the hook never starts for another tool."""
    def escape(name: str) -> str:            # for a JavaScript regex: not re.escape, which escapes "-"
        return re.sub(r"([.^$*+?()\[\]{}|\\/])", r"\\\1", name)

    return "^mcp__(" + "|".join(escape(s) for s in sorted(config.scoped)) + ")__"


def hook_entry(home: Path, config: Config) -> dict:
    home = Path(os.path.realpath(home))
    command = f"python3 {shlex.quote(str(home / 'core' / 'bin' / GUARD))} --home {shlex.quote(str(home))}"
    return {"matcher": matcher(config), "hooks": [{"type": "command", "command": command, "timeout": 10}]}


def _ours(entry) -> bool:
    return isinstance(entry, dict) and any(isinstance(h, dict) and GUARD in str(h.get("command", ""))
                                           for h in entry.get("hooks") or [])


def installed(settings: dict, want: Optional[dict]) -> str:
    """"" when the settings hold exactly the wanted hook (none when `want` is None); else what is wrong."""
    entries = (settings.get("hooks") or {}).get("PreToolUse") or []
    ours = [e for e in entries if _ours(e)]
    if want is None:
        return (f"the MCP guard hook is installed, but manager.toml scopes no server ([{SECTION}]), so "
                "it allows everything: remove its entry from the settings, or scope a server") if ours else ""
    if not ours:
        return "the MCP guard hook is not installed"
    if len(ours) > 1:
        return f"the MCP guard hook is installed {len(ours)} times"
    if ours[0] != want:
        return (f"the MCP guard hook is installed, but not as it should be now (another home, or "
                f"[{SECTION}] lists other servers)")
    return ""


def with_hook(settings: dict, want: dict) -> dict:
    """The settings with every earlier copy of the guard replaced by `want`, everything else kept."""
    out = json.loads(json.dumps(settings))
    hooks = out.setdefault("hooks", {})
    entries = [e for e in hooks.get("PreToolUse") or [] if not _ours(e)]
    hooks["PreToolUse"] = entries + [want]
    return out
