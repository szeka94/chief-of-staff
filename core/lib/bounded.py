"""Run a command that may never end or never stop printing: only its last output is kept, and a limit ends it."""

from __future__ import annotations

import contextlib
import os
import secrets
import select
import signal
import subprocess
from collections.abc import Mapping
from pathlib import Path

import clock

MARK = "COS_BOUNDED"
CHUNK = 65536
PASSES = 20  # over the process list: one may start another while it is read


def end_marked(name: str, value: str) -> None:
    """End every process with this variable: what a command started may have left its group."""
    mark = f"{name}={value}\0".encode()
    for _ in range(PASSES):
        found = []
        for path in Path("/proc").glob("[0-9]*/environ"):
            with contextlib.suppress(OSError):  # not the owner's, or gone
                if mark in path.read_bytes():
                    found.append(int(path.parent.name))
        for pid in found:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
        if not found:
            return


def _read(shell: subprocess.Popen[bytes], until: float, keep: int, most: int) -> bytes | None:
    """The last `keep` bytes it prints; None at a limit."""
    if shell.stdout is None:
        return b""
    wait, tail, seen = select.poll(), b"", 0
    wait.register(shell.stdout, select.POLLIN)
    while seen <= most and wait.poll(max(0.0, until - clock.monotonic()) * 1000):
        chunk = os.read(shell.stdout.fileno(), CHUNK)
        if not chunk:
            return tail
        seen += len(chunk)
        tail = (tail + chunk)[-keep:]
    return None


def output(
    command: str, folder: Path, env: Mapping[str, str], *, timeout: float, keep: int, most: int
) -> tuple[int | None, bytes]:
    """How a shell command ended, and the last `keep` bytes it printed, errors too.

    After `timeout` seconds or `most` bytes it is ended with all it started, and the first is None. Only a
    process that left both its group and its environment lives on.
    """
    mark, until = secrets.token_hex(16), clock.monotonic() + timeout
    with subprocess.Popen(
        ["/bin/sh", "-c", command],
        cwd=folder,
        env={**env, MARK: mark},
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    ) as shell:
        tail = _read(shell, until, keep, most)
        if tail is not None:
            with contextlib.suppress(subprocess.TimeoutExpired):
                return shell.wait(max(0.0, until - clock.monotonic())), tail
        with contextlib.suppress(ProcessLookupError):
            os.killpg(shell.pid, signal.SIGKILL)
        end_marked(MARK, mark)
    return None, b""
