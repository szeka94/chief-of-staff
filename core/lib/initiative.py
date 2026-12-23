"""An initiative's `initiative.toml`: its parts, its profiles, and what is wrong with them.

The file lives in the initiative's notes folder, `initiatives/<i>/initiative.toml`, beside its
charter. docs/design/cos-cli.md has the schema; in short:

    folder   = "~/src/shop"            # its own folder (default: the notes folder)
    repos    = ["~/src/shop-api"]      # repositories outside it whose worktrees are its too
    space    = "shop"                  # its Herdr space (default: the initiative's name)
    space_by = "services"              # the part whose command builds that space (default: cos does)
    launcher = "claude-shop --local"   # how its agents start; a part may override
    env      = { SHOP_ENV = "local" }  # for every part; a part's env is merged over it

    [parts.services]                   # a command part: `run` (+ `up`, `stop`, `wait`)
    [parts.agent]                      # an agent part: no `run` (`launcher`, `prompt`|`task`, `mcp`,
                                       # `resume = false` when its launcher refuses --resume,
                                       # `off = true` to keep it from starting: cos run, restart
                                       # and every fleet start leave it alone)
    [profiles]                         # name = [parts]; `default` is used when no word is given
    [mcp.<name>]                       # a server an agent part names in `mcp`, as in .mcp.json
    [board]                            # its board's connector tools and project (core/lib/board.py)
    worker_servers = ["docs"]          # a Claude worker opened through the hub gets the tool servers its
                                       # launcher names, the hub, and these [mcp.<name>] ones; never the
                                       # user's own or claude.ai's. [] is none more; without the line, all

`load()` reads it and never raises on a mistake in it: every problem lands in
`Initiative.problems`, which `cos check` prints and `cos run`/`cos stop` refuse on. A key that only
a newer release than the running hub knows is skipped (core/lib/initiative_keys.py).

Python 3.9+, standard library only.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import typing
from collections.abc import Callable, Iterable
from importlib import import_module
from pathlib import Path
from typing import Dict, List, Optional

import board as board_lib
import harness
import initiative_keys
import instance
import toml_lite

if typing.TYPE_CHECKING:
    from loops import Loop

FILE = "initiative.toml"
MANAGER = "manager"            # the one fixed part name: the initiative manager, always tab 1
DEFAULT = "default"            # the profile `run` and `stop` use with no words
WAIT = 60                      # default seconds `up` may take after `run`
NAME = re.compile(r"[A-Za-z0-9_-]+")
WORKER_SERVERS = re.compile(r"workers?[_-]?servers?")
COMMAND_KEYS, AGENT_KEYS, TOP_KEYS = (initiative_keys.KEYS[table] for table in ("command", "agent", "top"))


def _path(value: str, base: Path) -> Path:
    p = Path(os.path.expanduser(value))
    return p if p.is_absolute() else (base / p)


class Part:
    def __init__(self, name: str) -> None:
        self.name = name
        self.kind = "agent"                 # command | agent
        self.run = self.up = self.stop = ""
        self.health = self.logs = ""         # read-only checks the hub's status runs on request
        self.worker_logs = False            # a Codex worker may read what `logs` prints (hubtools/app_logs.py)
        self.wait = WAIT
        self.launcher = ""
        self.harness = self.model = None
        self.prompt: Optional[Path] = None
        self.task = ""
        self.ticket = ""                    # a Codex worker's own, e.g. SHOP-12 (own_ticket.py)
        self.mcp: List[str] = []
        self.tab = name
        self.folder: Path = Path()
        self.env: Dict[str, str] = {}
        self.needs: List[str] = []
        self.resume = True                  # its launcher takes --resume (cos restart)
        self.off = False                    # the owner keeps it from starting (cos run, restart, fleets)

    @property
    def in_tab(self) -> bool:
        """Runs in a tab of its own (agents, and commands with no `up`): the tab is the process."""
        return not (self.kind == "command" and self.up)

    def first_message(self) -> str:
        if self.prompt is not None:
            return f"Read {self.prompt} and follow it."
        return self.task


class Initiative:
    def __init__(self, name: str, notes: Path) -> None:
        self.name, self.notes = name, notes
        self.path = notes / FILE
        self.folder: Path = notes
        self.repos: List[Path] = []         # more folders whose agents (and worktrees) are its own
        self.space = name
        self.space_by = ""                  # a part whose command builds the space; cos never makes it
        self.launcher = ""
        self.harness = self.model = None
        self.env: Dict[str, str] = {}
        self.parts: Dict[str, Part] = {}
        self.profiles: Dict[str, List[str]] = {}
        self.mcp: Dict[str, dict] = {}
        self.loops: dict[str, Loop] = {}
        self.view_table: dict[str, object] = {}   # its [view] section as written (core/lib/views/ reads it)
        self.board: board_lib.Board | None = None   # its [board], when it declares one
        self.worker_servers: list[str] | None = None   # None: a worker loads whatever Claude Code finds
        self.problems: List[str] = []
        self.skipped: list[str] = []        # keys only a newer release than this process knows

    def skip(self, table: str, raw: Iterable[str], at: str = "") -> list[str]:
        """Note the keys of a table that this process is too old for; they are not a mistake."""
        found = initiative_keys.skipped(table, raw)
        self.skipped += [f"{at}{key}" for key in found]
        return found

    def problem(self, text: str) -> None:
        self.problems.append(text)

    def worker_args(self) -> list[str]:
        """What keeps a Claude worker to its own tool servers; nothing unless `worker_servers` is set."""
        if self.worker_servers is None:
            return []
        servers = {name: self.mcp[name] for name in self.worker_servers}
        named = ["--mcp-config=" + json.dumps({"mcpServers": servers}, separators=(",", ":"))] if servers else []
        return ["--strict-mcp-config", *named]

    # --- words -> parts ---------------------------------------------------------------------

    def words(self, words: List[str]) -> List[str]:
        """The parts the words name, in order, without duplicates; raises ValueError on an unknown
        word. No words is the default profile."""
        if not words:
            if DEFAULT not in self.profiles:
                raise ValueError(f"{self.name} has no default profile: name the parts or a profile "
                                 f"({self.vocabulary()})")
            words = [DEFAULT]
        out: List[str] = []
        for word in words:
            if word in self.profiles:
                names = self.profiles[word]
            elif word in self.parts:
                names = [word]
            else:
                raise ValueError(f"{self.name} has no part or profile {word!r} ({self.vocabulary()})")
            out += [n for n in names if n not in out]
        return out

    def with_needs(self, names: List[str]) -> List[str]:
        """The parts and everything they need, each after what it needs."""
        out: List[str] = []

        def visit(name: str) -> None:
            if name in out:
                return
            for need in self.parts[name].needs:
                visit(need)
            out.append(name)

        for name in names:
            visit(name)
        return out

    def needers(self, name: str) -> List[str]:
        """Every part that needs `name`, directly or through another."""
        return [p for p in self.parts if p != name and name in self.with_needs([p])[:-1]]

    def vocabulary(self) -> str:
        parts = ", ".join(self.parts) or "none"
        profiles = ", ".join(self.profiles) or "none"
        return f"parts: {parts}; profiles: {profiles}"


def notes_folder(home: Path, name: str) -> Path:
    return home / "initiatives" / name


def names(home: Path) -> List[str]:
    """The initiatives that have an initiative.toml."""
    return sorted(p.parent.name for p in (home / "initiatives").glob(f"*/{FILE}"))


def _strings(value, what: str, ini: Initiative) -> List[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        ini.problem(f"{what} must be a list of names, like [\"a\", \"b\"]")
        return []
    return list(value)


def _env(value, what: str, ini: Initiative) -> Dict[str, str]:
    if not isinstance(value, dict):
        ini.problem(f"{what} must be a table, like {{ KEY = \"value\" }}")
        return {}
    out = {}
    for k, v in value.items():
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k) or not isinstance(v, str):
            ini.problem(f"{what}: {k} must be a variable name set to a string")
            continue
        out[k] = v
    return out


def _string(raw: dict, key: str, what: str, ini: Initiative) -> str:
    value = raw.get(key, "")
    if not isinstance(value, str):
        ini.problem(f"{what}.{key} must be a string")
        return ""
    return value.strip()


def _looks(part: Part, raw: object, ini: Initiative) -> Part:
    """A command part's read-only health and logs commands (validated with the other keys)."""
    if part.kind == "command" and isinstance(raw, dict):
        part.health, part.logs = (_string(raw, k, f"parts.{part.name}", ini) for k in ("health", "logs"))
        part.worker_logs = _flag(raw, "worker_logs", f"parts.{part.name}", ini, "true: a Codex worker may read its "
                                 "logs; only for the local stack", default=False)
        if part.worker_logs and not part.logs:
            ini.problem(f"parts.{part.name}.worker_logs needs a logs command")
    return part


def _check_keys(part: Part, raw: dict[str, object], what: str, ini: Initiative) -> None:
    allowed = COMMAND_KEYS if part.kind == "command" else AGENT_KEYS
    newer = ini.skip(part.kind, raw, f"{what}.")
    for key in raw:
        if key not in allowed and key not in newer:
            other = "an agent part's" if part.kind == "command" else "a command part's (it has no run)"
            known = key in COMMAND_KEYS + AGENT_KEYS
            ini.problem(f"{what}.{key}: " + (f"{key} is {other} key" if known else "unknown key"))


def _part(name: str, raw, ini: Initiative) -> Part:
    part = Part(name)
    what = f"parts.{name}"
    if isinstance(raw, str):
        raw = {"run": raw}
    if not isinstance(raw, dict):
        ini.problem(f"{what} must be a command (a string) or a table")
        return part
    part.kind = "command" if "run" in raw else "agent"
    _check_keys(part, raw, what, ini)
    part.folder = _path(_string(raw, "folder", what, ini), ini.folder) if raw.get("folder") else ini.folder
    part.env = {**ini.env, **_env(raw.get("env", {}), f"{what}.env", ini)}
    part.needs = _strings(raw.get("needs", []), f"{what}.needs", ini)
    tab = _string(raw, "tab", what, ini)
    part.tab = tab or name
    if part.kind == "command":
        part.run, part.up, part.stop = (_string(raw, k, what, ini) for k in ("run", "up", "stop"))
        if not part.run:
            ini.problem(f"{what}.run is empty")
        if not part.up:
            if part.stop:
                ini.problem(f"{what}.stop needs an up check: without one the part runs in a tab, "
                            "and stop closes the tab")
            if "wait" in raw:
                ini.problem(f"{what}.wait needs an up check")
            if tab == "" and "tab" in raw:
                ini.problem(f"{what}.tab is empty")
        elif "tab" in raw:
            ini.problem(f"{what}.tab: a part with an up check runs no tab of its own")
        wait = raw.get("wait", WAIT)
        if isinstance(wait, bool) or not isinstance(wait, int) or wait <= 0:
            ini.problem(f"{what}.wait must be a positive number of seconds")
        else:
            part.wait = wait
        return part
    part.harness, part.model = raw.get("harness"), raw.get("model")
    part.launcher = _string(raw, "launcher", what, ini) or ini.launcher
    if not part.launcher:
        ini.problem(f"{what} has no launcher (and there is no top-level launcher): "
                    "cos never starts a bare agent")
    else:
        try:
            argv = shlex.split(part.launcher)
        except ValueError as exc:
            ini.problem(f"{what}.launcher: {exc}")
            argv = []
        search = part.env.get("PATH") or os.environ.get("PATH", "")
        search = os.pathsep.join([os.path.expanduser("~/.local/bin"), search])   # as herdr.clean_env
        if argv and not shutil.which(argv[0], path=search) and not _stand_in(argv[0], ini, part):
            ini.problem(f"{what}.launcher: {argv[0]} is not on PATH")
    if raw.get("prompt") and raw.get("task"):
        ini.problem(f"{what}: prompt and task are both set; keep one")
    if raw.get("prompt"):
        part.prompt = _path(_string(raw, "prompt", what, ini), ini.notes)
        if not part.prompt.is_file():
            ini.problem(f"{what}.prompt: no file {part.prompt}")
    part.task = _string(raw, "task", what, ini)
    part.mcp = _strings(raw.get("mcp", []), f"{what}.mcp", ini)
    part.resume = _flag(raw, "resume", what, ini, "false: its launcher refuses --resume, so cos restart "
                        "starts it afresh", default=True)
    part.off = _flag(raw, "off", what, ini, "true: cos run, cos restart and fleet starts leave it off",
                     default=False)
    return part


def _flag(raw: dict, key: str, what: str, ini: Initiative, meaning: str, *, default: bool) -> bool:
    """A true/false key of a part; a problem, and the default, for anything else."""
    value = raw.get(key, default)
    if isinstance(value, bool):
        return value
    ini.problem(f"{what}.{key} must be true or false ({meaning})")
    return default


def _stand_in(launcher: str, ini: Initiative, part: Part) -> bool:
    if launcher != "claude":
        return False
    try:
        return harness.resolve(instance.load(ini.notes.parents[1]), ini, part).name == "pi"
    except (OSError, ValueError):
        return False  # cos check reports the setting itself


def _dot_mcp(folder: Path) -> Dict[str, dict]:
    try:
        servers = json.loads((folder / ".mcp.json").read_text(encoding="utf-8")).get("mcpServers", {})
    except (OSError, ValueError, AttributeError):
        return {}
    return servers if isinstance(servers, dict) else {}


def load(home: Path, name: str, *, add_parts: Callable[[Initiative], None] | None = None) -> Initiative:
    """The initiative as its file says; every mistake in `problems`. A missing file is a problem."""
    ini = Initiative(name, notes_folder(home, name))
    if not NAME.fullmatch(name):
        ini.problem(f"{name!r} is not an initiative name (its folder under initiatives/)")
        return ini
    if not ini.path.is_file():
        ini.problem(f"no {ini.path} (cos new {name} makes one)")
        return ini
    try:
        raw = toml_lite.loads(ini.path.read_text(encoding="utf-8"))
    except ValueError as exc:
        ini.problem(f"{ini.path}: {exc}")
        return ini
    _check_top(raw, ini)
    if raw.get("folder"):
        ini.folder = _path(_string(raw, "folder", "", ini), ini.notes)
    if not ini.folder.is_dir():
        ini.problem(f"folder: {ini.folder} is not a folder")
    for repo in _strings(raw.get("repos", []), "repos", ini):
        path = _path(repo.strip(), ini.notes)
        if not repo.strip() or not path.is_dir():
            ini.problem(f"repos: {path if repo.strip() else repr(repo)} is not a folder")
            continue
        ini.repos.append(path)
    ini.space = _string(raw, "space", "", ini) or name
    ini.space_by = _string(raw, "space_by", "", ini)
    ini.launcher = _string(raw, "launcher", "", ini)
    ini.harness, ini.model = raw.get("harness"), raw.get("model")
    ini.env = _env(raw.get("env", {}), "env", ini)

    mcp = raw.get("mcp", {})
    if not isinstance(mcp, dict) or not all(isinstance(v, dict) for v in mcp.values()):
        ini.problem("mcp: each server is a table, [mcp.<name>], shaped like an .mcp.json entry")
    else:
        ini.mcp = dict(mcp)

    _read_layout(raw, ini, add_parts)
    _check_parts(ini)
    if "view" in raw:
        ini.view_table = {"view": raw["view"]}
    _read_board(raw, ini)
    _read_worker_servers(raw, ini)
    return ini


def _read_board(raw: dict[str, object], ini: Initiative) -> None:
    if "board" in raw:
        ini.board, problems = board_lib.parse(raw["board"])
        ini.problems.extend(problems)
        if isinstance(raw["board"], dict):
            ini.skip("board", raw["board"], "board.")


def _misplaced(value: object, at: str) -> list[str]:
    """Where `worker_servers`, or a slip of it, stands below the top: TOML gives a line to the [table] above it."""
    if isinstance(value, list):
        return [found for row in value for found in _misplaced(row, at)]
    if not isinstance(value, dict):
        return []
    below = [found for key, row in value.items() for found in _misplaced(row, f"{at}.{key}" if at else str(key))]
    return below + [f"{key} is in [{at}]" for key in value if at and WORKER_SERVERS.fullmatch(str(key))]


def _read_worker_servers(raw: dict[str, object], ini: Initiative) -> None:
    for found in _misplaced(raw, ""):
        ini.problem(f"{found}, where it does nothing: put worker_servers above the first [table]")
    if "worker_servers" not in raw:
        return
    names = _strings(raw["worker_servers"], "worker_servers", ini)
    for name in names:
        if name not in ini.mcp:
            ini.problem(f"worker_servers: no server {name!r} (define it in [mcp.{name}])")
    if ini.board and any(tool.startswith("mcp__claude_ai_") for tool in ini.board.tools):
        ini.problem("worker_servers: its workers would lose the board, which is a claude.ai connector in [board]; "
                    "let the launcher load a server for it first")
    ini.worker_servers = [name for name in names if name in ini.mcp]


def _read_layout(raw: dict[str, object], ini: Initiative, add_parts: Callable[[Initiative], None] | None) -> None:
    parts = raw.get("parts", {})
    if not isinstance(parts, dict):
        ini.problem("parts must be a table")
        parts = {}
    _load_parts(parts, ini, add_parts)

    profiles = raw.get("profiles", {})
    if not isinstance(profiles, dict):
        ini.problem("profiles must be a table")
        profiles = {}
    for prof, members in profiles.items():
        members = _strings(members, f"profiles.{prof}", ini)
        if prof in ini.parts:
            ini.problem(f"profiles.{prof}: a part has that name too; a word must mean one thing")
        if not members:
            ini.problem(f"profiles.{prof} is empty")
        for m in members:
            if m not in ini.parts:
                ini.problem(f"profiles.{prof}: no part {m!r}")
        ini.profiles[prof] = [m for m in members if m in ini.parts]


def _load_parts(parts: dict[str, object], ini: Initiative, add_parts: Callable[[Initiative], None] | None) -> None:
    for pname, praw in parts.items():
        if not NAME.fullmatch(pname):
            ini.problem(f"parts.{pname}: use letters, digits, - and _")
            continue
        ini.parts[pname] = _looks(_part(pname, praw, ini), praw, ini)

    if add_parts is not None:
        add_parts(ini)
    if not parts and not ini.parts:
        ini.problem("no parts yet: add one under [parts]")


def _check_top(raw: dict[str, object], ini: Initiative) -> None:
    newer = ini.skip("top", raw)
    for key in raw:
        if key not in TOP_KEYS and key not in newer:
            known = [name for name in TOP_KEYS if name != initiative_keys.LOOPS or name in raw]
            ini.problem(f"{key}: unknown key (known: {', '.join(known)})")
    if "loops" in raw:
        ini.loops, problems = import_module("loops").parse(raw["loops"])
        ini.problems.extend(problems)


def _check_parts(ini: Initiative) -> None:
    tabs: Dict[str, str] = {}
    for part in ini.parts.values():
        for need in part.needs:
            if need not in ini.parts:
                ini.problem(f"parts.{part.name}.needs: no part {need!r}")
        if part.in_tab:
            if part.tab in tabs:
                ini.problem(f"parts.{part.name}: tab {part.tab!r} is parts.{tabs[part.tab]}'s too")
            tabs[part.tab] = part.name
        if part.kind == "agent":
            known = _dot_mcp(part.folder)
            for server in part.mcp:
                if server not in ini.mcp and server not in known:
                    ini.problem(f"parts.{part.name}.mcp: unknown server {server!r} (define it in "
                                f"[mcp.{server}], or in {part.folder}/.mcp.json)")
    if ini.space_by:
        maker = ini.parts.get(ini.space_by)
        if maker is None:
            ini.problem(f"space_by: no part {ini.space_by!r}")
        elif maker.in_tab:
            ini.problem(f"space_by: parts.{ini.space_by} must be a command part with an up check "
                        "(the command that builds the space)")
    for part in ini.parts.values():            # cycles, once every need is known
        part.needs = [n for n in part.needs if n in ini.parts]

    def cycle(path: List[str]) -> Optional[List[str]]:
        for need in ini.parts[path[-1]].needs:
            if need in path:
                return path[path.index(need):] + [need]
            found = cycle(path + [need])
            if found:
                return found
        return None

    for name in ini.parts:
        found = cycle([name])
        if found:
            ini.problem(f"parts.{found[0]}.needs: a cycle ({' → '.join(found)})")
            for p in ini.parts.values():
                p.needs = []               # so nothing loops on it; run refuses on the problem anyway
            break
    manager = ini.parts.get(MANAGER)
    if manager is not None:
        if manager.kind != "agent":
            ini.problem("parts.manager is the initiative manager: an agent part, without run")
        if not _has_initiative_manager(ini.notes, ini.name):
            ini.problem(f"parts.manager: {ini.notes}/manager.toml doesn't say kind = \"initiative\" "
                        "(core/bin/new-initiative-manager.py makes it)")


def _has_initiative_manager(notes: Path, name: str) -> bool:
    try:
        inst = instance.load(notes)
    except (ValueError, OSError):
        return False
    return inst.kind == "initiative" and inst.initiative == name
