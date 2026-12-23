#!/usr/bin/env python3
"""Let an initiative's agents work on its own board with no prompt; deletes and other boards ask, empty calls don't run.

    board-gate.py hook --home H
                        a Claude Code PreToolUse hook: reads the call on stdin and answers allow,
                        ask, deny or nothing (core/lib/board.py decides). H is an initiative manager's
                        home (that initiative's board), or the manager's home (the initiative whose
                        folder or repos hold the call's cwd, a worktree counting as its checkout).
                        Never fails a call: on an error of its own it asks for a write with a tool of
                        a board the owner approved, and answers nothing for any other call.
    board-gate.py wire [--check] [--home H] [--user]
                        add the hook to every initiative manager's .claude/settings.json (from the
                        manager's home; from an initiative manager's, to its own), a .bak-board copy
                        first, permissions untouched; --user: to ~/.claude/settings.json instead,
                        for the workers the initiative managers start with their own launchers.
                        --check only says which files still need it (exit 1 when one does).

The board itself is the `[board]` table of the initiative's initiative.toml (docs/GUIDE.md).
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1].parent
sys.path.insert(0, str(ROOT / "core" / "lib"))

import board
import boards
import instance
import paths

MARK = "board-gate.py"
MATCHER = "^mcp__.*"
TIMEOUT = 10
# Whatever goes wrong here, a write must not pass for it.
FAILURES = (
    *(ArithmeticError, AssertionError, AttributeError, ImportError, LookupError, MemoryError, NameError),
    *(OSError, RuntimeError, TypeError, ValueError, subprocess.SubprocessError),
)


def command(home: Path) -> str:
    """The hook's command line for a home."""
    return f'python3 "{home}/core/bin/board-gate.py" hook --home "{home}"'


def _inside(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


def _checkout(cwd: Path) -> Path | None:
    """The main checkout of the git repo cwd is in (a worktree's own, wherever it lives)."""
    r = subprocess.run(
        ["git", "-C", str(cwd), "rev-parse", "--path-format=absolute", "--git-common-dir"],
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    common = Path(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else None
    return common.parent if common is not None and common.name == ".git" else None


def owner(manager: Path, cwd: Path) -> str | None:
    """The initiative whose folder or repos hold cwd, or its checkout: an approved folder first, then the deepest."""
    roots = boards.roots(manager)
    checkout = _checkout(cwd)
    places = [cwd] if checkout is None else [cwd, checkout]
    for approved, place in ((yes, place) for yes in (True, False) for place in places):
        found = [(len(root.parts), name) for noted, name, root in roots if noted == approved and _inside(place, root)]
        if found:
            return max(found)[1]
    return None


def target(home: Path, cwd: Path) -> tuple[Path, str] | None:
    """The manager's home, and an initiative: that of its own home, or in the manager's the one cwd belongs to."""
    inst = instance.load(home)
    if inst.kind == "initiative" and inst.parent is not None:
        return inst.parent, inst.initiative
    name = owner(home, cwd)
    return (home, name) if name else None


def judge(manager: Path, name: str, tool: str, args: dict) -> board.Decision | None:
    """The decision for one call by an initiative's agent; only the approved board allows a write."""
    own, why = boards.standing(manager, name)
    decision = board.decide(own, name, tool, args) if own is not None else None
    if own is None or decision is None or not why or decision.decision != board.ALLOW:
        return decision
    # A read is as free as one anywhere else: the session's own rules decide.
    return None if board.reads(own, tool, args) else board.Decision(board.ASK, why)


def answer(home: Path, call: dict) -> dict | None:
    """Claude Code's PreToolUse output for one call, or None for no decision."""
    tool, args = call.get("tool_name"), call.get("tool_input")
    if not isinstance(tool, str) or not tool.startswith("mcp__") or not isinstance(args, dict):
        return None
    found = target(home, Path(call.get("cwd") or ".").resolve())
    decision = judge(*found, tool, args) if found else None
    if decision is None:
        return None
    return said(decision)


def said(decision: board.Decision) -> dict:
    """The decision in Claude Code's form."""
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": decision.decision,
            "permissionDecisionReason": f"board-gate: {decision.reason}",
        }
    }


def unsure(home: Path, call: object, exc: Exception) -> dict | None:
    """The answer when the gate itself fails: an approved board's tool asks, unless the call only reads."""
    tool, args = (call.get("tool_name"), call.get("tool_input")) if isinstance(call, dict) else (None, None)
    known = [own for place in (home, home.parent.parent) for own in boards.last_approved(place)]
    if not isinstance(tool, str) or all(board.reads(own, tool, args) for own in known if board.covers(own, tool)):
        return None
    return said(board.Decision(board.ASK, f"it couldn't check this call ({type(exc).__name__}: {exc})"))


def hook(home: Path) -> int:
    """Read the call on stdin, print the decision; always exit 0."""
    call = None
    try:
        call = json.load(sys.stdin)
        out = answer(home, call)
    except FAILURES as exc:
        out = unsure(home, call, exc)
    if out is not None:
        print(json.dumps(out))
    return 0


def entry(home: Path) -> dict:
    """The PreToolUse entry the settings carry."""
    return {"matcher": MATCHER, "hooks": [{"type": "command", "command": command(home), "timeout": TIMEOUT}]}


def targets(home: Path, *, user: bool) -> list[tuple[Path, Path]]:
    """(settings file, the home its hook names), one per file to wire."""
    kind = instance.load(home).kind
    if user:
        if kind == "initiative":  # its hook would give that board to every session, wherever it runs
            raise SystemExit(f"board-gate: --user needs the manager's home, not {home}")
        return [(Path.home() / ".claude" / "settings.json", home)]
    if kind == "initiative":
        return [(home / ".claude" / "settings.json", home)]
    homes = [toml.parent for toml in sorted((home / "initiatives").glob("*/manager.toml"))]
    return [(h / ".claude" / "settings.json", h) for h in homes if instance.load(h).kind == "initiative"]


def wired(data: dict) -> bool:
    """Whether settings already run the hook."""
    return any(
        MARK in h.get("command", "") for e in data.get("hooks", {}).get("PreToolUse", []) for h in e.get("hooks", [])
    )


def wire(home: Path, *, check: bool, user: bool) -> int:
    """Add the hook where it is missing; with check, only list those files."""
    pending = 0
    for path, named in targets(home, user=user):
        if not path.is_file():
            print(f"skip {path}: no settings file")
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        if wired(data):
            print(f"ok   {path}")
            continue
        pending += 1
        if check:
            print(f"todo {path}")
            continue
        backup = path.with_name(path.name + ".bak-board")
        if not backup.exists():
            shutil.copy2(path, backup)
        data.setdefault("hooks", {}).setdefault("PreToolUse", []).append(entry(named))
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"wired {path} (backup {backup.name}); new sessions pick it up")
    return 1 if check and pending else 0


def main(argv: list[str] | None = None) -> int:
    """The command line."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    h = sub.add_parser("hook")
    h.add_argument("--home", type=Path, required=True)
    w = sub.add_parser("wire")
    w.add_argument("--home", type=Path)
    w.add_argument("--check", action="store_true")
    w.add_argument("--user", action="store_true")
    args = ap.parse_args(argv)
    if args.cmd == "hook":
        return hook(args.home)
    home = paths.home(explicit=args.home, called=__file__).resolve()
    return wire(home, check=args.check, user=args.user)


if __name__ == "__main__":
    sys.exit(main())
