"""Rules for pi tool calls. A guard against mistakes, not an OS sandbox."""

from __future__ import annotations

import datetime as dt
import fcntl
import fnmatch
import hashlib
import hmac
import json
import os
import re
import shlex
import tempfile
import uuid
from collections import Counter
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from typing import NamedTuple, Optional

import attention
import hub
import initiative
import policy_git
import policy_hide
import policy_limits
import policy_paths
from hub import SERVER
from shell_split import PLAIN, SHELL_READS, Part, split
from shell_split import unwrapped as _unwrapped
from specialists import decision

DEFAULTS = Path(__file__).resolve().parents[1] / "templates" / "policy-defaults.json"
_LEGACY_ROLES = ("initiative-manager", "agent", "ticket-agent")
SPECIALIST = "specialist"
ROLES = (*_LEGACY_ROLES, SPECIALIST)
KINDS = ("allow", "ask", "deny")
TOOLS = dict(bash="Bash", read="Read", edit="Edit", write="Write", grep="Grep", find="Glob", ls="LS")
READS = ("Read", "Grep", "Glob", "LS")
WRITES = ("Edit", "Write")
NAME = re.compile(r"[A-Za-z0-9_-]+")
SCOPES = ("once", "task", "always")
ASK_OWNER = decision.ASK_OWNER
PANEL_SECRET = "the Attention panel's token is not available to agents"
OWNER_SECRETS = (attention.TOKEN, "cos-chat-read-token")  # the panel's token; the chat's (chat/owner.py READ_FILE)
OWNER_GRANT_MINUTES = 10
RECORD_ID = re.compile(r"[dr]-[0-9a-f]{32}")
MCP_RULE = re.compile(r"mcp__[A-Za-z0-9_*-]+__[A-Za-z0-9_*-]+")
# An initiative's own additions to the never-list (its policy file; defaults.json covers them all).
PROTECTED = {"protected_branches": policy_limits.valid_branch, "protected_endpoints": policy_limits.valid_endpoint,
             "protected_paths": policy_paths.valid_path, "hidden_paths": policy_paths.valid_path}
NO_LIMITS = policy_limits.Limits()
SECRET_CLI = {"op", "bw", "bws", "infisical", "doppler", "vault", "gopass", "pass", "secret.py"}
MERGE = "Bash(gh pr merge *)"
# A leading VAR=value that changes which program runs or what it loads. A command led by one of
# these never counts as covered by an allow rule written for the bare command.
RISKY_ENV = re.compile(r"PATH|IFS|ENV|BASH_ENV|SHELLOPTS|BASHOPTS|PS4|PROMPT_COMMAND|HOME|TMPDIR|"
                       r"LD_\w+|DYLD_\w+|PYTHONPATH|PYTHONHOME|PYTHONSTARTUP|PYTHONUSERBASE|PYTHONEXECUTABLE|"
                       r"PYTHONINSPECT|PYTHONBREAKPOINT|PYTHONWARNINGS|NODE_\w*|NPM_CONFIG_\w+|PERL\w*|RUBY\w*|GIT_\w+|"
                       r"GCONV_PATH|MALLOC_\w+|LOCPATH|NLSPATH|\w*_PATH")
ASSIGNMENT = re.compile(r"""[ \t]*([A-Za-z_][A-Za-z0-9_]*)=(?:'[^']*'|"(?:[^"\\$`]|\\.)*"|[^\s'"`$\\;&|<>()]*)[ \t]+""")


def _object(path: Path, missing):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return missing
    if not isinstance(value, dict):
        raise ValueError(f"{path.name} must contain a JSON object")
    return value


def _rule(rule: str) -> tuple:
    if isinstance(rule, str) and rule == rule.strip():
        if MCP_RULE.fullmatch(rule):
            return rule, None
        match = attention.RULE.fullmatch(rule)
        if match and match[1] in TOOLS.values() and (match[2] is None or match[2].strip()):
            return match[1], match[2]
    raise ValueError("bad rule: use a tool name, Bash(command pattern), a path rule, or mcp__server__tool")


def _time(text: str) -> float:
    try:
        return dt.datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text).timestamp()
    except (AttributeError, TypeError, ValueError, OverflowError):
        raise ValueError("until must be an ISO 8601 time") from None


def _now(now) -> dt.datetime:
    return dt.datetime.now().astimezone() if now is None else now


def _active(record: dict, now: dt.datetime) -> bool:
    return not record["until"] or now.timestamp() < _time(record["until"])


def _validate(data: dict) -> dict:
    if type(data.get("version")) is not int or data["version"] != 1:
        raise ValueError("policy version must be 1")
    for key, value in data.items():
        if key in _LEGACY_ROLES:
            if not isinstance(value, dict) or set(value) - set(KINDS):
                raise ValueError(f"{key}: use allow, ask and deny lists")
            lists = value.values()
        elif key == "im_may_grant":
            lists = [value]
        elif key in PROTECTED:
            if not isinstance(value, list) or not all(map(PROTECTED[key], value)):
                raise ValueError(f"{key} must list plain branch names, host:port addresses or full paths")
            continue
        elif key == "grants":
            if not isinstance(value, list):
                raise ValueError("grants must be a list")
            for grant in value:
                fields = {"rule", "role", "agent", "until", "by", "why", "request"}
                if (not isinstance(grant, dict) or set(grant) - {"session", "call", "mac"} != fields or
                        not all(isinstance(v, str) for v in grant.values()) or
                        ("session" in grant and not (grant["session"] and grant["agent"])) or
                        ("call" in grant and not ("session" in grant and re.fullmatch(r"[0-9a-f]{64}", grant["call"]))) or
                        ("mac" in grant and not (grant.get("call") and grant["until"] and
                                                 re.fullmatch(r"[0-9a-f]{64}", grant["mac"]))) or
                        grant["role"] not in ROLES or not grant["by"].strip() or not grant["why"].strip()):
                    raise ValueError("a grant needs a rule, role, agent, until, by, why and request")
                _rule(grant["rule"])
                if grant["until"]:
                    _time(grant["until"])
            continue
        elif key == "version":
            continue
        else:
            raise ValueError(f"unknown policy field {key}: a session older than this policy file must be restarted")
        for rules in lists:
            if not isinstance(rules, list):
                raise ValueError("rules must be a list")
            for rule in rules:
                _rule(rule)
    return data


def _path(home: Path, name: str) -> Path:
    if not NAME.fullmatch(name) or name == "defaults":
        raise ValueError("give an initiative name other than defaults")
    return home / "policies" / (name + ".json")


def _local(home: Path, name: str) -> dict:
    return _validate(_object(_path(home, name), {"version": 1}))


def _defaults(home: Path) -> dict:
    data = _object(home / "policies" / "defaults.json", None)
    return _validate(_object(DEFAULTS, {}) if data is None else data)


def _rules(data: dict, role: str, kind: str) -> list:
    section = "agent" if role == "ticket-agent" and role not in data else role
    return data.get(section, {}).get(kind, [])


def show(home: Path, name: str) -> dict:
    local, defaults = _local(home, name), _defaults(home)
    return {"version": 1, **{role: {kind: list(dict.fromkeys(_rules(local, role, kind) +
                                                            _rules(defaults, role, kind))) for kind in KINDS}
                              for role in _LEGACY_ROLES},
            "im_may_grant": local.get("im_may_grant", []), "grants": local.get("grants", []),
            **{key: list(value) for key, value in zip(PROTECTED, _limits(local, defaults))}}


def _limits(local: dict, defaults: dict) -> policy_limits.Limits:
    return policy_limits.Limits(*(tuple(dict.fromkeys([*local.get(key, []), *defaults.get(key, [])]))
                                  for key in PROTECTED))


def mcp_reach(path: Path) -> dict:
    """Per server in an MCP config, its address or command line: what a call to it goes to."""
    return reach_of(_object(path, {}).get("mcpServers", {}))


def reach_of(servers: Mapping) -> dict:
    """The same for the servers themselves."""
    return {name: " ".join(policy_limits.strings({k: v for k, v in entry.items() if k in ("url", "command", "args")}))
            for name, entry in servers.items() if isinstance(entry, dict)}


def mcp_servers(path: Path) -> tuple:
    servers = _object(path, {}).get("mcpServers", {})
    if not isinstance(servers, dict) or not all(NAME.fullmatch(name) for name in servers):
        raise ValueError("mcpServers must be an object keyed by server name")
    return tuple(servers)


class Tool(NamedTuple):
    name: str
    server: str = ""
    method: str = ""


def translate(name: str, args: dict, servers: tuple) -> Tool:
    native = TOOLS.get(name.lower(), name)
    if native in TOOLS.values():
        return Tool(native)
    proxy = name == "mcp"
    if proxy:
        method = args.get("tool")
        if args.get("action", "call") != "call" or not isinstance(method, str):
            return Tool("")
        if "server" in args:
            server = args["server"]
            return (Tool(f"mcp__{server}__{method}", server, method)
                    if server in servers and NAME.fullmatch(method) else Tool(""))
        name = method
    for server in sorted(servers, key=len, reverse=True):
        prefixes = (f"mcp__{server}__", f"{server}_") + ((f"{server}/",) if proxy else ())
        for prefix in prefixes:
            if name.startswith(prefix) and NAME.fullmatch(name[len(prefix):]):
                return Tool(f"mcp__{server}__{name[len(prefix):]}", server, name[len(prefix):])
    return Tool("")


def _history_tool(name: str) -> Tool:
    if MCP_RULE.fullmatch(name) and "*" not in name:
        server, method = name[5:].rsplit("__", 1)
        return Tool(name, server, method)
    return translate(name, {}, ())


def _path_at(text: str, cwd: Path, user_home: Path) -> Path:
    return user_home / text[2:] if text.startswith("~/") else cwd / text


def _inside(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


def _secret(path: Path) -> bool:
    return any(p == ".env" or p.startswith(".env.") or p in (".netrc", ".git-credentials", "auth.json")
               for p in path.parts)


def _protected(path: Path, launchers: set) -> bool:
    parts = path.parts
    return ("policies" in parts or any(parts[i:i + 2] in (("core", "pi"), ("core", "harness"))
                                      for i in range(len(parts))) or
            path in launchers or path.name in launchers)


def _labels(name: str) -> set:
    return set(re.split(r"[^a-z]+", name.lower()))


PRODUCTION = {"prod", "production"}


def _family(words: tuple) -> str:
    command = words[0]
    if command == "git" and policy_limits.git_args(words)[:1] == ["push"]:
        return "push"
    if words[:3] == ("gh", "pr", "merge"):
        return "merge"
    args = words[1:]
    if command == "terraform" and args and args[0].startswith("-chdir="):
        args = args[1:]
    terraform_apply = (command == "terraform" and args[:1] == ("apply",) and
                       tuple(arg for arg in args[1:] if arg != "-no-color") not in
                       (("-h",), ("-help",), ("--help",)))
    if terraform_apply or any(re.match(r"(?:deploy(?:ment)?)(?:$|[-_:])", word.lower()) for word in words):
        return "deploy"
    if command in ("kubectl", "helm") and len(words) > 1:
        verbs = {"apply", "replace", "rollout"} if command == "kubectl" else {"upgrade", "install"}
        if verbs.intersection(words[1:] if words[1].startswith("-") else words[1:2]):
            return "deploy"
    if command == "npx":
        while args and (args[0] in ("-y", "--yes") or args[0].startswith("--yes=")):
            args = args[1:]
        if args[:1] == ("--",):
            args = args[1:]
    if (command in ("rm", "rmdir", "unlink", "trash", "rimraf") or
            (command == "npx" and args[:1] == ("rimraf",)) or
            (command == "find" and "-delete" in words[1:]) or
            any(word in ("delete", "destroy", "remove") for word in words[1:])):
        return "delete"
    if ((command in ("npm", "pnpm", "yarn", "pip", "pip3", "brew", "apt", "uv") and
         any(word in ("install", "add") for word in words[1:])) or
            (command in ("python", "python3") and words[1:3] == ("-m", "pip") and "install" in words[3:])):
        return "install"
    return ""


def _removes_protected_tree(part: Part, launchers: set, roots: tuple) -> bool:
    words = part.words
    if words[:1] != ("rm",) or not any(re.fullmatch(r"--recursive|-[a-zA-Z]*[rR][a-zA-Z]*", w)
                                       for w in words[1:words.index("--") if "--" in words else len(words)]):
        return False
    protected = {root / sub for root in roots for sub in ("policies", "core/pi", "core/harness")}
    protected.update(p for p in launchers if isinstance(p, Path))
    return any(_inside(target, operand) and os.path.lexists(target)
               for operand in part.paths for target in protected)


def _refused(tool: Tool, part: Part, launchers: set, roots: tuple = (),
             limits: policy_limits.Limits = NO_LIMITS) -> tuple:
    """The never-list: what is refused everywhere, and this initiative's own limits."""
    if why := policy_limits.over(tool.server, tool.method, part.words, limits):
        return "never-list", why
    return _never(tool, part, launchers, roots)


def _never(tool: Tool, part: Part, launchers: set, roots: tuple = ()) -> tuple:
    if tool.server and _labels(tool.server) & PRODUCTION:
        read_only = re.match(r"^(?:get|list|read|search|view|describe|status)(?:$|[_-])", tool.method)
        changes = _labels(tool.method) & {"write", "update", "create", "delete", "remove", "deploy", "set"}
        if not read_only or changes:
            return "never-list", "only the owner can write to a production server"
    words = part.words
    if words:
        command = words[0]
        family = _family(words)
        if command == "sudo":
            return "never-list", "only the owner can allow sudo"
        if (command in SECRET_CLI or (command == "aws" and "secretsmanager" in words[1:]) or
                (command == "gcloud" and "secrets" in words[1:]) or
                (command.startswith("python") and any(Path(w).name == "secret.py" for w in words[1:]))):
            return "never-list", "only the owner can allow access to secrets"
        if family == "deploy":
            labels = set().union(*map(_labels, words))
            if labels & PRODUCTION or not labels & {"dev", "development", "test", "local", "staging"}:
                return "never-list", "only the owner can allow a production deploy"
        if family == "merge":
            return MERGE, ASK_OWNER  # This owner-only ask is itself on the never-list.
    if any(_secret(p) for p in part.paths):
        return "never-list", "only the owner can allow access to secrets"
    writes = tool.name in WRITES or (words and words[0] not in SHELL_READS)
    if writes and (any(_protected(p, launchers) for p in part.paths) or
                   _removes_protected_tree(part, launchers, roots)):
        return "never-list", "only the owner can allow changes to policies, harness files or launchers"
    return "", ""


def _targets(text: str, cwd: Path, user_home: Path) -> tuple:
    path = _path_at(text, cwd, user_home)
    return tuple(dict.fromkeys((Path(os.path.abspath(path)), path.resolve())))


def _literal_git_path(path: str) -> bool:
    return not path.startswith("~") and not any(char in path for char in "$*?[]{}")


def _git_directory(command: str, words: tuple, cwd: Path, notes: Path):
    if words[:2] != ("git", "-C") or len(words) < 4 or not re.match(r"^git\s+-C\s", command):
        return None
    directory = words[2]
    if directory == "$MANAGER_HOME" and re.match(r'^git\s+-C\s+"\$MANAGER_HOME"\s', command):
        return notes
    return cwd / directory if _literal_git_path(directory) else None


def _shell_part(command, words, cwd: Path, user_home: Path, notes: Path = None) -> Part:
    # Look at operands, including --file=path and NAME=path. We don't interpret the program.
    words = tuple(words)
    paths = tuple(p for word in words[1:] for p in _targets(word.split("=", 1)[-1], cwd, user_home))
    directory = _git_directory(command, words, cwd, notes)
    if directory is not None:
        paths += tuple(p for word in words[4:] for p in _targets(word, directory, user_home))
    return Part(command, words, paths, cwd)


def _shell_parts(command: str, cwd: Path, user_home: Path, notes: Path) -> Iterator[Part]:
    folder = cwd
    for text, words in split(command):
        part = _shell_part(text, words, cwd, user_home, notes)
        if folder != cwd:  # The `cd` before it may also have failed: look from both folders.
            moved = _shell_part(text, words, folder, user_home)
            part = part._replace(paths=part.paths + moved.paths, folder=folder)
        yield part
        folder = policy_paths.after_cd(words, folder, user_home)


def _call_parts(tool: Tool, args: dict, cwd: Path, user_home: Path, notes: Path = None) -> list:
    if tool.name == "Bash":
        command = args.get("command")
        if not isinstance(command, str):
            raise ValueError(PLAIN)
        return list(_shell_parts(command, cwd, user_home, notes))
    if tool.name in READS + WRITES:
        path = args.get("path", args.get("file_path", "." if tool.name in READS[1:] else None))
        if not isinstance(path, str) or not path or "\x00" in path or path.startswith("~") and not path.startswith("~/"):
            raise ValueError("give a file or folder path")
        return [Part(paths=_targets(path, cwd, user_home))]
    return [Part()]


def _path_match(path: Path, pattern: str, cwd: Path, user_home: Path) -> bool:
    # Claude Code uses // for an absolute path, / for a project path and ** across directories.
    pattern = pattern[1:] if pattern.startswith("/") else pattern
    full = Path(os.path.abspath(_path_at(pattern, cwd, user_home)))
    if full.name == "**" and path == full.parent:
        return True
    glob = ""
    for piece in re.split(r"(\*\*/|\*\*|\*)", str(full)):
        glob += {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*"}.get(piece, re.escape(piece))
    return re.fullmatch(glob, str(path)) is not None


def _bash_forms(command: str, kind: str) -> list:
    """The forms of one shell command a Bash rule is compared with: as written, and without its
    leading VAR=value assignments. A deny or ask rule sees the bare form always; an allow rule only
    when no assignment is risky (it can change which program runs: PATH, LD_PRELOAD, PYTHONPATH…)."""
    forms, rest, names = [command], command, []
    while True:
        m = ASSIGNMENT.match(rest)
        if not m:
            break
        names.append(m.group(1))
        rest = rest[m.end():]
    if names and rest.strip() and (kind != "allow" or not any(RISKY_ENV.fullmatch(n) for n in names)):
        forms.append(rest)
    return forms


def _matches(rule: str, tool: Tool, part: Part, cwd: Path, user_home: Path, kind: str, servers: tuple) -> bool:
    name, pattern = _rule(rule)
    if tool.server:
        # Prefer a configured name, longest first, before interpreting a server glob.
        if name.startswith("mcp__"):
            for server in sorted(servers, key=len, reverse=True):
                prefix = f"mcp__{server}__"
                if name.startswith(prefix):
                    return tool.server == server and fnmatch.fnmatchcase(tool.method, name[len(prefix):])
            for i in range(len(name) - 3, 5, -1):
                if name.startswith("__", i) and any(fnmatch.fnmatchcase(s, name[5:i]) for s in servers):
                    return fnmatch.fnmatchcase(tool.server, name[5:i]) and fnmatch.fnmatchcase(tool.method, name[i + 2:])
        return False
    if name != tool.name:
        return False
    if name == "Bash":
        named = kind != "allow" or policy_git.covers(pattern or "", part.words, cwd, part.folder)
        return named and any(attention.bash_matches(pattern or "*", form) for form in _bash_forms(part.command, kind))
    if pattern is None:
        return True
    paths = part.paths[-1:] if kind == "allow" else part.paths
    return any(_path_match(path, pattern, cwd, user_home) for path in paths)


def _launchers(ini, cwd: Path, user_home: Path) -> set:
    result = set()
    for launcher, folder in [(ini.launcher, ini.folder), *((p.launcher, p.folder) for p in ini.parts.values())]:
        words = _unwrapped(shlex.split(launcher))
        if not words:
            continue
        paths = words[:1]
        if Path(words[0]).name in ("sh", "bash", "zsh", "python", "python3") and len(words) > 1:
            if not words[1].startswith("-"):
                paths.append(words[1])
        for raw in paths:
            result.update(_targets(raw, folder, user_home))
            result.update(_targets(raw, cwd, user_home))
            if "/" not in raw:
                result.add(raw)
    return result


def _git_by_path(words: tuple, cwd: Path, root: Path, user_home: Path, literal: bool = False) -> bool:
    if not _inside(cwd.resolve(), root):
        return False
    if words[:2] == ("git", "add"):
        paths = words[3:] if words[2:3] == ("--",) else words[2:]
    elif words[:2] == ("git", "commit") and "--" in words:
        options = words[2:words.index("--")]
        if options and not (len(options) == 2 and options[0] in ("-m", "--message")):
            return False
        paths = words[words.index("--") + 1:]
    else:
        return False
    return bool(paths) and all(not p.startswith(("-", ":")) and (not literal or _literal_git_path(p)) and all(
        target != root and _inside(target, root) for target in _targets(p, cwd, user_home)
    ) for p in paths)


def _default_allow(rule: str, tool: Tool, part: Part, cwd: Path, user_home: Path, ini, role: str, servers: tuple) -> bool:
    if rule == f"{tool.name}(./**)" and tool.name in READS + WRITES:
        roots = [cwd] if role != "initiative-manager" else [ini.notes]
        if role == "initiative-manager" and tool.name in READS:
            roots.extend([ini.folder, *ini.repos])
        return any(all(_inside(path, root.resolve()) for path in part.paths) for root in roots)
    if role == "initiative-manager" and rule in ("Bash(git add *)", "Bash(git commit *)"):
        directory = _git_directory(part.command, part.words, cwd, ini.notes)
        if directory is not None:
            words = ("git", *part.words[3:])
            return (_git_by_path(words, directory, ini.notes.resolve(), user_home, literal=True) and
                    attention.bash_matches(_rule(rule)[1], " ".join(words)))
        if not _git_by_path(part.words, cwd, ini.notes.resolve(), user_home):
            return False
    if role == "initiative-manager" and rule.startswith("Bash(python3 core/bin/"):
        command = re.sub(r'^python3\s+"\$MANAGER_HOME/(core/bin/[\w.-]+)"(?=\s|$)',
                         r"python3 \1", part.command)
        return attention.bash_matches(_rule(rule)[1], command)
    return _matches(rule, tool, part, cwd, user_home, "allow", servers)


def _result(decision: str, rule: str, reason: str) -> dict:
    return {"decision": decision, "rule": rule, "reason": reason,
            "denial": f"d-{uuid.uuid4().hex}" if decision == "deny" else ""}


_Owner = tuple[Path, str, str, str, str, Path, Path, tuple, dict, dt.datetime, Optional[Path]]


def _legacy_allows(default: list, tool: Tool, cwd: Path, ini: initiative.Initiative, *, role: str) -> list:
    if not tool.server:
        return default
    if role == "initiative-manager":
        manager = ini.parts.get(initiative.MANAGER)
        local_servers: Collection[str] = manager.mcp if manager else ()
    else:
        local_servers = set(mcp_servers(cwd / ".mcp.json")) | set(mcp_servers(ini.folder / ".mcp.json"))
    return [*default, f"mcp__{tool.server}__*"] if tool.server in local_servers else default


def _legacy_rules(defaults: dict, local: dict, owner: _Owner, tool: Tool, *,
                  ini: initiative.Initiative) -> decision.Rules:
    home, name, role, agent, session, cwd, _, _, call, now, _ = owner
    def allowances() -> tuple[list, list]:
        active = [g for g in local.get("grants", []) if _for_session(g, role, agent, session, now)]
        allow = [g["rule"] for g in active if "call" not in g] + _rules(local, role, "allow")
        return allow, _legacy_allows(_rules(defaults, role, "allow"), tool, cwd, ini, role=role)

    def once() -> str:
        if any("call" in g and "mac" not in g and _for_session(g, role, agent, session, now)
               for g in local.get("grants", [])):
            return _use_once(home, name, role, agent, session, call_key(cwd, call), now)
        return ""

    return decision.Rules(_rules(local, role, "deny") + _rules(defaults, role, "deny"),
                  _rules(local, role, "ask") + _rules(defaults, role, "ask"), allowances, once)


def _specialist_rules(source: decision.ClassRules, local: dict, owner: _Owner, tool: Tool) -> decision.Rules:
    _, name, role, agent, session, _, _, _, _, now, _ = owner

    def allowances() -> tuple[Sequence[str], Sequence[str]]:
        grants = tuple(g["rule"] for g in local.get("grants", []) if agent and g["agent"] == agent and
                       "call" not in g and _for_session(g, role, agent, session, now)
                       and source.covers_grant(g["rule"]))
        return grants + source.allow, ()

    return decision.Rules(source.deny, source.ask, allowances, only=source.only_for(tool.name), label=name)


def check(home: Path, name: str, role: str, call: dict, *, cwd: Path, user_home: Path,
          servers: tuple = (), reach: Mapping[str, str] | None = None,
          agent: str = "", session: str = "", now: dt.datetime | None = None,
          panel_token_path: Path | None = None,
          rule_source: Callable[[], decision.ClassRules] | None = None) -> dict:
    """Check {tool, input}; cwd and the server names come from the session, not the tool input."""
    if not isinstance(call, dict) or not isinstance(call.get("tool"), str) or not isinstance(call.get("input"), dict):
        raise ValueError("a call needs a tool name and an input object")
    args = call["input"]
    tool = translate(call["tool"], args, servers)
    # 1. Keep the hub reachable even when an initiative's policy cannot be loaded.
    if tool.server == SERVER:
        return _result("allow", f"mcp__{SERVER}__*", "the hub is always allowed")
    if role not in ROLES or not tool.name:
        return _result("deny", "", "no rule allows this call")
    _path(home, name)
    ini = initiative.load(home, name)
    try:
        parts = _call_parts(tool, args, cwd, user_home, ini.notes if role == "initiative-manager" else None)
    except ValueError as exc:
        return _result("deny", "", str(exc))
    # The owner's secrets (the signing token, the chat's read token) are not permissions agents can request.
    if any(name in path.parts for name in OWNER_SECRETS for part in parts for path in part.paths):
        return _result("deny", "", PANEL_SECRET)
    now = _now(now)
    owner = (home, name, role, agent, session, cwd, user_home, servers, call, now, panel_token_path)
    # 2. A never-list match holds for the whole call unless the owner signed it.
    launchers = _launchers(ini, cwd, user_home) if tool.name in (*WRITES, "Bash") else set()
    limits = policy_limits.with_default_branches(
        _limits(_local(home, name), _defaults(home)), parts, cwd)
    endpoint = policy_limits.endpoint_of(tool.server, args, parts, limits.endpoints, (reach or {}).get(tool.server, ""))
    folder = policy_paths.over(tool.name, args, parts, limits.paths, cwd=cwd, home=user_home)
    beside = policy_hide.review(tool.name, args, parts, limits.hidden, cwd=cwd, home=user_home)
    fenced = (f"only the owner can allow a call to {endpoint}, a protected address" if endpoint else
              f"only the owner can allow anything that reaches {folder}, a protected folder" if folder else
              beside.refusal())
    for part in parts:
        rule, reason = _refused(tool, part, launchers, (home, ini.notes, cwd, ini.folder, *ini.repos), limits)
        if fenced and not rule:
            rule, reason = "never-list", fenced
        if rule:
            if _use_owner_grant(*owner):
                return _result("allow", rule, "one-call grant from the owner")
            return _result("deny", rule, reason)
    return beside.applied(_check_rules(owner, tool, parts, ini, rule_source=rule_source))


def _check_rules(owner: _Owner, tool: Tool, parts: Sequence[Part], ini: initiative.Initiative, *,
                 rule_source: Callable[[], decision.ClassRules] | None) -> dict:
    home, name, role, _, _, cwd, user_home, servers, _, _, _ = owner
    local = _local(home, name)
    if role == SPECIALIST:
        if rule_source is None:
            return _result("deny", "", "no class policy for this specialist")
        try:
            source = rule_source()
        except (OSError, ValueError) as exc:
            return _result("deny", "", str(exc))
        rules = _specialist_rules(source, local, owner, tool)
        servers = source.servers
    else:
        rules = _legacy_rules(_defaults(home), local, owner, tool, ini=ini)

    def match(rule: str, part: Part, kind: str) -> bool:
        if kind == "default":
            return _default_allow(rule, tool, part, cwd, user_home, ini, role, servers)
        return _matches(rule, tool, part, cwd, user_home, kind, servers)

    return _result(*decision.decide(rules, parts, match, partial(_use_owner_grant, *owner, local=local)))


def explain(home: Path, name: str, role: str, call: dict, *, cwd: Path, user_home: Path,
            servers: tuple = (), reach: Mapping[str, str] | None = None, agent: str = "",
            rule_source: Callable[[], decision.ClassRules] | None = None) -> dict:
    """Explain a policy decision along with the action it evaluated."""
    result = check(home, name, role, call, cwd=cwd, user_home=user_home, servers=servers, reach=reach,
                   agent=agent, rule_source=rule_source)
    action, _ = describe_call(call, servers)
    return {**result, "sentence": f"The agent wants to {action}." if action else ""}


def describe_call(call: dict, servers: tuple) -> tuple:
    """What an action does, without copying its arguments into the explanation."""
    tool = translate(call["tool"], call["input"], servers)
    if tool.server:
        return (f"use the {tool.method} tool on the {tool.server} server",
                "This sends the specified operation to that service.")
    if tool.name == "Bash":
        try:
            parts = split(call["input"].get("command") or "")
        except (TypeError, ValueError, AttributeError):
            parts = []
        families = set()
        for _, words in parts:
            elevated = words[0] == "sudo"
            if elevated:
                families.add("sudo")
                words = words[1:]
                while words and words[0] in ("-n", "--non-interactive"):
                    words.pop(0)
                words = _unwrapped(words)
                if not words or words[0].startswith("-"):
                    continue
                words[0] = Path(words[0]).name
                if words[0] in SHELL_READS:
                    continue  # A search pattern or file name is not an action.
            if words[:2] == ["npm", "install"]:
                families.add("install")  # The arguments may name a package or folder, not an action.
                continue
            family = "secrets" if words[0] in SECRET_CLI else _family(tuple(words))
            if family or not elevated:
                families.add(family)
        actions, effects = zip(*((action, effect) for family, action, effect in (
            ("sudo", "run a command as an administrator", "gives that command more access than the agent has"),
            ("secrets", "access a secrets store", "can make private credentials available to the agent"),
            ("merge", "merge a pull request", "puts the proposed changes on the target branch"),
            ("push", "push changes to a remote repository", "updates branches or tags on the remote"),
            ("deploy", "deploy changes", "can change what a running service does"),
            ("delete", "delete something", "can remove files or records"),
            ("install", "install a package", "adds software to the working environment"),
            ("", "run a shell command", "lets the action run from its working folder"),
        ) if family in (families or {""})))
        title = " and ".join(filter(None, (", ".join(actions[:-1]), actions[-1])))
        return title, "This " + "; it also ".join(effects) + "."
    return {"Read": ("read a file", "This makes its contents available to the agent."),
            "Edit": ("edit a file", "This changes its contents."),
            "Write": ("write a file", "This creates or replaces its contents."),
            "Grep": ("search inside files", "This makes matching text available to the agent."),
            "Glob": ("find files", "This returns matching file names."),
            "LS": ("list a folder", "This returns the names of its contents.")}.get(tool.name, ("", ""))


def shown(call: dict, servers: tuple, limit: int = 300) -> str:
    """A call as a person reads it, in rule notation: Bash(npm test), Read(src/a.py), mcp__plane__list."""
    try:
        args = call["input"]
        tool = translate(call["tool"], args, servers)
        if tool.server:
            text = tool.name
        elif tool.name == "Bash":
            text = f"Bash({' '.join(str(args.get('command', '')).split())})"
        elif tool.name in READS + WRITES:
            text = f"{tool.name}({args.get('path', args.get('file_path', ''))})"
        else:
            text = tool.name or str(call["tool"])
    except (KeyError, TypeError, AttributeError):
        text = str(call.get("tool", "?")) if isinstance(call, dict) else "?"
    return text if len(text) <= limit else text[:limit - 1] + "…"


def owner_only(result: dict) -> bool:
    return result["rule"] == "never-list" or result["reason"] == ASK_OWNER


def denial_context(denial: dict) -> dict:
    return dict(cwd=Path(denial["cwd"]), user_home=Path(denial["user_home"]), servers=tuple(denial["servers"]))


@contextmanager
def _lock(folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / ".lock").open("a", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _for_session(grant: dict, role: str, agent: str, session: str, now: dt.datetime) -> bool:
    return (grant["role"] == role and grant["agent"] in ("", agent) and
            grant.get("session", session) == session and _active(grant, now))


def call_key(cwd: Path, call: dict) -> str:
    text = json.dumps([str(cwd.resolve()), call], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def _use_once(home, name, role, agent, session, key, now) -> str:
    path = _path(home, name)
    with _lock(path.parent):
        data = _local(home, name)
        records = data.get("grants", [])
        used = [g for g in records if "mac" not in g and g.get("call") == key and
                _for_session(g, role, agent, session, now)]
        if not used:
            return ""
        data["grants"] = [g for g in records if g not in used]
        _write(path, data, [("used", agent, g["rule"], g["request"], "") for g in used], now)
        return used[0]["rule"]


def request_identity(denial: dict) -> list:
    return [denial[k] for k in ("home", "initiative", "role", "agent", "session")] + [
        call_key(Path(denial["cwd"]), denial["call"])]


def _owner_key(cwd, user_home, servers, call):
    return call_key(cwd, {"call": call, "user_home": str(user_home.resolve()), "servers": sorted(servers)})


def _owner_mac(token, home, name, grant):
    text = json.dumps(["pi-owner-grant", str(home.resolve()), name,
                       {k: v for k, v in grant.items() if k != "mac"}], sort_keys=True, separators=(",", ":"))
    return hmac.new(token.encode(), text.encode(), hashlib.sha256).hexdigest()


def grant_owner(home: Path, denial: dict, request: str, token: str, now: dt.datetime) -> str:
    """Sign the recorded call, after Attention has authenticated the panel's click."""
    if not token or denial["reason"] == PANEL_SECRET:
        raise ValueError("this call cannot receive an owner grant")
    name = denial["initiative"]
    path = _path(home, name)
    call, context = denial["call"], denial_context(denial)
    tool = translate(call["tool"], call["input"], context["servers"])
    until = (now + dt.timedelta(minutes=OWNER_GRANT_MINUTES)).isoformat()
    grant = dict(rule=tool.name, role=denial["role"], agent=denial["agent"], until=until, by="owner",
                 why="Attention click", request=request, session=denial["session"],
                 call=_owner_key(**context, call=call))
    grant["mac"] = _owner_mac(token, home, name, grant)
    with _lock(path.parent):
        data = _local(home, name)
        grants = data.setdefault("grants", [])
        if not any(g.get("mac") and g["request"] == request for g in grants):
            grants.append(grant)
            _write(path, data, [("grant once", "owner", tool.name, request, until)], now)
    return until


def _use_owner_grant(home, name, role, agent, session, cwd, user_home, servers, call, now, token_path, local=None):
    if not (agent and session and token_path is not None):
        return False
    local = _local(home, name) if local is None else local
    if not any(g.get("mac") and _for_session(g, role, agent, session, now) for g in local.get("grants", [])):
        return False
    key = _owner_key(cwd, user_home, servers, call)
    token = attention.read_token(token_path)
    if not token:
        return False
    path = _path(home, name)
    with _lock(path.parent):
        data = _local(home, name)
        grants = data.get("grants", [])
        for grant in grants:
            if (grant.get("mac") and grant["agent"] == agent and grant["session"] == session and
                    grant["call"] == key and _for_session(grant, role, agent, session, now) and
                    hmac.compare_digest(grant["mac"], _owner_mac(token, home, name, grant))):
                grants.remove(grant)
                _write(path, data, [("used", agent, grant["rule"], grant["request"], "")], now)
                return True
    return False


def _write(path: Path, data: dict, entries: list, now: dt.datetime) -> None:
    _validate(data)
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    lines = []
    for action, by, what, why, until in entries:
        fields = (now.isoformat(timespec="seconds"), by, action, path.stem, what, why, until or "no expiry")
        lines.append("- " + " · ".join(" ".join(field.split()) for field in fields) + "\n")
    # Publish the policy only after its audit entry has reached disk.
    with (path.parent / "log.md").open("a", encoding="utf-8") as log:
        temp = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as out:
                temp = Path(out.name)
                out.write(text)
                out.flush()
                os.fsync(out.fileno())
            offset = log.tell()
            log.write("".join(lines))
            log.flush()
            os.fsync(log.fileno())
            try:
                temp.replace(path)
            except OSError:
                log.truncate(offset)
                raise
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)


def _mcp_family(method: str) -> str:
    verb = re.split(r"[_-]", method, maxsplit=1)[0]
    return "delete" if verb in ("remove", "destroy") else verb


def _check_grant(rule: str, cwd: Path, user_home: Path, launchers: set,
                 limits: policy_limits.Limits = NO_LIMITS) -> None:
    tool, pattern = _rule(rule)
    if pattern and (policy_limits.endpoint_in([pattern], limits.endpoints) or
                    policy_paths.named(pattern, limits.paths + limits.hidden, cwd, user_home)):
        raise ValueError("cannot grant a never-list rule")
    if tool == "Bash" and pattern:
        # Check what the rule names explicitly. A broad rule never overrides a runtime denial.
        parts = [_shell_part(part, words, cwd, user_home) for part, words in split(pattern.removesuffix(":*"))]
        if len(parts) != 1:
            raise ValueError("a Bash rule must name one command")
    elif tool in READS + WRITES and pattern:
        target = pattern[1:] if pattern.startswith("/") else pattern
        parts = [Part(paths=_targets(target, cwd, user_home))]
    else:
        parts = [Part()]
    translated = _history_tool(tool) if not MCP_RULE.fullmatch(tool) else Tool(tool, *tool[5:].rsplit("__", 1))
    for part in parts:
        denied, _ = _refused(translated, part, launchers, (cwd,), limits)
        if denied:
            raise ValueError("cannot grant a never-list rule")


def _check_pending_asks(root: Path, home: Path, ini, role: str, rule: str, agent: str) -> None:
    """A shell grant must not take a pending ask away from the owner."""
    identity = [str(home.resolve()), ini.name, role]
    for path in (root / "requests").glob("r-*.json"):
        pending = record(root, "requests", path.stem)
        if not pending or pending["state"] != "pending" or pending["identity"][:3] != identity:
            continue
        if agent and pending["identity"][3] != agent:
            continue
        denial = record(root, "denials", pending["denial"])
        if not denial or denial["reason"] != ASK_OWNER or request_identity(denial) != pending["identity"]:
            continue
        cwd, user_home, servers = Path(denial["cwd"]), Path(denial["user_home"]), tuple(denial["servers"])
        call = denial["call"]
        tool = translate(call["tool"], call["input"], servers)
        parts = _call_parts(tool, call["input"], cwd, user_home, ini.notes if role == "initiative-manager" else None)
        if any(_matches(denial["rule"], tool, part, cwd, user_home, "ask", servers) and
               _matches(rule, tool, part, cwd, user_home, "allow", servers) for part in parts):
            raise ValueError(f"only the owner may grant the call in pending request {pending['id']}")


def grant(home: Path, name: str, role: str, rule: str, *, why: str, user_home: Path, by: str = "manager",
          until: str = "", agent: str = "", request: str = "", now: dt.datetime | None = None,
          root: Path | None = None,
          rule_source: Callable[[], decision.ClassRules] | None = None) -> dict:
    """Grant a rule, subject to the selected specialist class ceiling when applicable."""
    if role == SPECIALIST and not (agent and rule_source and rule_source().covers_grant(rule)):
        raise ValueError("a specialist grant needs a class, a terminal and a rule within may_grant")
    path = _path(home, name)
    ini = initiative.load(home, name)
    _check_grant(rule, ini.folder, user_home, _launchers(ini, ini.folder, user_home),
                 _limits(_local(home, name), _defaults(home)))
    now = _now(now)
    record = dict(rule=rule, role=role, agent=agent, until=until, by=by, why=why, request=request)
    _validate({"version": 1, "grants": [record]})
    if not _active(record, now):
        raise ValueError("until must be in the future")
    with _lock(path.parent):
        if root is not None:
            _check_pending_asks(root, home, ini, role, rule, agent)
        data = _local(home, name)
        records = data.setdefault("grants", [])
        if record not in records:
            records.append(record)
            _write(path, data, [("grant", by, f"{role} {agent} {rule}", why, until)], now)
    return record


def delegate(home: Path, name: str, rule: str, *, why: str, user_home: Path, now=None) -> dict:
    """Widen the initiative manager's ceiling without allowing any call yet."""
    if not why.strip():
        raise ValueError("delegation needs a reason")
    path = _path(home, name)
    ini = initiative.load(home, name)
    _check_grant(rule, ini.folder, user_home, _launchers(ini, ini.folder, user_home),
                 _limits(_local(home, name), _defaults(home)))
    with _lock(path.parent):
        data = _local(home, name)
        rules = data.setdefault("im_may_grant", [])
        if rule not in rules:
            rules.append(rule)
            _write(path, data, [("delegate", "manager", rule, why, "")], _now(now))
    return {"im_may_grant": rules}


def own_rules(home: Path, name: str = "") -> dict:
    """An initiative's policy file as it is; with no name, the one for every initiative."""
    return _local(home, name) if name else _defaults(home)


@contextmanager
def changing(home: Path, name: str, now: dt.datetime) -> Iterator[tuple[dict, list]]:
    """The initiative's policy to change in place, with the log entries to add; written when it ends well."""
    path = _path(home, name)
    with _lock(path.parent):
        data = _local(home, name)
        entries: list[tuple[str, str, str, str, str]] = []
        yield data, entries
        if entries:
            _write(path, data, entries, now)


def protect(home: Path, name: str, limits: policy_limits.Limits, *, why: str,
            now: dt.datetime | None = None) -> dict:
    """Put branches, addresses and folders on an initiative's never-list. Taking one off is the owner's, by hand."""
    if not why.strip() or not any(limits):
        raise ValueError("protect needs a branch, an endpoint or a path, and a reason")
    ini = initiative.load(home, name)
    own = (home, ini.folder, ini.notes)
    limits = limits._replace(paths=tuple(policy_paths.usable(p, own) for p in limits.paths),
                             hidden=tuple(policy_paths.usable(p, own) for p in limits.hidden))
    with changing(home, name, _now(now)) as (data, entries):
        for key, values in zip(PROTECTED, limits):
            for value in values:
                if value not in data.get(key, []):
                    data.setdefault(key, []).append(value)
                    entries.append(("protect", "manager", value, why, ""))
    return {key: data.get(key, []) for key in PROTECTED}


def record(root: Path, folder: str, id: str):
    if not isinstance(id, str) or not RECORD_ID.fullmatch(id):
        raise ValueError("not a permission record id")
    return _object(root / folder / (id + ".json"), None)


def save_record(root: Path, folder: str, data: dict) -> None:
    path = root / folder / (data["id"] + ".json")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as out:
        temp = Path(out.name)
        try:
            json.dump(data, out, ensure_ascii=False)
            out.flush()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


SESSION_ENDED = "The Pi session that asked for this call has ended."


def same_request_session(root: Path, denial: dict) -> bool:
    """Check that the terminal still carries the Pi conversation that made the call."""
    return bool(denial["session"] and hub.read_session(root, denial["agent"]) == denial["session"])


def retire_request(home: Path, root: Path, request: dict, denial: dict, now: dt.datetime) -> None:
    """Close the request under its lock when the requesting session has ended."""
    if request["reviewer_role"] == attention.OWNER:
        item = attention.item_id(denial["initiative"], attention.POLICY_PREFIX + request["id"])
        attention.withdraw(attention.queue_dir(home), item, SESSION_ENDED, now)
    request.update(state="expired", decided_by="hub", decided=now.timestamp(), note=SESSION_ENDED)
    save_record(root, "requests", request)


def reply_to_request(spool: hub.Spool, denial: dict, request: str, text: str) -> None:
    """Queue an outcome tied to the Pi session, including for delivery after a restart."""
    if same_request_session(spool.root, denial):
        who = denial["agent"]
        message = hub.message(hub.Agent("hub", "hub"), who, text, "permission", request)
        spool.put(who, {**message, "permission_session": denial["session"]})


def record_denial(root: Path, home: Path, name: str, role: str, call: dict, result: dict, *, cwd: Path,
                  user_home: Path, servers: tuple, agent: str, session: str) -> None:
    save_record(root, "denials", dict(id=result["denial"], home=str(home.resolve()), initiative=name,
                                    role=role, agent=agent, session=session, call=call, cwd=str(cwd),
                                    user_home=str(user_home), servers=servers,
                                    when=_now(None).isoformat(), rule=result["rule"],
                                    reason=result["reason"]))


@contextmanager
def request_lock(root: Path):
    folder = root / "requests"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    with _lock(folder):
        yield folder


def grant_request(home: Path, denial: dict, request: str, scope: str, *, reviewer: str, by: str,
                  why: str) -> list:
    """Grant only rules derived from the recorded call, never from the reviewer's wording."""
    name, role, call = denial["initiative"], denial["role"], denial["call"]
    context = denial_context(denial)
    cwd, user_home, servers = context["cwd"], context["user_home"], context["servers"]
    path = _path(home, name)
    if denial["reason"] == PANEL_SECRET:
        raise ValueError(PANEL_SECRET)
    if owner_only(denial) or role == SPECIALIST:
        raise ValueError("only the owner may grant this call (never-list or ask rule)")
    tool = translate(call["tool"], call["input"], servers)
    if not tool.name or tool.server == SERVER:
        raise ValueError("no grantable rule for this tool")
    ini = initiative.load(home, name)
    parts = _call_parts(tool, call["input"], cwd, user_home, ini.notes if role == "initiative-manager" else None)
    launchers = _launchers(ini, cwd, user_home) if tool.name in (*WRITES, "Bash") else set()
    rules = []
    for part in parts:
        if _refused(tool, part, launchers, (home, ini.notes, cwd, ini.folder, *ini.repos))[0]:
            raise ValueError("cannot grant a never-list rule")
        if tool.name == "Bash":
            rule = f"Bash({' '.join(part.command.split())})"
        elif part.paths:
            rule = f"{tool.name}(/{part.paths[-1]})"  # // is an absolute path in a Claude rule.
        else:
            rule = tool.name
        _rule(rule)
        if scope != "once" and "*" in rule:
            raise ValueError("this call contains a wildcard; grant it once or use a literal call")
        rules.append(rule)

    with _lock(path.parent):
        if owner_only(check(home, name, role, call, **context, agent=denial["agent"])):
            raise ValueError("only the owner may grant this call (never-list or ask rule)")
        data, defaults = _local(home, name), _defaults(home)
        ceiling = data.get("im_may_grant", [])
        if reviewer == "initiative-manager" and scope != "once" and tool.name in READS + WRITES:
            # Home-relative authority can cover this session, but not a role-wide absolute grant.
            ceiling = [r for r in ceiling if (pattern := _rule(r)[1]) is None or pattern.startswith("//") or
                       (scope == "task" and pattern.removeprefix("/").startswith("~/"))]
        for part in parts:
            if any(_matches(r, tool, part, cwd, user_home, "deny", servers)
                   for r in _rules(data, role, "deny") + _rules(defaults, role, "deny")):
                raise ValueError("a deny rule would still block this call")
            if reviewer == "initiative-manager" and not any(
                    _matches(r, tool, part, cwd, user_home, "allow", servers) for r in ceiling):
                raise ValueError("this rule is outside im_may_grant")
        grants = data.setdefault("grants", [])
        rules = list(dict.fromkeys(rules))
        records = [dict(rule=rule, role=role, agent="", until="", by=by, why=why, request=request) for rule in rules]
        if scope != "always":
            for g in records:
                g.update(agent=denial["agent"], session=denial["session"])
                if scope == "once":
                    g["call"] = call_key(cwd, call)
        fresh = [g for g in records if g not in grants]
        if fresh:
            grants.extend(fresh)
            _write(path, data, [("grant", by, f"{role} {g['agent']} {g['rule']} ({request})", why, scope)
                                for g in fresh], _now(None))
        return rules


def revoke(home: Path, name: str, role: str, rule: str, *, why: str, agent: str = "", now=None) -> int:
    _rule(rule)
    if role not in ROLES or not why.strip():
        raise ValueError("revoke needs a role and a reason")
    path = _path(home, name)
    with _lock(path.parent):
        data = _local(home, name)
        records = data.get("grants", [])
        removed = [g for g in records if (g["role"], g["rule"], g["agent"]) == (role, rule, agent)]
        if removed:
            data["grants"] = [g for g in records if g not in removed]
            _write(path, data, [("revoke", "manager", f"{role} {agent} {rule}", why, g["until"])
                                for g in removed], _now(now))
    return len(removed)


def expire(home: Path, name: str = "", *, now=None) -> int:
    now = _now(now)
    count = 0
    names = [name] if name else sorted(p.stem for p in (home / "policies").glob("*.json") if p.stem != "defaults")
    for name in names:
        path = _path(home, name)
        with _lock(path.parent):
            data = _local(home, name)
            records = data.get("grants", [])
            removed = [g for g in records if not _active(g, now)]
            if removed:
                data["grants"] = [g for g in records if g not in removed]
                _write(path, data, [("expire", "manager", f"{g['role']} {g['agent']} {g['rule']}",
                                     "grant reached its expiry", g["until"]) for g in removed], now)
                count += len(removed)
    return count


# Keep verbs, never shell arguments. In particular, npm run does not keep the script name.
PREFIX = {
    "git": {"add", "branch", "commit", "diff", "fetch", "log", "show", "status"},
    "npm": {"run", "test", "build", "lint"}, "pnpm": {"run", "test", "build", "lint"},
    "yarn": {"run", "test", "build", "lint"}, "bun": {"run", "test", "build", "lint"},
    "cargo": {"build", "check", "clippy", "fmt", "test"}, "go": {"build", "fmt", "test", "vet"},
    "make": {"build", "check", "lint", "test"}, "uv": {"run"},
}
SIMPLE = {"pytest", "ruff", "eslint", "prettier", "find", "pwd"} | SHELL_READS
SEED_OMIT = {"push", "merge", "deploy", "delete"}


def _seed_rules(tool: Tool, args: dict, cwd: Path, user_home: Path, launchers: set, role: str):
    """Yield (rule, omission); an omission is a category, never text from the log."""
    if not tool.name:
        yield "", "unsupported tool"
        return
    try:
        parts = _call_parts(tool, args, cwd, user_home)
    except ValueError:
        yield "", "unrecognised call"
        return
    for part in parts:
        words = part.words
        family = _family(words) if words else _mcp_family(tool.method)
        if family in SEED_OMIT:
            yield "", family
        elif _refused(tool, part, launchers)[0]:
            yield "", "never-list"
        elif role == "initiative-manager" and words[:2] in (("git", "add"), ("git", "commit")):
            continue  # The defaults already cover these, with paths checked.
        elif words:
            prefix = words[0]
            if len(words) > 1 and words[1] in PREFIX.get(prefix, ()):
                yield f"Bash({prefix} {words[1]} *)", ""
            elif words[:2] in (("gh", "pr"), ("gh", "issue")) and words[2:3] in (
                    ("create",), ("list",), ("view",), ("checks",)):
                yield f"Bash(gh {words[1]} {words[2]} *)", ""
            elif prefix in SIMPLE or (prefix not in PREFIX and prefix != "gh" and
                                      re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.+-]*", prefix) and
                                      attention.bash_matches(f"{prefix} *", part.command)):
                yield f"Bash({prefix} *)", ""
            else:
                yield "", "unrecognised command prefix"
        elif tool.name in WRITES:
            path = part.paths[-1]
            if not _inside(path, cwd.resolve()) or path == cwd.resolve():
                yield "", "write outside the folder"
                continue
            rel = path.relative_to(cwd.resolve())
            if len(rel.parts) == 1:
                yield f"{tool.name}(./*)", ""  # No top-level filename ever goes into a seed.
            elif re.fullmatch(r"[A-Za-z0-9_.-]+", rel.parts[0]):
                yield f"{tool.name}(./{rel.parts[0]}/**)", ""
            else:
                yield "", "unrecognised folder"
        elif tool.name in READS:
            yield f"{tool.name}(./**)", ""
        else:
            yield tool.name, ""


def _seed_role(folder: Path, ini) -> str:
    # Claude Code logs do not identify COS roles. A distinct initiative manager home does.
    notes = ini.notes.resolve()
    return "initiative-manager" if notes != ini.folder.resolve() and _inside(folder, notes) else "agent"


def _seed_history(ini, roots: set, user_home: Path, cutoff: float, launchers: set):
    projects = (user_home / ".claude" / "projects").resolve()
    slugs = {re.sub(r"[^A-Za-z0-9]", "-", str(root)) for root in roots}
    for project in sorted(projects.glob("*")):
        if not any(project.name == slug or project.name.startswith(slug + "-") for slug in slugs):
            continue
        if not _inside(project.resolve(), projects):
            continue
        for log in sorted([*project.glob("*.jsonl"), *project.glob("*/subagents/*.jsonl")]):
            if not _inside(log.resolve(), projects) or not log.is_file():
                continue
            mtime = log.stat().st_mtime
            if mtime < cutoff:
                continue
            pending = {}  # Keep proposed rules, not tool inputs, until the matching result arrives.
            with log.open(encoding="utf-8") as stream:
                for line in stream:
                    try:
                        row = json.loads(line)
                        if not isinstance(row, dict) or row.get("type") not in ("assistant", "user"):
                            continue
                        blocks = row["message"]["content"]
                        if not isinstance(blocks, list):
                            continue
                        if row["type"] == "user":
                            for block in blocks:
                                if (isinstance(block, dict) and block.get("type") == "tool_result" and
                                        isinstance(block.get("tool_use_id"), str)):
                                    result = pending.pop(block["tool_use_id"], None)
                                    if result is None:
                                        continue
                                    role, tool, rules = result
                                    content = block.get("content")
                                    if not block.get("is_error") or (tool.name == "Bash" and isinstance(content, str)
                                            and re.match(r"Exit code [1-9][0-9]*(?:\r?\n|$)", content)):
                                        yield role, rules
                            continue
                        stamp = row.get("timestamp")
                        if stamp and _time(stamp) < cutoff:
                            continue
                        folder = Path(row["cwd"])
                        if not folder.is_absolute():
                            continue
                        folder = folder.resolve()
                        if not any(_inside(folder, root) for root in roots):
                            continue
                    except (ValueError, KeyError, TypeError, AttributeError):
                        continue
                    role = _seed_role(folder, ini)
                    for block in blocks:
                        if (isinstance(block, dict) and block.get("type") == "tool_use" and
                                isinstance(block.get("id"), str) and isinstance(block.get("name"), str) and
                                isinstance(block.get("input"), dict)):
                            tool = _history_tool(block["name"])
                            pending[block["id"]] = role, tool, list(_seed_rules(
                                tool, block["input"], folder, user_home, launchers, role))


def seed(home: Path, name: str, *, user_home: Path, days: int = 14, write: bool = False, now=None) -> dict:
    path = _path(home, name)
    if days < 1:
        raise ValueError("days must be positive")
    ini = initiative.load(home, name)
    if not ini.path.is_file():
        raise ValueError("seed needs the initiative's initiative.toml")
    if not ini.folder.is_dir():
        raise ValueError("seed needs the initiative's folder")
    now = _now(now)
    agent_folders = [part.folder for part in ini.parts.values() if part.kind == "agent"]
    roots = {p.resolve() for p in (ini.notes, ini.folder, *ini.repos, *agent_folders)}
    launchers = _launchers(ini, ini.folder, user_home)
    counts = {role: Counter() for role in ("agent", "initiative-manager")}
    omitted = Counter()
    for role, rules in _seed_history(ini, roots, user_home, now.timestamp() - days * 86400, launchers):
        for rule, omission in rules:
            if omission:
                omitted[omission] += 1
            else:
                counts[role][rule] += 1
    for folder in sorted(roots):
        settings = _object(folder / ".claude" / "settings.json", {})
        permissions = settings.get("permissions", {})
        allow = permissions.get("allow", []) if isinstance(permissions, dict) else []
        if not isinstance(allow, list):
            raise ValueError("settings.json permissions.allow must be a list")
        for rule in allow:
            try:
                tool, pattern = _rule(rule)
                if tool == "Bash" and (not pattern or not pattern.endswith((" *", ":*")) or any(
                        _family(tuple(words)) in SEED_OMIT for _, words in split(pattern))):
                    omitted["risky settings rule"] += 1
                    continue
                if _mcp_family(_history_tool(tool).method) in SEED_OMIT:
                    omitted["risky settings rule"] += 1
                    continue
                _check_grant(rule, folder, user_home, launchers)
            except ValueError:
                omitted["risky or unsupported settings rule"] += 1
                continue
            role = _seed_role(folder, ini)
            counts[role].setdefault(rule, 0)  # Already approved; zero means it was not seen in history.
    if write and any(counts.values()):
        with _lock(path.parent):
            data = _local(home, name)
            entries = []
            for role, rules in counts.items():
                if not rules:
                    continue
                allow = data.setdefault(role, {}).setdefault("allow", [])
                for rule in sorted(rules):
                    if rule not in allow:
                        allow.append(rule)
                        entries.append(("seed", "manager", f"{role} {rule}", "starting policy from Claude Code", ""))
            if entries:
                _write(path, data, entries, now)
    return {"proposed": {role: dict(sorted(rules.items())) for role, rules in counts.items()},
            "omitted": dict(sorted(omitted.items()))}
