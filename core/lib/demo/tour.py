"""Play the demo beats over real MCP servers without processes for agents or Herdr."""

from __future__ import annotations

import json
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from functools import partial
from hashlib import sha256
from importlib import import_module
from io import StringIO
from os import utime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import IO, Any, Protocol, cast

from place import Place

from .beats import CheckContext, load_beats, verify_after
from .herdr_mem import MemoryHerdr, StepClock
from .manifest import write_json
from .mcp_client import ToolReply
from .model import Beat, CueFile, MachineContext, Manifest, TerminalPlace, name_token, object_data, seconds, string
from .play import PlayRunner, write_cue
from .preflight import ResolvedDemo, check_target, guard_leaks, install_path_guard
from .seed import SeedPaths, init_shop, materialize
from .standin import LaunchPlan, StandinEnv, attach_session, parse_launch, prepare_bridge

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


def fingerprint_tree(folder: Path) -> dict[str, str]:
    """Fingerprint file contents, modes, identities and links without following links."""
    found = {}
    for path in (folder, *sorted(folder.rglob("*"))):
        info = path.lstat()
        if path.is_symlink():
            content = str(path.readlink())
        elif path.is_file():
            content = sha256(path.read_bytes()).hexdigest()
        else:
            content = ""
        found[str(path.relative_to(folder))] = f"{info.st_mode}:{info.st_ino}:{info.st_mtime_ns}:{content}"
    return found


def _stamp_delivery(
    put: Callable[[str, dict[str, object]], Path], clock: StepClock, to: str, msg: dict[str, object]
) -> Path:
    path = put(to, msg)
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


class _Frames:
    def __init__(self) -> None:
        self.lines: deque[str] = deque()

    def write(self, text: str) -> int:
        self.lines.append(text)
        return len(text)

    def flush(self) -> None:
        pass

    def readline(self) -> str:
        return self.lines.popleft() if self.lines else ""


class _Requests:
    def __init__(self, server: _Server) -> None:
        self.server = server

    def write(self, text: str) -> int:
        reply = self.server.handle(object_data(json.loads(text)))
        if reply is not None:
            self.server.write(reply)
        return len(text)

    def flush(self) -> None:
        pass


class _Screen(StringIO):
    def __init__(self, window: MemoryHerdr, address: str) -> None:
        super().__init__()
        self.window, self.address = window, address

    def write(self, text: str) -> int:
        self.window.write(self.address, text)
        return len(text)


@dataclass(frozen=True)
class _Session:
    server: _Server
    play: PlayRunner

    def step(self) -> int:
        h = self.server.hub
        h.refresh_session()
        h.permission_pass()
        pending = h.take_pending()
        messages = cast(int, h.dispatch.run_once())
        if h.channel:
            h.relay_pass()
        return pending + messages + self.play.step_pushes() + self.play.step_cues()


class _Tour:
    def __init__(self, selected: Place, root: Path, env: dict[str, str]) -> None:
        self.directory = selected.home.parent
        self.place, self.root, self.env = selected, root, env
        self.clock, self.poll = StepClock(), StepClock()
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
        frames = _Frames()
        server = import_module("hubtools.server").Server(self._hub(plan), out=frames)
        deps = StandinEnv(
            self.clock.now, self.clock.advance, _Screen(self.window, terminal.terminal), _refuse_command, lambda: None
        )
        play = attach_session(replace(plan, channels=False), (frames, _Requests(server)), deps)
        self.sessions[terminal.terminal] = _Session(server, play)
        play.step_first(plan.first)

    def close(self, address: str) -> None:
        """End the play and unregister before the terminal disappears."""
        if session := self.sessions.pop(address, None):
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

    def _answer(self, title: str, choice: str) -> None:
        attention = import_module("attention")
        matches = [item for item in self.items("open") if title in string(item["title"])]
        if len(matches) != 1:
            raise ValueError(f"expected one open demo item matching {title!r}")
        self.token_path.parent.mkdir(exist_ok=True)
        token = attention.read_token(attention.make_token(self.token_path))
        if not attention.panel_ok(token, self.token_path):
            raise ValueError("invalid demo panel token")
        attention.respond(
            self.place.home,
            self.queue,
            string(matches[0]["id"]),
            {"choice": choice},
            drop=False,
            via="panel",
            herdr=self.window,
            spool=self.spool,
            now=datetime.fromtimestamp(self.clock.now(), tz=timezone.utc),
            panel_token=token,
            panel_token_path=self.token_path,
        )

    def cue(self, beat: Beat) -> None:
        """Deliver each beat input and settle before the next input."""
        for cue in beat.cue:
            if cue["op"] == "owner_answer":
                self._answer(string(cue["title_contains"]), string(cue["choice"]))
            elif cue["op"] == "advance_clock":
                self.clock.advance(seconds(cue["seconds"]))
            else:
                self.sequence += 1
                name, role = name_token(cue["name"]), name_token(cue["agent"])
                if not any(session.play.spec.role == role for session in self.sessions.values()):
                    raise ValueError(f"no running play for {role}")
                write_cue(self.directory, CueFile(f"{self.sequence:04d}-{name}", role, name, beat.id, self.clock.now()))
            self.settle()


def _refuse_command(argv: list[str], _directory: Path) -> ToolReply:
    raise ValueError(f"this tour does not run subprocess commands from plays: {argv[0]}")


@dataclass(frozen=True)
class TourReport:
    """The ordered beat results and failure details."""

    passed: tuple[str, ...]
    failed: tuple[str, ...]

    @property
    def ok(self) -> bool:
        """Whether all selected beats passed."""
        return not self.failed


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


def _play_beats(tour: _Tour, beats: list[Beat], ctx: CheckContext, out: IO[str]) -> TourReport:
    passed, failed = [], []
    for beat in beats:
        try:
            tour.cue(beat)
            problems = verify_after(beat, ctx)
        except (OSError, RuntimeError, TypeError, ValueError, EOFError) as exc:
            problems = [str(exc)]
        if leaks := ctx.guard_leaks():
            problems.append(f"guard called: {', '.join(leaks)}")
        if problems:
            failed.append(beat.id)
            out.write(f"FAIL {beat.id}: {'; '.join(problems)}\n")
        else:
            passed.append(beat.id)
            out.write(f"PASS {beat.id}: {beat.see}\n")
    return TourReport(tuple(passed), tuple(failed))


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
        return _play_beats(tour, beats, checks, out)
