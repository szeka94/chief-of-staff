"""An initiative's stack health: each command part's own health check and its recent log lines.

The checks are the initiative's own read-only commands from initiative.toml (`health`, `logs`);
a part that runs in a tab and has no `logs` command shows the last lines of its tab instead.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

ERROR = re.compile(r"\b(error|errors|exception|traceback|fatal|panic|failed|failure|critical)\b", re.IGNORECASE)
LINES = 20
MAX_LINES = 200
QUOTE = 120  # characters of a health check's last line kept in its summary


@dataclass(frozen=True)
class Probe:
    """What one command part offers to look at its health."""

    name: str
    folder: Path
    env: dict[str, str]
    health: str = ""
    logs: str = ""
    terminal: str = ""  # its live tab's terminal, when it runs in one
    tab: str = ""


Run = Callable[[str, Path, dict[str, str]], "tuple[int | None, str]"]  # exit (None: timed out), output
Read = Callable[[str, int], str]  # a terminal's last lines; RuntimeError when it can't be read


def last_lines(text: str, count: int) -> list[str]:
    """The last `count` non-blank lines, trailing space trimmed."""
    lines = [line.rstrip() for line in text.splitlines() if line.strip()]
    return lines[-count:] if count > 0 else []


def _health(probe: Probe, run: Run) -> str:
    code, out = run(probe.health, probe.folder, probe.env)
    last = (last_lines(out, 1) or [""])[0][:QUOTE]
    said = f' · "{last}"' if last else ""
    if code is None:
        return f"  {probe.name}: UNHEALTHY (its health check timed out)"
    if code != 0:
        return f"  {probe.name}: UNHEALTHY (exit {code}){said}"
    return f"  {probe.name}: healthy{said}"


def _tail(name: str, where: str, lines: list[str], count: int) -> list[str]:
    errors = sum(bool(ERROR.search(line)) for line in lines)
    head = f"  {name}: {where}, last {count} lines · {errors} error line{'' if errors == 1 else 's'}"
    return [head, *(f"    | {line}" for line in lines)] if lines else [f"  {name}: {where}: nothing printed"]


def _logs(probe: Probe, run: Run, read: Read, count: int) -> list[str]:
    if probe.logs:
        code, out = run(probe.logs, probe.folder, probe.env)
        if code is None:
            return [f"  {probe.name}: its logs command timed out"]
        lines = last_lines(out, count)
        if code != 0:
            return [f"  {probe.name}: its logs command failed (exit {code})", *(f"    | {x}" for x in lines[-3:])]
        return _tail(probe.name, "logs", lines, count)
    if probe.terminal:
        try:
            screen = read(probe.terminal, count)
        except RuntimeError as exc:  # Herdr may refuse; the rest of the report still stands
            return [f"  {probe.name}: tab {probe.tab} can't be read: {exc}"]
        return _tail(probe.name, f"tab {probe.tab}", last_lines(screen, count), count)
    return []


def report(probes: Iterable[Probe], run: Run, read: Read, *, lines: int = LINES) -> list[str]:
    """Health lines, then log tails, for every command part; a hint for parts with neither."""
    count = max(1, min(MAX_LINES, lines))
    probes = list(probes)
    out = ["health:"]
    out += [_health(p, run) for p in probes if p.health]
    for probe in probes:
        out += _logs(probe, run, read, count)
    bare = [p.name for p in probes if not (p.health or p.logs or p.terminal)]
    if bare:
        out.append(
            "  no health check or logs for: "
            + ", ".join(bare)
            + ' (add health = "<cmd>" or logs = "<cmd>" to the part in initiative.toml)'
        )
    if not probes:
        out.append("  no command parts to check")
    return out
