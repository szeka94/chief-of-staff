"""Run window commands with one isolated place and injectable process effects."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Protocol

from .model import MachineContext, object_data
from .preflight import ResolvedDemo, scrubbed_env

READY_WAIT = 30
POLL = 0.2


class RunProc(Protocol):
    """One foreground command or detached application launch."""

    def __call__(
        self, argv: list[str], env: Mapping[str, str], folder: Path, *, detach: bool = False
    ) -> subprocess.CompletedProcess[str]:
        """Run with the provided environment and working folder."""


def run_proc(
    argv: list[str], env: Mapping[str, str], folder: Path, *, detach: bool = False
) -> subprocess.CompletedProcess[str]:
    """Run a command without handing it the caller's terminal or environment."""
    if detach:
        subprocess.Popen(
            argv,
            env=env,
            cwd=folder,
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return subprocess.CompletedProcess(argv, 0, "", "")
    return subprocess.run(
        argv,
        env=env,
        cwd=folder,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=READY_WAIT,
        check=False,
    )


@dataclass(frozen=True)
class WindowDeps:
    """The caller's machine view, runner, wall clock, wait and streams."""

    ctx: MachineContext
    run_proc: RunProc
    clock: Callable[[], float]
    sleep: Callable[[float], None]
    stdin: IO[str]
    out: IO[str]


def window_env(resolved: ResolvedDemo, ctx: MachineContext) -> dict[str, str]:
    """Extend the demo place environment for the core and the desktop app."""
    env = scrubbed_env(resolved, ctx)
    directory = resolved.marker.directory
    return {
        **env,
        "PATH": f"{directory / 'bin'}:{env.get('PATH', '/usr/local/bin:/usr/bin:/bin')}",
        "XDG_CONFIG_HOME": str(directory / "os-home/.config"),
        "XDG_DATA_HOME": str(directory / "os-home/.local/share"),
        "HERDR_APP_NO_UPDATE": "1",
        "HERDR_TELEMETRY": "0",
        "DO_NOT_TRACK": "1",
        "HERDR_APP_NO_SOUND": "1",
    }


class Window:
    """The command wire for a resolved demo; callers check ownership first."""

    def __init__(self, resolved: ResolvedDemo, deps: WindowDeps) -> None:
        self.resolved = resolved
        self.deps = deps
        self.directory = resolved.marker.directory
        self.env = window_env(resolved, deps.ctx)

    def call(self, *args: str, check: bool = True, detach: bool = False) -> subprocess.CompletedProcess[str]:
        """Pass a fresh copy of the place environment to every command."""
        result = self.deps.run_proc(list(args), dict(self.env), self.directory, detach=detach)
        if check and result.returncode:
            raise ValueError(f"{Path(args[0]).name} {args[1] if len(args) > 1 else ''} failed ({result.returncode})")
        return result

    def script(self, name: str, *args: str) -> str:
        """Call a framework CLI from the code tree, not an ambient launcher."""
        return self.call("python3", str(self.deps.ctx.root / "core/bin" / name), *args).stdout

    def status(self) -> bool:
        """Whether the demo window control endpoint responds."""
        return self.call("herdr-app", "status", check=False).returncode == 0

    def do(self, command: str, **props: object) -> dict[str, object]:
        """Send a typed Herdr action without shell expansion."""
        result = self.call("herdr-app", "do", command, json.dumps(props, ensure_ascii=False))
        reply = object_data(json.loads(result.stdout or "{}"))
        if reply.get("error"):
            raise ValueError(f"Herdr refused {command}: {reply['error']}")
        return reply

    def spaces(self) -> list[dict[str, object]]:
        """Read the live demo window document without querying another core."""
        result = self.call("herdr-app", "ls")
        return objects(object_data(json.loads(result.stdout)).get("spaces"))

    def wait(self, predicate: Callable[[], bool], why: str, *, timeout: float = READY_WAIT) -> None:
        """Wait with injected time, or report which demo effect did not arrive."""
        deadline = self.deps.clock() + timeout
        while not predicate():
            if self.deps.clock() >= deadline:
                raise ValueError(why)
            self.deps.sleep(POLL)


def objects(value: object) -> list[dict[str, object]]:
    """Require a list of Herdr records."""
    if not isinstance(value, list):
        raise TypeError("expected a Herdr list")
    return [object_data(row) for row in value]
