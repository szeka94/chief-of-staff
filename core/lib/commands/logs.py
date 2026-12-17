"""Read the debug trace: every agent's tool calls and Herdr's events, merged in time order."""

from __future__ import annotations

import json
import re
from argparse import ArgumentParser, Namespace
from datetime import datetime
from pathlib import Path
from typing import TextIO

import debug_trace

NAME = "logs"
HELP = "the debug trace: agents' tool calls and Herdr events (docs/DEBUGGING.md)"
_MAIN = {
    "Bash": "command",
    "Read": "file_path",
    "Edit": "file_path",
    "Write": "file_path",
    "Glob": "pattern",
    "Grep": "pattern",
    "Skill": "skill",
    "WebFetch": "url",
    "Agent": "description",
    "Task": "description",
}


def arguments(parser: ArgumentParser) -> None:
    """Filters; with none, the last 30 minutes of agent events."""
    parser.add_argument("--since", default="30m", help="10m, 2h, 1d or an ISO time (default 30m)")
    parser.add_argument("--agent", "-a", help="who (manager, im:shop, agent:shop), terminal (t42) or session id prefix")
    parser.add_argument("--tool", help="tool name regex (Bash, mcp__cos__.*)")
    parser.add_argument("--ev", help="event prefix (tool.fail, prompt, session, hc.finished, app.errors)")
    parser.add_argument("--herdr", action="store_true", help="add Herdr's terminal events and window errors")
    parser.add_argument("--only-herdr", action="store_true", help="Herdr's events only")
    parser.add_argument("--errors", action="store_true", help="failures only: tool.fail, non-zero exits, window errors")
    parser.add_argument("-n", type=int, default=200, help="the last N lines (default 200; 0: all)")
    parser.add_argument("--json", action="store_true", help="the raw records")
    parser.add_argument("--path", action="store_true", help="say where the files are and whether tracing is on")


def _matches(row: debug_trace.Record, args: Namespace) -> bool:
    if args.agent:
        a = args.agent
        if not (a in str(row.get("who", "")) or row.get("term") == a or str(row.get("sid", "")).startswith(a)):
            return False
    if args.tool and not re.search(args.tool, str(row.get("tool", ""))):
        return False
    if args.ev and not str(row.get("ev", "")).startswith(args.ev):
        return False
    if args.errors:
        ev = row.get("ev")
        return (
            ev == "tool.fail"
            or (ev == "app.errors" and bool(row.get("errors")))
            or (ev == "hc.finished" and row.get("exit_code") not in (0, None))
            or ev == "notify"
        )
    return True


def _detail(row: debug_trace.Record, started: dict[str, datetime]) -> str:
    ev = row.get("ev", "")
    if ev == "tool.pre":
        data = row.get("in") or {}
        key = _MAIN.get(str(row.get("tool")))
        main = data.get(key) if key and isinstance(data, dict) else None
        return str(main) if isinstance(main, str) else json.dumps(data, ensure_ascii=False)
    if ev in ("tool.ok", "tool.fail"):
        took = ""
        if str(row.get("id")) in started:
            ms = (datetime.fromisoformat(str(row["t"])) - started[str(row["id"])]).total_seconds() * 1000
            took = f"{ms:.0f}ms "
        return took + (str(row.get("err")) if ev == "tool.fail" else json.dumps(row.get("out", {})))
    skip = {"t", "ev", "who", "term", "sid", "sub", "tool", "id", "_kind", "seq"}
    return " ".join(
        f"{k}={json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v}"
        for k, v in row.items()
        if k not in skip
    )


def run(args: Namespace, _root: Path, home: Path, out: TextIO, *, err: TextIO) -> int:
    """Print the matching records, oldest first."""
    if args.path:
        state = "on" if debug_trace.enabled(home) else "off"
        out.write(f"trace {state}: {debug_trace.log_dir()}\n")
        return 0
    try:
        since = debug_trace.parse_since(args.since)
    except ValueError:
        err.write(f"cos logs: --since {args.since!r}: use 10m, 2h, 1d or an ISO time\n")
        return 1
    kinds = ["herdr"] if args.only_herdr else (["agents", "herdr"] if args.herdr or args.errors else ["agents"])
    rows = [r for r in debug_trace.read(kinds, since) if _matches(r, args)]
    if args.n:
        rows = rows[-args.n :]
    started: dict[str, datetime] = {}
    for row in debug_trace.read(["agents"], since) if not args.only_herdr else ():
        if row.get("ev") == "tool.pre" and row.get("id"):
            started[str(row["id"])] = datetime.fromisoformat(str(row["t"]))
    for row in rows:
        if args.json:
            row.pop("_kind", None)
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            continue
        who = row.get("who") or "herdr"
        sub = f" [{row['sub']}]" if row.get("sub") else ""
        tool = f" {row['tool']}" if row.get("tool") else ""
        when = str(row["t"])[11:23]
        out.write(f"{when} {who} {row.get('term', '')}{sub} {row.get('ev')}{tool} {_detail(row, started)}\n")
    if not rows and not debug_trace.enabled(home):
        err.write("cos logs: nothing, and the trace is off (manager.toml [debug] trace = true)\n")
    return 0
