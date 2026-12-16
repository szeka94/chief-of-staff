#!/usr/bin/env python3
"""Keep the hub on a Claude Code session's current conversation.

    cos-session.py hook --home H
                        a SessionStart hook (any source: a start, /clear, /resume, a compaction):
                        reads the hook's JSON on stdin and records its session_id for the hub of
                        this Herdr terminal (<hub dir>/claude-sessions/<terminal>). The hub moves
                        its cos.session label there, and the chat and `restart` follow. Prints
                        nothing, always exits 0.
    cos-session.py wire [--check] [--home H]
                        add the hook to the manager's and every initiative manager's
                        .claude/settings.json (a .bak-session copy first; nothing else changes)

/clear and /resume start a new conversation without restarting the hub's MCP server, whose
CLAUDE_CODE_SESSION_ID stays the one it started with: without this hook the hub, the chat and
`restart` stay on the old conversation.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1].parent
sys.path.insert(0, str(ROOT / "core" / "lib"))

import hub
import instance

MARK = "cos-session.py"


def hook(stdin: str, home: Path) -> None:
    """Record the session the hook names for this terminal's hub; never fails the session."""
    try:
        payload = json.loads(stdin)
        session = payload.get("session_id") if isinstance(payload, dict) else None
        if not isinstance(session, str):
            return
        at = instance.place_for(home.resolve())
        terminal = at.terminal(os.environ.get("HC_TERMINAL_ID", ""), os.environ)
        if terminal:
            hub.save_session(at.hub_dir, terminal, session)
    except (OSError, ValueError) as exc:
        print(f"cos-session: {exc}", file=sys.stderr)


def entry(command: str) -> dict:
    """The SessionStart entry: no matcher, so every source records the id it starts on."""
    return {"hooks": [{"type": "command", "command": command, "timeout": 10, "async": True}]}


def _targets(home: Path) -> list[tuple[Path, str]]:
    found = [
        (
            home / ".claude" / "settings.json",
            'python3 "$CLAUDE_PROJECT_DIR/core/bin/cos-session.py" hook --home "$CLAUDE_PROJECT_DIR"',
        )
    ]
    for toml in sorted((home / "initiatives").glob("*/manager.toml")):
        text = toml.read_text(encoding="utf-8")
        if 'kind = "initiative"' in text or 'kind="initiative"' in text:
            ini = toml.parent
            found.append(
                (ini / ".claude" / "settings.json", f'python3 "{ini}/core/bin/cos-session.py" hook --home "{ini}"')
            )
    return found


def wire(home: Path, *, check: bool) -> int:
    """Add the hook where it is missing; with check, only say which files still need it."""
    pending = 0
    for path, command in _targets(home):
        if not path.is_file():
            print(f"skip {path}: no settings file")
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        starts = data.setdefault("hooks", {}).setdefault("SessionStart", [])
        if any(MARK in h.get("command", "") for e in starts for h in e.get("hooks", [])):
            print(f"ok   {path}")
            continue
        pending += 1
        if check:
            print(f"todo {path}")
            continue
        starts.append(entry(command))
        backup = path.with_name(path.name + ".bak-session")
        if not backup.exists():
            shutil.copy2(path, backup)
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"wired {path} (backup {backup.name}); new sessions pick it up")
    return 1 if check and pending else 0


def main(argv: list[str]) -> int:
    """Parse the command and run it."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    h = sub.add_parser("hook")
    h.add_argument("--home", type=Path, required=True)
    w = sub.add_parser("wire")
    w.add_argument("--home", type=Path, default=ROOT)
    w.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    if args.cmd == "hook":
        hook(sys.stdin.read(), args.home)
        return 0
    return wire(args.home.resolve(), check=args.check)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
