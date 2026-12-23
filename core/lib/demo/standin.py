"""Validate a demo launch and attach the play interpreter to a hub connection."""

from __future__ import annotations

import argparse
import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import IO
from uuid import uuid4

import place
from launch_args import CHANNELS, arguments

from .lifecycle import native_gate
from .manifest import read_marker
from .mcp_client import LineReader, LineWriter, McpClient, ToolReply
from .model import PlaySpec, TerminalPlace, name_token, object_data, parse_play, session_id, string, strings
from .play import PlayDeps, PlayRunner, load_or_create_cursor, scoped_path


@dataclass(frozen=True)
class LaunchPlan:
    """One validated invocation and the play selected for its terminal."""

    demo_dir: Path
    home: Path
    place_info: TerminalPlace
    hub_dir: Path
    command: list[str]
    env: dict[str, str]
    session: str
    spec: PlaySpec
    initiative: str
    first: str
    resume: bool
    channels: bool
    print_only: bool
    opened_by: str = ""


@dataclass(frozen=True)
class StandinEnv:
    """Time, terminal and command effects for an attached session."""

    clock: Callable[[], float]
    sleep: Callable[[float], None]
    screen: IO[str]
    runner: Callable[[list[str], Path], ToolReply]
    typed: Callable[[], str | None]
    poll: Callable[[], str] | None = None
    permission: Callable[[dict[str, object]], dict[str, object]] | None = None


@dataclass
class _Options:
    server: dict[str, object]
    env: dict[str, str]
    session: str = ""
    first: str = ""
    resume: bool = False
    channels: bool = False
    print_only: bool = False


def window_env(demo_dir: Path, env: Mapping[str, str]) -> dict[str, str]:
    """Prove the launch is carrying this initialized demo's keyed resources."""
    marker = read_marker(demo_dir)
    if marker is None or marker.directory != demo_dir:
        raise ValueError("COS_DEMO_DIR must name an initialized demo")
    home, os_home = demo_dir / "home", demo_dir / "os-home"
    for path in (home / "manager.toml", os_home, demo_dir / ".herdr"):
        if scoped_path(demo_dir, path) != path:
            raise ValueError("demo place paths must not follow links")
    clean = {k: v for k, v in env.items() if not k.startswith(("HC_", "HERDR_", "CLAUDE", "TMUX", "SSH_"))}
    for key in ("XDG_RUNTIME_DIR", "XDG_STATE_HOME"):
        if clean.get(key) and not Path(clean[key]).is_absolute():
            raise ValueError(f"{key} must be absolute")
    selected = place.load(home, env=clean, user_home=os_home)
    expected = selected.env()
    if selected.key != marker.key or selected.herdr_home != demo_dir / ".herdr":
        raise ValueError("home does not name the demo place")
    if any(env.get(k) != v for k, v in expected.items()) or selected.hub_dir.resolve() != selected.hub_dir:
        raise ValueError("launcher does not carry the demo place")
    return {
        **clean,
        **expected,
        "HOME": str(os_home),
        "MANAGER_HOME": str(home),
        "XDG_CONFIG_HOME": str(os_home / ".config"),
        "XDG_DATA_HOME": str(os_home / ".local/share"),
    }


def _read_json(path: Path) -> dict[str, object]:
    return object_data(json.loads(path.read_text(encoding="utf-8")))


def _config(value: str, demo_dir: Path, folder: Path) -> dict[str, object]:
    return (
        object_data(json.loads(value))
        if value.lstrip().startswith("{")
        else _read_json(scoped_path(demo_dir, folder / value))
    )


def _options(argv: Sequence[str], env: Mapping[str, str], demo_dir: Path, folder: Path) -> _Options:
    result = _Options({}, dict(env))
    for flag, values in arguments(argv):
        if flag == "--mcp-config":
            for value in values:
                servers = object_data(_config(value, demo_dir, folder).get("mcpServers"))
                if "cos" in servers:
                    result.server = object_data(servers["cos"])
        elif flag == "--settings":
            result.env.update(strings(_config(values[0], demo_dir, folder).get("env", {})))
        elif flag in ("--resume", "--session-id"):
            result.session = session_id(values[0])
            result.resume = flag == "--resume"
        elif flag == CHANNELS:
            result.channels = True
        elif flag in ("-p", "--print"):
            result.print_only = True
        elif not flag and not result.first:
            result.first = next((value for value in values if value != "--"), "")
    return result


def _hub_flags(args: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False, exit_on_error=False)
    parser.add_argument("--home")
    parser.add_argument("--agent", action="store_true")
    parser.add_argument("--channel", action="store_true")
    parser.add_argument("--opened-by", default="")
    parser.add_argument("--hub-dir", default="")
    parser.add_argument("--initiative", default="")
    try:
        flags, unknown = parser.parse_known_args(args)
    except argparse.ArgumentError as exc:
        raise ValueError(f"invalid cos server arguments: {exc}") from exc
    if unknown or not flags.home or not Path(flags.home).is_absolute():
        raise ValueError("cos server needs known arguments and an absolute --home")
    return flags


def _hub(options: _Options, demo_dir: Path, root: Path) -> tuple[list[str], argparse.Namespace]:
    server = options.server
    raw_args = server.get("args")
    if server.get("command") != "python3" or server.get("type", "stdio") != "stdio" or not isinstance(raw_args, list):
        raise ValueError("--mcp-config must name the cos stdio server with python3")
    args = [string(arg) for arg in raw_args]
    entry = root / "core" / "bin" / "cos-mcp.py"
    if not args or not Path(args[0]).is_absolute() or Path(args[0]).resolve() != entry:
        raise ValueError("--mcp-config must run this framework's cos-mcp.py")
    flags = _hub_flags(args[1:])
    flags.home = scoped_path(demo_dir / "home", Path(flags.home))
    return ["python3", str(entry), *args[1:]], flags


def _initiative(home: Path, terminal: TerminalPlace) -> str:
    initiative = import_module("initiative")
    known = {name: initiative.load(home, name) for name in initiative.names(home)}
    for name, ini in known.items():
        if ini.space == terminal.space:
            return name_token(name)
    # The demo's configured folders and repos suffice; do not probe git or the machine.
    folders = import_module("hub").Folders({name: [ini.folder, *ini.repos] for name, ini in known.items()})
    return string(folders.holding(terminal.folder))


def _role(flags: argparse.Namespace, opts: _Options, demo_dir: Path, terminal: TerminalPlace) -> tuple[str, str]:
    manager = demo_dir / "home"
    home: Path = flags.home
    if scoped_path(manager, home / "manager.toml") != home / "manager.toml" or not (home / "manager.toml").is_file():
        raise ValueError("cos server must name a demo manager home")
    inst = import_module("instance").load(home)
    if home == manager and inst.kind != "manager":
        raise ValueError("demo manager home must say kind = manager")
    if home != manager and (inst.kind != "initiative" or inst.parent != manager):
        raise ValueError("cos server home does not belong to the demo manager")
    if specialist := opts.env.get("COS_SPECIALIST"):
        ref = opts.env.get("COS_SPECIALIST_HOME") or flags.initiative or _initiative(manager, terminal)
        ref = name_token(ref or ("owner" if terminal.space == "👑 manager" else ""))
        return f"specialist.{ref}.{name_token(specialist)}", "" if ref == "owner" else ref
    if flags.agent:
        name = flags.initiative or opts.env.get("COS_INITIATIVE") or _initiative(manager, terminal)
        return f"agent.{name_token(name)}.{name_token(terminal.tab)}", name
    if inst.kind == "initiative":
        name = name_token(inst.initiative)
        return f"im.{name}", name
    return "manager", ""


def _play(root: Path, role: str) -> PlaySpec:
    folder = root / "core" / "demo" / "plays"
    path = folder / f"{role}.json"
    spec = parse_play(_read_json(path if path.is_file() else folder / "sample.json"))
    if spec.role != role:
        raise ValueError(f"no play for {role}")
    return spec


def _server_env(clean: dict[str, str], opts: _Options, terminal: TerminalPlace, home: Path) -> dict[str, str]:
    exported = strings(opts.server.get("env", {}))
    if exported.get("COS_HUB_DIR", clean["COS_HUB_DIR"]) != clean["COS_HUB_DIR"]:
        raise ValueError("cos server hub path differs from the demo place")
    env = {**clean, "HC_TERMINAL_ID": terminal.terminal, "MANAGER_HOME": str(home)}
    env.pop("COS_HARNESS", None)
    if opts.env.get("COS_HUB_SIGNALS") == "1":
        env["COS_HUB_SIGNALS"] = "1"
    return env


def parse_launch(
    argv: Sequence[str],
    env: Mapping[str, str],
    demo_dir: Path,
    root: Path,
    *,
    place_info: TerminalPlace | None = None,
) -> LaunchPlan:
    """Check the launcher options, cos command and terminal-scoped identity."""
    clean = window_env(demo_dir, env)
    if place_info is None or not place_info.terminal or place_info.terminal != env.get("HC_TERMINAL_ID"):
        raise ValueError("no demo terminal metadata for HC_TERMINAL_ID")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", place_info.terminal):
        raise ValueError("invalid demo terminal id")
    folder = scoped_path(demo_dir, place_info.folder)
    place_info = TerminalPlace(place_info.terminal, place_info.space, place_info.tab, folder)
    opts = _options(argv, env, demo_dir, folder)
    command, flags = _hub(opts, demo_dir, root)
    role, name = _role(flags, opts, demo_dir, place_info)
    spec = _play(root, role)
    session = opts.session or str(uuid4())
    child_env = _server_env(clean, opts, place_info, flags.home)
    if spec.bridge == "pi":
        child_env["COS_HARNESS"] = "pi"
    else:
        child_env["CLAUDE_CODE_SESSION_ID"] = session
    return LaunchPlan(
        demo_dir,
        flags.home,
        place_info,
        Path(clean["COS_HUB_DIR"]),
        command,
        child_env,
        session,
        spec,
        name,
        opts.first,
        opts.resume,
        opts.channels,
        opts.print_only,
        string(flags.opened_by),
    )


def _record(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as out:
        out.write(text)


def prepare_bridge(plan: LaunchPlan) -> None:
    """Write the session marker expected by the real hub before it registers."""
    if plan.spec.bridge == "pi":
        path = scoped_path(plan.hub_dir, Path("sessions") / plan.place_info.terminal)
        _bridge_id(path, plan.session)
        return
    key = re.sub(r"[^a-zA-Z0-9-]", "-", str(plan.place_info.folder))
    path = scoped_path(plan.demo_dir, Path("os-home/.claude/projects") / key / f"{plan.session}.jsonl")
    if not path.exists():
        _record(
            path,
            json.dumps(
                {
                    "type": "user",
                    "sessionId": plan.session,
                    "cwd": str(plan.place_info.folder),
                    "message": {"role": "user", "content": plan.first},
                },
                ensure_ascii=False,
            )
            + "\n",
        )


def _bridge_id(path: Path, session: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as temp:
        draft = Path(temp) / path.name
        draft.write_text(session + "\n", encoding="utf-8")
        draft.replace(path)


def _gate(plan: LaunchPlan, call: dict[str, object], clock: Callable[[], float]) -> dict[str, object]:
    home, cwd = plan.demo_dir / "home", plan.place_info.folder
    role = "initiative-manager" if plan.spec.role.startswith("im.") else "agent"
    os_home = plan.demo_dir / "os-home"
    policy = import_module("policy")
    result: dict[str, object] = policy.check(
        home,
        plan.initiative,
        role,
        call,
        cwd=cwd,
        user_home=os_home,
        agent=plan.place_info.terminal,
        session=plan.session,
        now=datetime.fromtimestamp(clock(), tz=timezone.utc),
        panel_token_path=plan.demo_dir / ".herdr" / "cos-panel-token",
    )
    if result.get("decision") == "deny":
        policy.record_denial(
            plan.hub_dir,
            home,
            plan.initiative,
            role,
            call,
            result,
            cwd=cwd,
            user_home=os_home,
            servers=(),
            agent=plan.place_info.terminal,
            session=plan.session,
        )
    return result


def _banner(plan: LaunchPlan, screen: IO[str]) -> None:
    title = f"scripted stand-in · no model · {plan.spec.role}"
    screen.write(f"{title}\n\x1b]0;{title}\x07")
    if plan.channels:
        screen.write(string(import_module("herdr").CHANNELS_WARNING) + "\n")
    if plan.resume:
        screen.write(f"resumed {plan.session}\n")
    screen.flush()


def _drive(plan: LaunchPlan, play: PlayRunner, deps: StandinEnv) -> None:
    if plan.first or plan.print_only:
        play.step_first(plan.first)
    while True:
        play.step_pushes()
        play.step_cues()
        if plan.print_only:
            return
        text = deps.typed()
        if text is None:
            return
        if text.strip() and not play.cursor.first_done:
            play.step_first(text)
        else:
            play.step_input(typed=text)
        deps.sleep(0.05)


def attach_session(plan: LaunchPlan, streams: tuple[LineReader, LineWriter], deps: StandinEnv) -> PlayRunner:
    """Initialize the terminal and wire, returning a play for the caller to step."""
    cursor = load_or_create_cursor(plan.demo_dir, plan.session, plan.spec, resume=plan.resume)
    log = scoped_path(plan.demo_dir, Path("log") / f"{plan.spec.role}.jsonl")
    log.parent.mkdir(parents=True, exist_ok=True)

    def screen(line: str) -> None:
        deps.screen.write(line)
        deps.screen.flush()

    _banner(plan, deps.screen)
    client = McpClient(*streams, log, deps.clock, poll=deps.poll)
    client.connect(plan.session, plan.spec.role, bridge=plan.spec.bridge)
    client.list_tools()

    def gate(call: dict[str, object]) -> dict[str, object]:
        if call["tool"] == "Bash" and deps.permission is not None and plan.spec.bridge == "claude":
            return native_gate(plan.session, object_data(call["input"]), deps.permission)
        return _gate(plan, call, deps.clock)

    play = PlayRunner(
        plan.spec,
        cursor,
        client,
        PlayDeps(plan.demo_dir, screen, deps.sleep, deps.runner, gate),
    )
    play.status("idle")
    return play


def run_session(plan: LaunchPlan, streams: tuple[LineReader, LineWriter], deps: StandinEnv) -> int:
    """Play against injected line streams, from a real hub or an in-memory one."""
    play = attach_session(plan, streams, deps)
    _drive(plan, play, deps)
    play.status("done")
    return 0
