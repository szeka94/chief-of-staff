"""Prepare and open a specialist only through its checked, assembled job launch."""

from __future__ import annotations

import json
import os
import shlex
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from importlib import import_module
from pathlib import Path
from typing import Protocol, cast

from place import Place
from skillstore import assembly
from skillstore.launch import launch_args
from specialists import class_policy, interface, job, manifest, registry, store

from .catalog import ToolSpec
from .specialist_role import ROLE, Identity


# The launch speaks to the existing tab launcher through these narrow interfaces.
class _Room(Protocol):
    name: str
    space: str
    launcher: str
    folder: Path
    parts: Mapping[str, _Part]
    problems: list[str]
    env: dict[str, str]
    mcp: Mapping[str, object]


class _Part(Protocol):
    tab: str
    folder: Path
    task: str


class _Snapshot(Protocol):
    def space(self, name: str) -> dict[str, object] | None: ...
    def tab(self, space: str, tab: str) -> dict[str, object] | None: ...
    def is_live(self, tab: dict[str, object] | None) -> bool: ...
    def live_terminals(self, tab: dict[str, object] | None) -> list[dict[str, object]]: ...


class _Herdr(Protocol):
    def snapshot(self) -> _Snapshot: ...
    def labels_of(self, address: str) -> dict[str, str]: ...


class _Spool(Protocol):
    root: Path


class _Choice(Protocol):
    @property
    def name(self) -> str: ...


def _refused(text: str) -> Exception:
    return cast(Callable[[str], Exception], import_module("hubtools.base").Refused)(text)


class _StartTab(Protocol):
    def start_tab(self, ini: _Room, part: _Part, snap: _Snapshot, argv: list[str]) -> bool: ...


class Session(Protocol):
    """The hub session operations needed to open an instance."""

    manager_home: Path | None
    spool: _Spool
    herdr: _Herdr
    me: str
    role: str | None
    now: Callable[[], float]
    place: Place

    @property
    def manages(self) -> bool:
        """Whether the hub session is allowed to open jobs."""
        ...

    def mine(self, initiative: str) -> str:
        """Keep a launch request inside the caller's scope."""
        ...

    def cos(self, run: Callable[[_StartTab], int]) -> str:
        """Start the job via the shared tab launcher and capture its output."""
        ...


@dataclass(frozen=True)
class Request:
    """Specialist-specific arguments to open_agent."""

    initiative: str
    tab: str
    specialist: str
    job: str
    task: str | None = None


@dataclass(frozen=True)
class Context:
    """The explicit paths, opener, and timestamp for a launch."""

    home: Path
    hub_dir: Path
    root: Path
    user_home: Path
    opener: str
    at: str


@dataclass(frozen=True)
class _Target:
    ref: store.HomeRef
    room: _Room
    cls: manifest.SpecialistClass
    job: job.Job
    part: _Part


def enabled(home: Path | None) -> bool:
    """Expose specialist arguments only when the home has a specialist store."""
    return home is not None and store.classes_dir(home).is_dir()


def schema(tool: ToolSpec) -> ToolSpec:
    """Extend only the opted-in open_agent contract."""
    description = (
        " For an on-demand specialist, give specialist (class) and job (YYYY-MM-DD-<slug>); "
        "omit resume, folder and harness. Task defaults to reading the job brief. "
        "Omit tab to use the job name. Only the manager can omit initiative, for an owner job."
    )
    spec = tool["inputSchema"]
    return {
        **tool,
        "description": tool["description"] + description,
        "inputSchema": {
            **spec,
            "required": [],
            "properties": {
                **cast(dict[str, object], spec["properties"]),
                "specialist": {"type": "string"},
                "job": {"type": "string"},
            },
        },
    }


def _table(raw: object, label: str) -> dict[str, object]:
    if not isinstance(raw, dict):
        raise TypeError(f"{label}: expected a table")
    return cast(dict[str, object], raw)


def _config(home: Path) -> dict[str, object]:
    path = home / "manager.toml"
    return _table(import_module("flat_toml").loads(path.read_text(encoding="utf-8")), path.name)


def _source(home: Path, ref: store.HomeRef) -> _Room:
    legacy = import_module("initiative")
    if not ref.is_owner:
        ini = cast(_Room, legacy.load(home, ref.initiative))
        if ini.problems:
            raise ValueError("; ".join(ini.problems))
        return ini
    ini = cast(_Room, legacy.Initiative("owner", home))
    ini.space = str(import_module("hub").MANAGER_SPACE)
    settings = _table(_config(home).get("specialists", {}), "manager.toml [specialists]")
    launcher = settings.get("launcher")
    if not isinstance(launcher, str) or not shlex.split(launcher):
        raise ValueError('set manager.toml [specialists] launcher (for example, "claude")')
    ini.launcher = launcher
    return ini


def _available(ctx: Context, ref: store.HomeRef, name: str) -> manifest.SpecialistClass:
    folder = store.class_dir(ctx.home, name)
    loaded = manifest.load(folder)
    run = registry.Run(interface.run_process, ctx.at, ctx.user_home)
    available = registry.availability(ctx.home, ref, name, run_check=run)
    if not available.ok:
        task = f" Onboarding task: {available.task}." if available.task else ""
        raise ValueError(f"{name} is unavailable for {ref.label}: {available.reason}.{task}")
    cls = loaded.specialist
    if cls is None or manifest.load(folder) != loaded:
        raise ValueError("the class changed during launch preparation; check it again")
    if cls.mode != "session" or cls.lifetime != "on-demand":
        raise ValueError(f"{name}: only an on-demand session class can open a job")
    return cls


def _definitions(ctx: Context, ref: store.HomeRef, ini: _Room) -> dict[str, object]:
    if ref.is_owner:
        return {key.removeprefix("mcp."): server for key, server in _config(ctx.home).items() if key.startswith("mcp.")}
    try:
        data = _table(json.loads((ini.folder / ".mcp.json").read_text(encoding="utf-8")), ".mcp.json")
    except FileNotFoundError:
        data = {}
    return {**_table(data.get("mcpServers", {}), ".mcp.json mcpServers"), **ini.mcp}


def _files(ctx: Context, target: _Target) -> assembly.LaunchFiles:
    ref, cls, room, prepared = target.ref, target.cls, target.room, target.job
    snapshot = interface.load(ctx.home, ref, cls, user_home=ctx.user_home)
    if cls.rules is None or snapshot.problems:
        raise ValueError("; ".join(snapshot.problems) or "the class needs a session policy")
    rules = class_policy.effective(
        cls.rules, class_policy.narrowing(dict(snapshot.narrow)), slots=dict(cls.mcp), bindings=dict(snapshot.bindings)
    )
    if str(import_module("hub").SERVER) in rules.servers:
        raise ValueError("a specialist cannot replace the cos MCP server")
    definitions = _definitions(ctx, ref, room) if rules.servers else {}
    servers = {name: _table(definitions.get(name), f"MCP server {name}") for name in rules.servers}
    env = {**Identity(cls.name, ref.label, prepared.folder.name).env(), "MANAGER_HOME": str(ctx.home)}
    return assembly.LaunchFiles(
        mission=store.class_mission(ctx.home, cls.name, cls.mission),
        job=prepared.folder,
        servers=servers,
        settings={"env": env, "permissions": _permissions(rules)},
    )


def _permissions(rules: class_policy.Effective) -> dict[str, list[str]]:
    # Claude settings cannot enforce the same gate as pi. Do not grant a rule
    # automatically if a filter applies to its kind, unless that exact rule is in it.
    allowed = [rule for rule in rules.allow if not rules.only_for(rule) or rule in rules.only]
    return {"allow": allowed, "ask": list(rules.ask), "deny": [*rules.deny, "mcp__claude_ai_*"]}


def _part(req: Request, room: _Room, cls: manifest.SpecialistClass, prepared: job.Job) -> _Part:
    tab = req.tab or req.job
    legacy = import_module("initiative")
    if not legacy.NAME.fullmatch(tab) or tab == legacy.MANAGER:
        raise ValueError("specialist tab names use letters, digits, - and _, and cannot be manager")
    if tab in room.parts or any(part.tab == tab for part in room.parts.values()):
        raise ValueError(f"{tab!r} is a declared part of {room.name}")
    if not room.launcher:
        raise ValueError(f"{room.name}: set launcher in initiative.toml")
    part = cast(_Part, legacy.Part(tab))
    part.folder = room.folder / cls.folder if cls.folder else room.folder
    if not part.folder.is_dir():
        raise ValueError(f"{part.folder} is not a folder")
    part.task = " ".join(req.task.split()) if req.task is not None else f"Read {prepared.brief} and follow it."
    if not part.task:
        raise ValueError("task is empty: the specialist needs a first message")
    return part


def _argv(ctx: Context, target: _Target, at: Place, env: Mapping[str, str]) -> tuple[list[str], str]:
    ref, room, cls, prepared = target.ref, target.room, target.cls, target.job
    harness = import_module("harness")
    inst = import_module("instance").load(ctx.home)
    choice = cast(_Choice, harness.resolve(inst, room, ROLE, override=cls.harness or None, specialist_model=cls.model))
    session = assembly.Session(ctx.home, ROLE, ref.initiative, cls.name, choice.name, user_home=ctx.user_home)
    files = _files(ctx, target)
    package = assembly.assemble(session, ctx.root, f"{ref.label}--{target.part.tab}", ctx.hub_dir, files=files)
    identity = Identity(cls.name, ref.label, prepared.folder.name)
    flags = cast(
        list[str],
        import_module("hub").claude_args(
            ctx.home,
            ctx.opener,
            ref.initiative,
            at=at,
            launch_env=identity.env(),
        ),
    )
    command = [*shlex.split(room.launcher), *flags, *launch_args(package, choice.name)]
    launch_env = _launch_env(ctx, target, env)
    argv = ["env", *(f"{k}={v}" for k, v in launch_env.items()), *command]
    return cast(list[str], harness.wrap(argv, choice, ref.label, exact_skills=True)), choice.name


def _launch_env(ctx: Context, target: _Target, env: Mapping[str, str]) -> dict[str, str]:
    room, cls, ref = target.room, target.cls, target.ref
    folder = store.class_dir(ctx.home, cls.name)
    tools = store.interface_tools(ctx.home, ref, cls.name)
    path = [str(folder / item) for item in cls.path]
    if tools.is_dir():
        path.append(str(tools))
    result = dict(room.env, MANAGER_HOME=str(ctx.home))
    if path:
        result["PATH"] = ":".join([*path, result.get("PATH", env.get("PATH", os.defpath))])
    return result


def _place(session: Session, room: _Room, tab: str, ref: store.HomeRef) -> _Snapshot:
    snap = session.herdr.snapshot()
    if ref.is_owner and snap.space(room.space) is None:
        raise _refused("the manager's space is not open")
    if snap.is_live(snap.tab(room.space, tab)):
        raise _refused(f"{room.name} has a tab {tab!r} running already (list_agents)")
    return snap


def open_job(session: Session, req: Request, *, user_home: Path, env: Mapping[str, str]) -> str:
    """Open the checked job in its home space; never use an ordinary worker launch."""
    if not session.manages or (not req.initiative and session.role != "manager"):
        raise _refused("only the manager opens an owner specialist")
    if not req.specialist or not req.job:
        raise _refused("give both specialist and job")
    ref = store.HomeRef(session.mine(req.initiative) if req.initiative else "")
    if ref.initiative == "owner":
        raise _refused("owner is reserved for owner specialist jobs; omit initiative")
    at = datetime.fromtimestamp(session.now(), timezone.utc).isoformat(timespec="seconds")
    if session.manager_home is None:
        raise _refused("this session has no manager home for a specialist job")
    root = cast(Path, import_module("hubtools.base").CODE)
    ctx = Context(session.manager_home, session.spool.root, root, user_home, session.me, at)
    try:
        cls = _available(ctx, ref, req.specialist)
        prepared = job.load(ctx.home, ref, cls, req.job)
        if prepared.record.exists():
            raise _refused("this job already has a launch record; choose a new job")
        room = _source(ctx.home, ref)
        part = _part(req, room, cls, prepared)
        snap = _place(session, room, part.tab, ref)
        target = _Target(ref, room, cls, prepared, part)
        argv, harness_name = _argv(ctx, target, session.place, env)
        store.memory_dir(ctx.home, ref, cls.name).mkdir(exist_ok=True)
        out = session.cos(lambda c: 0 if c.start_tab(room, part, snap, argv) else 1)
        address, session_id = _launched(session, target)
        job.record_open(prepared, opened_by=ctx.opener, harness=harness_name, at=at, session=session_id)
    except (OSError, ValueError, TypeError, import_module("herdr").HerdrError) as exc:
        raise _refused(str(exc)) from None
    return out + (f"\nits id: {address}" if address else "")


def _launched(session: Session, target: _Target) -> tuple[str, str]:
    after = session.herdr.snapshot()
    live = after.live_terminals(after.tab(target.room.space, target.part.tab))
    if not live:
        return "", ""
    address = str(live[0]["terminal"])
    return address, str(session.herdr.labels_of(address).get("cos.session", ""))
