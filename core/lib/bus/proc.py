"""The child process boundary shared by bus programs."""

from __future__ import annotations

import json
import os
import signal
import subprocess
from collections.abc import Mapping, Sequence
from contextlib import suppress
from pathlib import Path
from typing import NamedTuple, Protocol

_BASE = frozenset(
    {
        "PATH",
        "HOME",
        "USER",
        "LOGNAME",
        "LANG",
        "LC_ALL",
        "TZ",
        "TMPDIR",
        "SYSTEMROOT",
        "PYTHONPATH",
        "PYTHONIOENCODING",
        "COVERAGE_PROCESS_START",
        "COS_HUB_DIR",
        "HERDR_HOME",
        "HERDR_APP_HOME",
        "HC_SESSION",
        "XDG_RUNTIME_DIR",
    }
)


class ProcResult(NamedTuple):
    """Captured output and termination status for a child program."""

    returncode: int
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False


class ProcRunner(Protocol):
    """An injectable implementation of the process boundary."""

    def __call__(
        self, argv: Sequence[str], stdin_obj: Mapping[str, object], *, env: Mapping[str, str], timeout: float, cwd: Path
    ) -> ProcResult:
        """Run a child with explicit wire input and process context."""
        ...


def build_env(
    base_env: Mapping[str, str], secrets: Sequence[str], *, extra: Mapping[str, str] | None = None
) -> dict[str, str]:
    """Export only the safe base, explicitly declared secrets and injected overrides."""
    result = {key: base_env[key] for key in _BASE.union(secrets) if key in base_env}
    if extra is not None:
        result.update(extra)
    return result


def run(
    argv: Sequence[str], stdin_obj: Mapping[str, object], *, env: Mapping[str, str], timeout: float, cwd: Path
) -> ProcResult:
    """Send one JSON line and capture output, killing the child's process group on timeout."""
    line = (json.dumps(dict(stdin_obj), allow_nan=False) + "\n").encode()
    with subprocess.Popen(
        argv,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        cwd=cwd,
        start_new_session=True,
    ) as child:
        timed_out = False
        try:
            stdout, stderr = child.communicate(line, timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            with suppress(ProcessLookupError):
                os.killpg(child.pid, signal.SIGKILL)
            stdout, stderr = child.communicate()
    return ProcResult(
        child.returncode, stdout.decode("utf-8", "surrogateescape"), stderr.decode(errors="replace"), timed_out
    )
