"""The voice folder, and the processes voice starts and no longer owns: recorders, players, reapers.

Each recording or reply has a folder of its own in the private folder (`rec-…`, `say-…`) with its
audio and a state file naming the process that writes or plays it. A process is signalled only while
its command line still names that folder, so a pid reused by something else is never touched.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
from collections.abc import Sequence
from pathlib import Path

from chat.voice import VoiceError
from chat.voice.clock import Machine

STATE = "state.json"
STOP_WAIT = 3.0  # seconds a recorder gets to finish its file
PRIVATE = 0o700
_ZOMBIE = re.compile(r"^State:\s*Z", re.MULTILINE)


def private(machine: Machine) -> Path:
    """The private folder for audio, made with mode 0700 and checked to be the owner's alone."""
    root = machine.runtime
    root.mkdir(mode=PRIVATE, parents=True, exist_ok=True)
    st = root.lstat()
    if root.is_symlink() or not root.is_dir() or st.st_uid != machine.uid:
        raise VoiceError(f"{root} is not a private folder of yours: no audio is written there")
    if st.st_mode & 0o077:
        root.chmod(PRIVATE)
    return root


def folders(root: Path, kind: str) -> list[Path]:
    """The recordings (`rec`) or replies (`say`) in the private folder, oldest name first."""
    return sorted(p for p in root.glob(f"{kind}-*") if p.is_dir() and not p.is_symlink())


def state(folder: Path) -> dict[str, object]:
    """A folder's state file; {} when there is none yet."""
    try:
        data = json.loads((folder / STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_state(folder: Path, data: dict[str, object]) -> None:
    """Record which process works in this folder, and since when."""
    (folder / STATE).write_text(json.dumps(data), encoding="utf-8")


def discard(folder: Path) -> None:
    """Delete a recording's or a reply's folder, audio and all."""
    shutil.rmtree(folder, ignore_errors=True)


def alive(pid: object, marker: str) -> bool:
    """Whether `pid` still runs a program whose command line names `marker` (its folder)."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    proc = Path(f"/proc/{pid}")
    if not proc.is_dir():
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        return True
    try:
        cmdline = (proc / "cmdline").read_bytes().decode("utf-8", "replace")
        status = (proc / "status").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return not _ZOMBIE.search(status) and marker in cmdline


def end(pid: object, marker: str, machine: Machine, wait: float = STOP_WAIT) -> None:
    """Ask a process to finish (SIGINT: a recorder writes its file's header), then insist."""
    if not isinstance(pid, int):
        return
    for sig, patience in ((signal.SIGINT, wait), (signal.SIGTERM, 1.0), (signal.SIGKILL, 0.5)):
        if not alive(pid, marker):
            return
        try:
            os.kill(pid, sig)
        except OSError:
            return
        stop_at = machine.monotonic() + patience
        while machine.monotonic() < stop_at and alive(pid, marker):
            machine.sleep(0.05)


def detached(argv: Sequence[str], log: Path | None = None) -> subprocess.Popen[bytes]:
    """A process that outlives this one: a session of its own, and no pipe back to the window's call."""
    if log is None:
        return subprocess.Popen(
            list(argv),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    with log.open("wb") as err:
        return subprocess.Popen(
            list(argv), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err, start_new_session=True
        )
