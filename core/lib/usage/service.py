"""Build the usage report for a manager's home: the one entry the CLI and the hub tool call."""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

import debug_trace
import hub
import instance
from usage import ledger, places, report, scan

PLACES_CACHE = "places-v1.json"


@dataclass(frozen=True)
class Ask:
    """What is asked: a window (or a date to start from), and one initiative or all."""

    window: str = "7d"
    since: str = ""
    initiative: str = ""


class CachedFolders:
    """hub.Folders, each folder's answer kept beside the index.

    The cache holds while the initiatives' folders stay the same, so a worktree's git lookup runs
    once, not on every call.
    """

    def __init__(self, home: Path, folder: Path) -> None:
        roots = {name: [ini.folder, *ini.repos] for name, ini in hub.initiatives(home).items()}
        named = {k: [str(p) for p in v] for k, v in sorted(roots.items())}
        self.key = hashlib.sha256(json.dumps(named).encode()).hexdigest()
        self.folders = hub.Folders(roots)
        self.path = folder / PLACES_CACHE
        self.known: dict[str, str] = {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = None
        if isinstance(data, dict) and data.get("key") == self.key and isinstance(data.get("places"), dict):
            self.known = {str(k): str(v) for k, v in data["places"].items()}
        self.changed = False

    def __call__(self, cwd: str) -> str:
        """The initiative this folder belongs to, or ""."""
        if cwd not in self.known:
            self.known[cwd] = self.folders.initiative([cwd])
            self.changed = True
        return self.known[cwd]

    def save(self) -> None:
        """Keep what was learned for the next call."""
        if not self.changed:
            return
        tmp = self.path.with_name(f".{self.path.name}.{os.getpid()}")
        try:
            tmp.write_text(json.dumps({"key": self.key, "places": self.known}), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass
        finally:
            tmp.unlink(missing_ok=True)


def records(
    home: Path, folders: Callable[[str], str], labeled: Mapping[str, Mapping[str, str]], env: Mapping[str, str]
) -> places.Records:
    """Everything the hub and the framework recorded about who each session was."""
    return places.Records(
        home=home,
        ims=instance.initiative_managers(home),
        folders=folders,
        ledger=ledger.read(home),
        agents=places.agent_records(home),
        jobs=places.job_records(home),
        trace=places.trace_identities(debug_trace.log_dir() / "sessions"),
        live=places.live_sessions(labeled),
        tickets=places.ticket_ids(scan.state_home(env), sorted(set(hub.known(home)))),
    )


def _missing(recs: places.Records, start: float, seen: set[str]) -> int:
    """Count the pi and Codex agents closed in the window whose logs held no usage: unknown."""
    count = 0
    for session, rec in recs.agents.items():
        closed = rec.get("closed_at")
        when = float(closed) if isinstance(closed, (int, float)) else 0.0
        if rec.get("harness") in (scan.PI, scan.CODEX) and when >= start and session not in seen:
            count += 1
    return count


def collect(
    home: Path, env: Mapping[str, str], now: float, ask: Ask, labeled: Mapping[str, Mapping[str, str]]
) -> report.Report:
    """The report for what is asked (usage/report.py).

    The harnesses' folders and the index's come from `env` (CLAUDE_CONFIG_DIR, PI_CODING_AGENT_DIR,
    CODEX_HOME, COS_USAGE_DIR); `labeled` is the live registry, when Herdr is up.
    """
    start, said = report.window_start(ask.window, ask.since, now)
    folder = scan.state_dir(env)
    logs = scan.update(start, scan.Roots.from_env(env), folder)
    cached = CachedFolders(home, folder)
    recs = records(home, cached, labeled, env)

    def where(log: scan.Log) -> places.Place:
        return places.place(log.session, log.cwd, log.agent, recs)

    found = report.sessions(logs, start, where)
    cached.save()
    rows = list(found.values()) + report.background_sessions(places.background_usage(home), start)
    return report.build(rows, said, start, ask.initiative, _missing(recs, start, set(found)))
