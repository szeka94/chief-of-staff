"""Adapt a terminal and a child process to the stand-in's line streams."""

from __future__ import annotations

import json
import os
import subprocess
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from queue import Empty, Queue
from select import select
from threading import Thread
from typing import IO

from .mcp_client import ToolReply
from .model import TerminalPlace, object_data, string
from .play import scoped_path
from .standin import StandinEnv, parse_launch, prepare_bridge, run_session, window_env


@dataclass(frozen=True)
class TerminalIO:
    """The caller's terminal, directory and clock, supplied by the executable."""

    folder: Path
    stdin: IO[str]
    stdout: IO[str]
    clock: Callable[[], float]
    sleep: Callable[[float], None]


class _HubLines:
    def __init__(self, stream: IO[str]) -> None:
        self.lines: Queue[str] = Queue()
        self.closed = False
        Thread(target=self._read, args=(stream,), daemon=True).start()

    def _read(self, stream: IO[str]) -> None:
        try:
            for line in stream:
                self.lines.put(line)
        finally:
            self.lines.put("")

    def readline(self) -> str:
        """Read a response to a request, or EOF."""
        return self.lines.get(timeout=30)

    def poll(self) -> str:
        """Return buffered frames without blocking playback."""
        try:
            line = self.lines.get_nowait()
        except Empty:
            return ""
        if not line:
            self.closed = True
        return line


class _TypedLines:
    def __init__(self, stream: IO[str]) -> None:
        self.fd = stream.fileno()
        self.pending = deque[bytes]()
        self.partial = b""
        self.closed = False

    def _read(self) -> None:
        if not select([self.fd], [], [], 0)[0]:
            return
        chunk = os.read(self.fd, 4096)
        if not chunk:
            self.closed = True
            if self.partial:
                self.pending.append(self.partial)
            return
        *lines, self.partial = (self.partial + chunk).split(b"\n")
        self.pending.extend(lines)

    def poll(self) -> str | None:
        """Return a line, an empty poll or None when the terminal closes."""
        if not self.pending and not self.closed:
            self._read()
        if self.pending:
            return self.pending.popleft().decode("utf-8", errors="replace").rstrip("\r")
        return None if self.closed else ""


def _objects(value: object) -> list[dict[str, object]]:
    if not isinstance(value, list):
        raise TypeError("invalid Herdr window response")
    return [object_data(item) for item in value]


def _lookup(data: dict[str, object], terminal: str, folder: Path) -> TerminalPlace:
    for space in _objects(data.get("spaces")):
        for tab in _objects(space.get("tabs", [])):
            for item in _objects(tab.get("terminals", [])):
                if item.get("terminal") == terminal:
                    cwd = Path(string(item.get("cwd") or tab.get("folder") or folder.as_posix()))
                    return TerminalPlace(terminal, string(space.get("name")), string(tab.get("name")), folder / cwd)
    raise ValueError("HC_TERMINAL_ID is not in the demo window")


def _run_play_command(
    argv: list[str],
    demo_dir: Path,
    root: Path,
    env: Mapping[str, str],
) -> ToolReply:
    scripts = {"cos": "cos.py", "cos-bus": "cos-bus.py", "specialist": "specialist.py"}
    script = root / "core" / "bin" / scripts[argv[0]]
    command = ["python3", str(script), *argv[1:]]
    result = subprocess.run(command, cwd=demo_dir, env=env, capture_output=True, text=True, check=False)
    return ToolReply(result.stdout + result.stderr, is_error=result.returncode != 0)


def launch_process(argv: Sequence[str], env: Mapping[str, str], root: Path, terminal: TerminalIO) -> int:
    """Locate this tab, launch the checked hub and run against its pipes."""
    value, address = env.get("COS_DEMO_DIR"), env.get("HC_TERMINAL_ID")
    if not value or not Path(value).is_absolute() or not address:
        raise ValueError("a scripted stand-in needs COS_DEMO_DIR and HC_TERMINAL_ID")
    demo_dir = Path(value).resolve()
    clean = window_env(demo_dir, env)
    folder = scoped_path(demo_dir, terminal.folder)
    window = subprocess.run(
        ["herdr-app", "ls"], cwd=folder, env=clean, capture_output=True, text=True, check=True, timeout=30
    )
    found = _lookup(object_data(json.loads(window.stdout)), address, folder)
    plan = parse_launch(argv, env, demo_dir, root, place_info=found)
    prepare_bridge(plan)
    with subprocess.Popen(
        plan.command,
        cwd=plan.place_info.folder,
        env=plan.env,
        text=True,
        encoding="utf-8",
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as child:
        if child.stdin is None or child.stdout is None:
            raise RuntimeError("hub needs stdin and stdout pipes")
        reader = _HubLines(child.stdout)
        typed = _TypedLines(terminal.stdin)

        def next_line() -> str | None:
            return None if reader.closed else typed.poll()

        def run(args: list[str], directory: Path) -> ToolReply:
            return _run_play_command(args, directory, root, clean)

        deps = StandinEnv(terminal.clock, terminal.sleep, terminal.stdout, run, next_line, reader.poll)
        try:
            return run_session(plan, (reader, child.stdin), deps)
        except Empty as exc:
            raise ValueError("hub did not reply on its MCP stream") from exc
        finally:
            child.stdin.close()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
