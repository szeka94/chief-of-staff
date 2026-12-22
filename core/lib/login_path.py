"""The PATH of the owner's login shell, for the commands `cos` runs on their behalf.

Herdr and the hub may be started at boot by a service manager, whose PATH lacks what the owner's
shell files add (nvm, a language's own bin folder). A stack CLI started from there misses tools
that work in the owner's terminal. So a command part gets the PATH a new login shell builds, asked
of the shell itself: nothing here knows about any tool, and an upgrade needs no edit.

Only PATH is taken, never the rest of the shell's environment. What this process has on its own
PATH and the shell does not (an active virtualenv, a wrapper folder) stays in front.

Python 3.9+, standard library only.
"""

from __future__ import annotations

import contextlib
import os
import pwd
import signal
import subprocess
import tempfile
import threading
from collections.abc import Mapping
from pathlib import Path

import clock

TIMEOUT = 10.0  # s: a shell file that waits for something must not hold up a start
KEEP = 600.0  # s: how long an answer is reused, so a long-lived hub sees an upgraded tool
BASE = "/usr/local/bin:/usr/bin:/bin"  # what the shell starts from, so that its answer is its own
MARK = "@@cos-login-path@@"  # around the answer: shell files print greetings
PASSED = ("HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "ZDOTDIR", "XDG_CONFIG_HOME", "XDG_RUNTIME_DIR")

_lock = threading.Lock()
_kept: dict[tuple[str, str], tuple[float, str]] = {}


def _shell(env: Mapping[str, str]) -> str:
    if env.get("SHELL"):
        return env["SHELL"]
    try:
        return pwd.getpwuid(os.getuid()).pw_shell
    except KeyError:
        return ""


def _ask(shell: str, env: Mapping[str, str], timeout: float) -> str:
    """The PATH a login, interactive shell ends up with; "" when it doesn't say."""
    asked = {k: env[k] for k in PASSED if k in env}
    asked.update({"SHELL": shell, "TERM": "dumb", "PATH": BASE})
    command = f"printf '\\n{MARK}%s{MARK}\\n' \"$PATH\""
    # A file, not a pipe: a daemon the shell files start would hold a pipe open. A session of its
    # own: an interactive shell would otherwise take the terminal from the command that asked.
    with tempfile.TemporaryFile() as out:
        try:
            proc = subprocess.Popen(
                [shell, "-ilc", command],
                env=asked,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except OSError:
            return ""
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
            return ""
        out.seek(0)
        said = out.read().decode("utf-8", errors="replace").partition(MARK)[2]
    path, end, _ = said.partition(MARK)
    return path if end else ""


def read(env: Mapping[str, str], *, timeout: float = TIMEOUT) -> str:
    """The login shell's PATH, reused for KEEP seconds; "" when the shell gives none."""
    shell = _shell(env)
    if not shell:
        return ""
    key = (shell, env.get("HOME", ""))
    with _lock:
        now = clock.monotonic()
        kept = _kept.get(key)
        if kept is None or now - kept[0] > KEEP:
            kept = (now, _ask(shell, env, timeout))
            _kept[key] = kept
        return kept[1]


def merged(ambient: str, login: str) -> str:
    """The login PATH, with this process's own extra folders in front; ambient when nothing is missing."""
    ours = [p for p in ambient.split(os.pathsep) if p]
    theirs = list(dict.fromkeys(p for p in login.split(os.pathsep) if Path(p).is_absolute()))
    if set(theirs) <= set(ours):
        return ambient
    return os.pathsep.join([p for p in ours if p not in theirs] + theirs)


def part_env(own: Mapping[str, str], env: Mapping[str, str]) -> dict[str, str]:
    """A command part's extra environment: its own, plus the owner's PATH unless it sets one."""
    if "PATH" in own:
        return dict(own)
    ambient = env.get("PATH", "")
    path = merged(ambient, read(env))
    return dict(own) if path == ambient else {**own, "PATH": path}
