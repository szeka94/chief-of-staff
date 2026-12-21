"""Prepare and open a specialist only through its checked, assembled job launch."""

from __future__ import annotations

import json
import os
import re
import shlex
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, cast

from agent_record import AgentRecord
from place import Place
from skillstore import assembly
from skillstore.launch import launch_args
from specialists import class_policy, interface, job, manifest, registry, store

from .catalog import ToolSpec
from .specialist_role import ROLE, Identity

if TYPE_CHECKING:
    from harness import Choice
    from herdr import Herdr, Snapshot
    from hub import Spool
    from initiative import Initiative, Part


_PLAIN = "claude"
# A specialist asks its home's manager for what the home runs (assembly.needs_running): never a prompt.
HUB_SEND = "mcp__cos__send"
_PURPOSE = 120  # characters of a job's purpose in its first message


def _refused(text: str) -> Exception:
    return cast(Callable[[str], Exception], import_module("hubtools.base").Refused)(text)


class _StartTab(Protocol):
    def start_tab(
        self, ini: Initiative, part: Part, snap: Snapshot, argv: list[str], *, task: str | None = None
    ) -> bool: ...


class Session(Protocol):
    """The hub session operations needed to open an instance."""

    manager_home: Path | None
    spool: Spool
    herdr: Herdr
    me: str
    role: str | None
    now: Callable[[], float]
    clock: Callable[[], float]
    sleep: Callable[[float], None]
    poll: float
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
    resume: str | None = None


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
    room: Initiative
    cls: manifest.SpecialistClass
    job: job.Job
    part: Part
    resume: AgentRecord | None


def enabled(home: Path | None) -> bool:
    """Expose specialist arguments only when the home has a specialist store."""
    return home is not None and store.classes_dir(home).is_dir()


def schema(tool: ToolSpec) -> ToolSpec:
    """Extend only the opted-in open_agent contract."""
    description = (
        " For an on-demand specialist, give specialist (class) and job (YYYY-MM-DD-<slug>), "
        "or specialist and resume (the closed job id). Omit folder and harness. "
        "Without job, it makes a new job whose brief is task: the specialist asks for its declared inputs. "
        "With job, task defaults to reading the job brief; omit it on resume. "
        "Omit tab to use the job name or the old tab on resume. "
        "Only the manager can omit initiative, for an owner job. "
        "With setup true and only specialist and initiative, it opens the class's setup instead: a tab "
        "that learns the home and writes the class's interface there."
    )
    spec = tool["inputSchema"]
    properties = cast(dict[str, dict[str, object]], spec["properties"])
    return {
        **tool,
        "description": tool["description"] + description,
        "inputSchema": {
            **spec,
            "required": [],
            "properties": {
                **properties,
                "resume": {**properties["resume"], "description": "closed worker session id or specialist job id"},
                "specialist": {"type": "string"},
                "job": {"type": "string"},
                "setup": {"type": "boolean"},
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


def _source(home: Path, ref: store.HomeRef) -> Initiative:
    legacy = import_module("initiative")
    if not ref.is_owner:
        ini = cast("Initiative", legacy.load(home, ref.initiative))
        if ini.problems:
            raise ValueError("; ".join(ini.problems))
        return ini
    ini = cast("Initiative", legacy.Initiative("owner", home))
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


def _definitions(ctx: Context, ref: store.HomeRef, ini: Initiative) -> dict[str, object]:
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
    return {"allow": [*allowed, HUB_SEND], "ask": list(rules.ask), "deny": [*rules.deny, "mcp__claude_ai_*"]}


def workdir(room: Initiative, cls: manifest.SpecialistClass) -> Path:
    """Where every session of the class starts, a job or a Set up: its tool's folder when it has one.

    There the tool's own CLAUDE.md, skills and agents load as they would for anyone working in it.
    """
    folder = (room.folder / cls.folder if cls.folder else room.folder).resolve()
    if not folder.is_dir():
        raise ValueError(f"{folder} is not a folder")
    return folder


def job_tab(cls: manifest.SpecialistClass, name: str) -> str:
    """A job's default tab: the class, then the job without the class's name a made job repeats.

    2030-03-12-card (a made job of card) gives card-2030-03-12; 2030-03-12-launch gives
    card-2030-03-12-launch. A Set up's tab is <class>-setup.
    """
    slug = re.sub(r"[^a-z0-9]+", "-", cls.name.lower()).strip("-")
    return f"{cls.name}-{re.sub(rf'-{re.escape(slug)}(?=-[0-9]+$|$)', '', name)}"


def _purpose(target_job: job.Job, task: str | None, *, made: bool) -> str:
    """What a job is for, in one line: the task a made job was given, else its brief's first line."""
    if made and not task:
        return "not given yet; ask the owner what it is for"
    source = task if made and task else target_job.brief.read_text(encoding="utf-8")
    line = next((ln.strip().lstrip("#").strip() for ln in source.splitlines() if ln.strip()), "")
    line = " ".join(line.split()).rstrip(".")
    return line if len(line) <= _PURPOSE else line[: _PURPOSE - 1].rstrip() + "…"


def first_message(cls: manifest.SpecialistClass, target_job: job.Job, task: str | None, *, made: bool) -> str:
    """A job's first message: which job, what for, then its task (or the brief to read)."""
    head = f"Job {target_job.folder.name} ({cls.name}): {_purpose(target_job, task, made=made)}."
    body = " ".join(task.split()) if task is not None and not made else f"Read {target_job.brief} and follow it."
    return f"{head} {body}"


def _part(
    req: Request,
    room: Initiative,
    cls: manifest.SpecialistClass,
    target_job: job.Job,
    *,
    old: AgentRecord | None,
    made: bool = False,
) -> Part:
    tab = req.tab or (old["tab"] if old else job_tab(cls, target_job.folder.name))
    legacy = import_module("initiative")
    if not legacy.NAME.fullmatch(tab) or tab == legacy.MANAGER:
        raise ValueError("specialist tab names use letters, digits, - and _, and cannot be manager")
    if tab in room.parts or any(part.tab == tab for part in room.parts.values()):
        raise ValueError(f"{tab!r} is a declared part of {room.name}")
    if not room.launcher and not cls.folder:
        raise ValueError(f"{room.name}: set launcher in initiative.toml")
    if req.task is not None and not req.task.strip() and not made:
        raise ValueError("task is empty: the specialist needs a first message")
    part = cast("Part", legacy.Part(tab))
    part.folder = workdir(room, cls)
    if old and part.folder != Path(old["folder"]):
        raise ValueError("the specialist working folder does not match the closed job")
    if old:
        return part
    part.task = first_message(cls, target_job, req.task, made=made)
    return part


def _argv(ctx: Context, target: _Target, at: Place, env: Mapping[str, str]) -> tuple[list[str], str, job.Launch]:
    ref, room, cls, prepared = target.ref, target.room, target.cls, target.job
    harness = import_module("harness")
    inst = import_module("instance").load(ctx.home)
    choice = cast("Choice", harness.resolve(inst, room, ROLE, override=cls.harness or None, model_override=cls.model))
    # A class with a folder of its own runs outside the home's project, where the home's launcher (which
    # may set that project up) doesn't fit: plain claude, with the home's env (home_env).
    command = shlex.split(_PLAIN if cls.folder else room.launcher)
    launch_env = home_env(ctx.home, ref, cls, room, env)
    _conversation_args(ctx, target, choice.name, command, env=launch_env)
    session = assembly.Session(ctx.home, ROLE, ref.initiative, cls.name, choice.name, user_home=ctx.user_home)
    package = assembly.assemble(
        session, ctx.root, f"{ref.label}--{target.part.tab}", ctx.hub_dir, files=_files(ctx, target)
    )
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
    # pi's exact skills leave out the working folder's: name the tool's folder so its skills load there too.
    tool = [f"--add-dir={target.part.folder}"] if cls.folder and choice.name == "pi" else []
    argv = ["env", *(f"{k}={v}" for k, v in launch_env.items()), *command, *flags, *launch_args(package, choice.name)]
    argv += tool
    wrapped = cast(list[str], harness.wrap(argv, choice, ref.label, exact_skills=True))
    manifest_text = (package.folder / "manifest.json").read_text(encoding="utf-8")
    return wrapped, choice.name, job.Launch(target.part.tab, manifest_text)


def home_env(
    home: Path, ref: store.HomeRef, cls: manifest.SpecialistClass, room: Initiative, env: Mapping[str, str]
) -> dict[str, str]:
    """The env of a class's session in a home: the home's own, with the class's and interface's tools on PATH."""
    folder = store.class_dir(home, cls.name)
    tools = store.interface_tools(home, ref, cls.name)
    path = [str(folder / item) for item in cls.path]
    if tools.is_dir():
        path.append(str(tools))
    result = dict(room.env, MANAGER_HOME=str(home))
    if path:
        result["PATH"] = ":".join([*path, result.get("PATH", env.get("PATH", os.defpath))])
    return result


def _conversation_args(ctx: Context, target: _Target, harness: str, argv: list[str], *, env: dict[str, str]) -> None:
    old = target.resume
    if old:
        if {"claude": "claude-code", "pi": "pi"}[harness] != old["harness"]:
            raise ValueError("the selected harness does not match the closed job")
        conflicts = {"--", "--resume", "-r", "--continue", "-c", "--session-id", "--fork-session"}
        if any(arg.partition("=")[0] in conflicts for arg in argv):
            raise ValueError("remove conversation options from the specialist launcher before resuming")
        source = job.conversation(target.job, old, ctx.user_home)
        argv.extend(["--resume", str(source) if harness == "pi" else old["session"]])
        if harness == "pi":
            env["COS_SPECIALIST_SESSION_DIR"] = str(source.parent)
    elif harness == "pi":
        env["COS_SPECIALIST_SESSION_DIR"] = str(job.pi_sessions(target.job))


def _place(session: Session, target: _Target) -> Snapshot:
    room, tab, ref, old = target.room, target.part.tab, target.ref, target.resume
    if old:
        deadline = session.clock() + float(import_module("hubtools.base").cos_cli.TAB_TIMEOUT)
        while session.herdr.snapshot().tab_by_id(old["tab_id"]) is not None:
            if session.clock() >= deadline:
                raise _refused("the old tab is still closing; try again once it is gone")
            session.sleep(session.poll)
        if session.herdr.labeled(f"cos.session={old['session']}"):
            raise _refused("that job's conversation is already running (list_agents)")
    snap = session.herdr.snapshot()
    if ref.is_owner and snap.space(room.space) is None:
        raise _refused("the manager's space is not open")
    entry = snap.tab(room.space, tab)
    if (old and entry is not None) or snap.is_live(entry):
        raise _refused(f"{room.name} has a tab {tab!r} running already (list_agents)")
    return snap


def open_job(session: Session, req: Request, *, user_home: Path, env: Mapping[str, str]) -> str:
    """Open the checked job in its home space; never use an ordinary worker launch."""
    if not session.manages or (not req.initiative and session.role != "manager"):
        raise _refused("only the manager opens an owner specialist")
    if not req.specialist or req.resume == "":
        raise _refused("give specialist, and job or resume (or neither, for a new job)")
    if req.resume is not None and (req.job or req.task is not None):
        raise _refused("omit job and task when resuming a specialist")
    ref = store.HomeRef(session.mine(req.initiative) if req.initiative else "")
    if ref.initiative == "owner":
        raise _refused("owner is reserved for owner specialist jobs; omit initiative")
    if session.manager_home is None:
        raise _refused("this session has no manager home for a specialist job")
    root = cast(Path, import_module("hubtools.base").CODE)
    at = datetime.fromtimestamp(session.now(), timezone.utc).isoformat(timespec="seconds")
    ctx = Context(session.manager_home, session.spool.root, root, user_home, session.me, at)
    try:
        cls = _available(ctx, ref, req.specialist)
        if cls.output_schema:
            return _queue_background(ctx, ref, req, cls)
        target = _target(ctx, ref, req, cls)
        made = req.resume is None and not req.job
        try:
            out, address = _start(session, ctx, target, env)
        except BaseException:
            if made:
                job.discard(target.job)
            raise
    except (OSError, ValueError, TypeError, import_module("herdr").HerdrError) as exc:
        raise _refused(str(exc)) from None
    made_job = f"\njob: {target.job.folder.name}" if made else ""
    return out + made_job + (f"\nits id: {address}" if address else "")


def _queue_background(ctx: Context, ref: store.HomeRef, req: Request, cls: manifest.SpecialistClass) -> str:
    if not ref.is_owner or not req.job or req.resume is not None or req.task is not None or req.tab:
        raise ValueError("background specialists take an owner job with a prepared brief and inputs")
    if "-feedback-fb-" in req.job:
        raise ValueError("feedback-generated job names are reserved")
    runner = import_module("specialists.background")
    prepared = job.load(ctx.home, ref, cls, req.job)
    job.background_input(prepared, runner.INPUT_LIMIT)
    runner.enqueue(prepared)
    return f"Queued {cls.name} job {req.job}. The report will be in {prepared.record}."


def _brief(cls: manifest.SpecialistClass, task: str | None) -> str:
    """A job nobody prepared: its brief is the opener's task, or a request to ask the owner."""
    lines = [" ".join(task.split())] if task and task.strip() else [
        "The owner opened this job from the Specialists list, with nothing prepared.",
        "Start by asking them, in plain words, what this job is for.",
    ]
    if cls.inputs:
        lines += ["", "Nothing was prepared for this job. Get these from whoever opened it, as far as the above "
                  "doesn't already give them, before you start:"]
        lines += [f"- {key} ({spec.kind}, {'required' if spec.required else 'optional'}): {spec.about}"
                  for key, spec in cls.inputs]
    return "\n".join(lines) + "\n"


def _target(ctx: Context, ref: store.HomeRef, req: Request, cls: manifest.SpecialistClass) -> _Target:
    if req.resume is None and not req.job:
        prepared = job.create(ctx.home, ref, cls, ctx.at[:10], _brief(cls, req.task))
        req = Request(req.initiative, req.tab, req.specialist, prepared.folder.name, req.task)
        try:
            room = _source(ctx.home, ref)
            return _Target(ref, room, cls, prepared, _part(req, room, cls, prepared, old=None, made=True), None)
        except BaseException:
            job.discard(prepared)
            raise
    if req.resume is None:
        prepared = job.load(ctx.home, ref, cls, req.job)
        if prepared.record.exists():
            raise _refused("this job already has a launch record; choose a new job or resume it")
        old = None
    else:
        prepared = job.locate(ctx.home, ref, cls.name, req.resume)
        old = job.closed(prepared)
        if old["initiative"] != ref.initiative:
            raise _refused("that job conversation belongs to a different home")
    room = _source(ctx.home, ref)
    return _Target(ref, room, cls, prepared, _part(req, room, cls, prepared, old=old), old)


def _start(session: Session, ctx: Context, target: _Target, env: Mapping[str, str]) -> tuple[str, str]:
    snap = _place(session, target)
    argv, harness, launch = _argv(ctx, target, session.place, env)
    room, part, prepared, old = target.room, target.part, target.job, target.resume
    store.memory_dir(ctx.home, target.ref, target.cls.name).mkdir(exist_ok=True)
    out = session.cos(lambda c: 0 if c.start_tab(room, part, snap, argv, task="" if old else None) else 1)
    after = session.herdr.snapshot()
    tab = after.tab(room.space, part.tab)
    live = after.live_terminals(tab)
    address = str(live[0]["terminal"]) if live else ""
    if old:
        job.record_reopen(prepared, launch)
        if tab and (space := after.space(room.space)):
            index = min(old["position"], len(space["tabs"]))
            if space["tabs"][index - 1]["id"] != tab["id"]:
                session.herdr.do("tab.move", {"id": tab["id"], "index": index})
        return f"{out}\nResumed job: {prepared.folder.name}", address
    session_id = session.herdr.labels_of(address).get("cos.session", "") if address else ""
    opener = ctx.opener or "owner"  # the window's Run has no terminal of its own
    job.record_open(prepared, opened_by=opener, harness=harness, at=ctx.at, session=session_id, launch=launch)
    return out, address


def close_job(session: Session, address: str, live: AgentRecord, *, user_home: Path) -> str:
    """Close the job bound to the terminal's specialist labels, not a worker record."""
    labels = session.herdr.labels_of(address)
    home, ref = session.manager_home, store.HomeRef(live["initiative"])
    if home is None or labels.get("cos.home") != ref.label:
        raise _refused("the specialist has no matching job home")
    name, key = labels.get("cos.specialist", ""), labels.get("cos.job", "")
    try:
        prepared = job.locate(home, ref, name, key)
        archive = store.job_transcripts(home, ref, name, key)
        job.record_close(
            prepared, live, archive, hub_dir=session.spool.root, user_home=user_home,
            close_tab=lambda: session.herdr.do("tab.close", {"id": live["tab_id"], "confirmed": True}),
        )
    except (OSError, ValueError) as exc:
        raise _refused(str(exc)) from None
    return f"closed {address} ({live['space']} / {live['tab']})\njob id: {key}\nsession id: {live['session']}"
