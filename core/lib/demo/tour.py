"""Play the demo beats over real MCP servers without processes for agents or Herdr."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from functools import partial
from importlib import import_module
from io import StringIO
from os import utime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import IO, Any, Protocol, cast
from zoneinfo import ZoneInfo

from bus.connector import Connector
from bus.service import Service, ServiceEnv
from place import Place

from .beats import CheckContext, TourReport, load_beats, play_beats
from .herdr_mem import MemoryHerdr, StepClock
from .lifecycle import answer_action, initiative_args, stop_result
from .manifest import write_json
from .mcp_client import ToolReply
from .model import Beat, CueFile, MachineContext, Manifest, TerminalPlace, name_token, seconds, string
from .play import FeedCue, PlayRunner, write_cue
from .preflight import ResolvedDemo, check_target, fingerprint_tree, guard_leaks, install_path_guard
from .seed import SeedPaths, init_shop, materialize
from .standin import LaunchPlan, StandinEnv, attach_session, parse_launch, prepare_bridge
from .standin_io import Frames, Requests, Screen, make_connector, run_bus

__all__ = ["TourReport", "fingerprint_tree", "guard_leaks", "install_path_guard", "run_headless"]

_SYSTEM_PATH = "/usr/local/bin:/usr/bin:/bin"


class _Hub(Protocol):
    manager_home: Path
    herdr: MemoryHerdr
    clock: Callable[[], float]
    sleep: Callable[[float], None]
    me: str
    place: Place
    dispatch: Any
    channel: bool
    durable_messages: bool
    cos: Callable[[Callable[[Any], int]], str]
    load: Callable[[str], Any]
    refresh_session: Callable[[], None]
    permission_pass: Callable[[], None]
    take_pending: Callable[[], int]
    relay_pass: Callable[[], None]
    unregister: Callable[[], None]


class _Server(Protocol):
    hub: _Hub
    handle: Callable[[dict[str, object]], dict[str, object] | None]
    write: Callable[[dict[str, object]], None]
    channel: Callable[[str, dict[str, str]], None]


def make_service(root: Path, home: Path, clock: StepClock, env: Mapping[str, str]) -> Service | None:
    """Use the real runner only when the demo home switched on the bus."""
    inst = import_module("instance").load(home)
    if inst.signals is None or inst.signals.engine != "bus":
        return None
    return Service(ServiceEnv(home, root, clock.now, clock.advance, ZoneInfo("UTC"), env))


def _stamp_delivery(
    put: Callable[..., Path], clock: StepClock, to: str, msg: dict[str, object], *, name: str = ""
) -> Path:
    path = put(to, msg, name=name)
    now = clock.now()
    utime(path, (now, now))
    return path


def _run_cos(hub: _Hub, root: Path, run: Callable[[Any], int]) -> str:
    out = StringIO()
    base = import_module("hubtools.base")
    cli = base.load_cos_cli(root / "core/bin/cos.py")
    command = cli.Cos(hub.manager_home, herdr=hub.herdr, out=out, clock=hub.clock, sleep=hub.sleep, me=hub.me)
    command.place = hub.place
    result = run(command)
    text = out.getvalue().rstrip()
    if result:
        raise base.Refused(text or f"exit {result}")
    return text or "done"


@dataclass(frozen=True)
class _Session:
    server: _Server
    play: PlayRunner
    connector: Connector | None

    def step(self) -> int:
        h = self.server.hub
        h.refresh_session()
        h.permission_pass()
        pending = h.take_pending()
        messages = cast(int, h.dispatch.run_once())
        if h.channel:
            h.relay_pass()
        pushed = self.connector.pass_once() if self.connector is not None else 0
        return pending + messages + pushed + self.play.step_pushes() + self.play.step_cues()


class _Tour:
    def __init__(self, selected: Place, root: Path, env: dict[str, str]) -> None:
        self.directory = selected.home.parent
        self.place, self.root, self.env = selected, root, env
        self.clock, self.poll = StepClock(), StepClock()
        self.bus = make_service(root, selected.home, self.clock, env)
        self.spool = import_module("hub").Spool(selected.hub_dir)
        self.spool.put = partial(_stamp_delivery, self.spool.put, self.clock)
        self.window = MemoryHerdr(self.open, self.close)
        self.sessions: dict[str, _Session] = {}
        self.sequence = 0
        attention = import_module("attention")
        self.queue = attention.queue_dir(selected.home)
        self.token_path = selected.herdr_home / attention.TOKEN

    def _hub(self, plan: LaunchPlan) -> _Hub:
        address = plan.place_info.terminal
        h = import_module("hubtools.server").Hub.session(
            plan.home,
            plan.spec.role.startswith("agent."),
            herdr=self.window,
            spool=self.spool,
            me=address,
            now=self.clock.now,
            clock=self.poll.now,
            sleep=self.poll.advance,
            channel=True,
            opened_by=plan.opened_by,
            initiative=plan.initiative,
        )
        h.place, h.me = self.place, address
        h.session_home = str(plan.home)
        h.resume_user_home = self.directory / "os-home"
        h.cos = partial(_run_cos, h, self.root)
        h.dispatch.me = address
        h.bridge_session = h.review_tool_enabled = plan.spec.bridge == "pi"
        h.claude_session = None if h.bridge_session else plan.session
        h.register()
        return cast(_Hub, h)

    def open(self, terminal: TerminalPlace, argv: list[str], env: dict[str, str]) -> None:
        """Turn one launcher invocation into an in-process session, never a shell."""
        if argv[0] != "claude":
            raise ValueError(f"not a scripted demo launcher: {argv[0]}")
        plan = parse_launch(
            argv[1:],
            {**self.env, **env, "PATH": self.env["PATH"], "HC_TERMINAL_ID": terminal.terminal},
            self.directory,
            self.root,
            place_info=terminal,
        )
        prepare_bridge(plan)
        frames = Frames()
        server = cast(_Server, import_module("hubtools.server").Server(self._hub(plan), out=frames))
        if plan.spec.bridge == "pi":
            # Herdr sees pi running, and cos-bridge.ts confirms its channel once it is up.
            self.window.live[terminal.terminal]["agent"] = "pi"
            server.handle({"jsonrpc": "2.0", "method": "claude/channel/ready", "id": 0,
                           "params": {"session": plan.session}})
        screen = Screen(partial(self.window.write, terminal.terminal))
        grant = import_module("hubtools.relay").grant_reply
        deps = StandinEnv(
            self.clock.now,
            self.clock.advance,
            screen,
            self.run,
            lambda: None,
            permission=lambda payload: grant(payload, self.place, plan.env, herdr=self.window, now=self._now),
        )
        play = attach_session(replace(plan, channels=False), (frames, Requests(server)), deps)
        connector = make_connector(server.hub, server.channel, durable=server.hub.durable_messages)
        self.sessions[terminal.terminal] = _Session(server, play, connector)
        play.step_first(plan.first)

    def close(self, address: str) -> None:
        """End the play and unregister before the terminal disappears."""
        if session := self.sessions.pop(address, None):
            if session.connector is not None:
                session.connector.close()
            session.play.status("done")
            session.server.hub.unregister()

    def start(self) -> None:
        """Start the manager and the seeded initiative manager tabs, not commands."""
        hub = import_module("hub")
        self.window.do(
            "space.new",
            {
                "name": hub.MANAGER_SPACE,
                "tab": hub.MANAGER_TAB,
                "folder": str(self.place.home),
                "argv": ["claude", *hub.claude_args(self.place.home, at=self.place)],
            },
        )
        manager = next(iter(self.sessions.values())).server.hub
        for name in import_module("initiative").names(self.place.home):
            self._start_initiative(manager, name)
        self.settle()
        self._tick()

    def _start_initiative(self, manager: _Hub, name: str) -> None:
        ini = manager.load(name)
        if part := ini.parts.get(import_module("initiative").MANAGER):
            manager.cos(lambda command: 0 if command.start_tab(ini, part, self.window.snapshot()) else 1)

    def settle(self) -> None:
        """Step everyone until messages and cues stop moving; refuse loops."""
        for _ in range(100):
            count = 0
            for address in tuple(self.sessions):
                if session := self.sessions.get(address):
                    count += session.step()
            if not count:
                return
        raise ValueError("tour did not settle")

    def items(self, state: str) -> list[dict[str, object]]:
        """Read the open or answered items of this demo only."""
        attention = import_module("attention")
        if state == "open":
            return cast(list[dict[str, object]], attention.items(self.queue))
        return [item for item in attention.closed_items(self.queue) if item.get("status") == attention.ANSWERED]

    def tabs(self, space: str) -> list[str]:
        """Read tab names in window order."""
        where = self.window.snapshot().space(space) or {}
        return [string(tab["name"]) for tab in where.get("tabs", [])]

    def _answer(self, cue: dict[str, object]) -> None:
        title = string(cue["title_contains"])
        attention = import_module("attention")
        matches = [item for item in self.items("open") if title in string(item["title"])]
        if len(matches) != 1:
            raise ValueError(f"expected one open demo item matching {title!r}")
        self.token_path.parent.mkdir(exist_ok=True)
        token = attention.read_token(attention.make_token(self.token_path))
        if not attention.panel_ok(token, self.token_path):
            raise ValueError("invalid demo panel token")
        payload = {key: cue[key] for key in ("choice", "note") if key in cue}
        save = partial(
            attention.respond,
            self.place.home,
            self.queue,
            string(matches[0]["id"]),
            payload,
            drop=False,
            via="panel",
            herdr=self.window,
            spool=self.spool,
            now=self._now(),
            panel_token=token,
            panel_token_path=self.token_path,
        )
        answer_action(self.place, matches[0], save, token=token, now=self._now(), payload=payload)

    def _now(self) -> datetime:
        return datetime.fromtimestamp(self.clock.now(), tz=timezone.utc)

    def cue(self, beat: Beat) -> None:
        """Deliver each beat input and settle before the next input."""
        for cue in beat.cue:
            if cue["op"] == "owner_answer":
                self._answer(cue)
            elif cue["op"] == "advance_clock":
                self.clock.advance(seconds(cue["seconds"]))
                self._tick()
            elif cue["op"] in {"release_feed", "set_json"}:
                FeedCue(self.directory).apply(cue)
                self._tick()
            elif cue["op"] == "bus_cmd":
                reply = run_bus(self.bus, [string(arg) for arg in cast(list[object], cue["args"])], self.directory)
                if reply.is_error:
                    raise ValueError(reply.text)
            elif cue["op"] == "cos_cmd":
                self._initiative_cue(cast(list[str], cue["args"]), simulated_outage=beat.phase == "TB")
            else:
                self.sequence += 1
                name, role = name_token(cue["name"]), name_token(cue["agent"])
                if not any(session.play.spec.role == role for session in self.sessions.values()):
                    raise ValueError(f"no running play for {role}")
                write_cue(self.directory, CueFile(f"{self.sequence:04d}-{name}", role, name, beat.id, self.clock.now()))
            self.settle()

    def _tick(self) -> None:
        if self.bus is not None:
            for session in self.sessions.values():
                if session.connector is not None:
                    session.connector.heartbeat()
            self.bus.tick()
        self.settle()

    def run(self, argv: list[str], directory: Path) -> ToolReply:
        """Run a permitted play inspection inside this demo only."""
        if argv[0] != "cos-bus" or directory != self.directory:
            raise ValueError("this tour only runs bus inspections from plays")
        return run_bus(self.bus, argv[1:], directory)

    def _initiative_cue(self, args: list[str], *, simulated_outage: bool) -> None:
        verb, name, immediate = initiative_args(args)
        manager = next(iter(self.sessions.values()))
        if verb == "run":
            self._start_initiative(manager.server.hub, name)
        elif args == ["stop", "shop"] and simulated_outage:
            space = self.window.snapshot().space("shop") or {}
            tab = next((tab for tab in space.get("tabs", []) if tab["name"] == "manager"), None)
            if tab is None:
                raise ValueError("shop's initiative manager is not open")
            self.window.do("tab.close", {"id": tab["id"], "confirmed": True})
        else:
            output = self._stop(name, immediate=immediate)
            manager.play.client.observe("result", tool="cos stop", text=output.text, is_error=output.is_error)

    def _stop(self, name: str, *, immediate: bool) -> ToolReply:
        cli = import_module("hubtools.base").load_cos_cli(self.root / "core/bin/cos.py")
        winddown = import_module("winddown")
        out = StringIO()
        command = cli.Cos(self.place.home, herdr=self.window, out=out, clock=self.poll.now, sleep=self._stop_poll)
        command.place = self.place
        run = winddown.Run(
            options=winddown.Options(now=immediate), force=False, spool=lambda: self.spool, now=self.clock.now
        )
        status = winddown.stop(command, name, [], run)
        return stop_result(status, out.getvalue())

    def _stop_poll(self, elapsed: float) -> None:
        self.poll.advance(elapsed)
        self.settle()


def _live_home(folder: Path) -> None:
    for path, text in {
        "manager.toml": '[instance]\nkind = "manager"\n',
        "journal.md": "Ann's shop notes\n",
        ".herdr/window.json": '{"spaces": [{"name": "shop"}]}\n',
        "cos-hub/mail/t1/0001.json": '{"body": "Blog note"}\n',
    }.items():
        file = folder / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")


def _prepare(resolved: ResolvedDemo, ctx: MachineContext) -> _Tour:
    directory = resolved.marker.directory
    if resolved.owned:
        raise ValueError("headless tour needs a fresh demo folder; choose another --dir")
    directory.mkdir(mode=0o700, exist_ok=True)
    seed = SeedPaths(ctx.root, directory)
    materialize(seed, resolved.marker.key)
    write_json(directory / ".cos-demo", resolved.marker.data())
    write_json(directory / "manifest.json", Manifest(resolved.marker).data())
    guard = install_path_guard(directory / "guard")
    runtime = directory / "runtime"
    runtime.mkdir()
    selected = resolved.place._replace(hub_dir=runtime / resolved.place.hub_dir.name)
    env = {
        **selected.env(),
        "HOME": str(directory / "os-home"),
        "MANAGER_HOME": str(selected.home),
        "COS_DEMO_DIR": str(directory),
        "XDG_RUNTIME_DIR": str(runtime),
        "PATH": f"{guard}:{_SYSTEM_PATH}",
    }
    init_shop(seed, env)
    return _Tour(selected, ctx.root, env)


def run_headless(demo_dir: Path, ctx: MachineContext, out: IO[str], *, upto_beat: str = "") -> TourReport:
    """Build a fresh keyed demo, then play the tour or its requested prefix."""
    resolved = check_target(demo_dir, ctx)
    beats = load_beats(ctx.root / "core/demo/tour/beats")
    if upto_beat:
        names = [beat.id for beat in beats]
        if upto_beat not in names:
            raise ValueError(f"unknown beat: {upto_beat}")
        beats = beats[: names.index(upto_beat) + 1]
    with TemporaryDirectory(dir=resolved.marker.directory.parent) as temp:
        live = Path(temp)
        _live_home(live)
        before = fingerprint_tree(live)
        tour = _prepare(resolved, ctx)
        tour.start()
        guard = tour.directory / "guard"
        checks = CheckContext(
            tour.directory / "log",
            tour.tabs,
            tour.items,
            lambda: fingerprint_tree(live) == before,
            lambda: guard_leaks(guard),
        )
        return play_beats(tour.cue, beats, checks, out)
