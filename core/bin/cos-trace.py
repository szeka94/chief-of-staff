#!/usr/bin/env python3
"""The debug trace: Claude Code hooks and the Herdr follower write it, `cos logs` reads it.

    cos-trace.py hook [--role R] [--home H] [--if-untraced]
                        a Claude Code hook (every event the settings wire): reads the hook's JSON
                        on stdin, appends one line to <trace>/agents-<day>.jsonl, prints nothing,
                        always exits 0. SessionStart also starts the follower and prunes old days.
    cos-trace.py follow [--home H]
                        the Herdr follower: `hc events` and `herdr-app status` errors into
                        <trace>/herdr-<day>.jsonl until the switch goes off (one at a time)
    cos-trace.py status [--home H]
                        whether the switch is on, where the files are, whether the follower runs
    cos-trace.py wire [--check] [--remove] [--user]
                        add the trace hooks to the manager's and every initiative manager's
                        .claude/settings.json (a .bak-debug copy first; permissions untouched);
                        --user: to ~/.claude/settings.json instead, for every other session (it
                        skips sessions their own settings already trace)

The switch: `COS_TRACE=0|1`, else the manager home's manager.toml `[debug] trace = true|false`
(default off): --home, else MANAGER_HOME, else the home whose core/bin the script was called
through, else this checkout; an initiative manager's home stands for its parent;
`keep_days` (14) and `max_mb` (100, per file and day) beside it. <trace> is $COS_TRACE_DIR, else
$XDG_STATE_HOME/cos/trace (~/.local/state/cos/trace). docs/DEBUGGING.md has the rest.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1].parent
sys.path.insert(0, str(ROOT / "core" / "lib"))

import debug_trace as cos_trace
import paths

EVENTS = (
    "SessionStart",
    "SessionEnd",
    "UserPromptSubmit",
    "PreToolUse",
    "PostToolUse",
    "PostToolUseFailure",
    "Notification",
    "Stop",
    "SubagentStop",
    "PreCompact",
)
MARK = "cos-trace.py"


def hook_block(command: str) -> dict:
    """The `hooks` entries that send every event to `command`."""
    return {
        event: [{"hooks": [{"type": "command", "command": command, "timeout": 10, "async": True}]}] for event in EVENTS
    }


def _targets(home: Path) -> list[tuple[Path, str]]:
    found = [
        (home / ".claude" / "settings.json", 'python3 "$CLAUDE_PROJECT_DIR/core/bin/cos-trace.py" hook --role manager')
    ]
    for toml in sorted((home / "initiatives").glob("*/manager.toml")):
        text = toml.read_text(encoding="utf-8")
        if 'kind = "initiative"' in text or 'kind="initiative"' in text:
            ini = toml.parent
            found.append(
                (
                    ini / ".claude" / "settings.json",
                    f'python3 "{ini}/core/bin/cos-trace.py" hook --role initiative-manager --home "{ini}"',
                )
            )
    return found


def _merge(data: dict, command: str, *, remove: bool) -> bool:
    """Add (or take out) our entry per event; True when something changed."""
    hooks = data.setdefault("hooks", {})
    changed = False
    for event in EVENTS:
        entries = hooks.get(event, [])
        ours = [e for e in entries if any(MARK in h.get("command", "") for h in e.get("hooks", []))]
        if remove and ours:
            hooks[event] = [e for e in entries if e not in ours]
            if not hooks[event]:
                del hooks[event]
            changed = True
        elif not remove and not ours:
            hooks[event] = [*entries, *hook_block(command)[event]]
            changed = True
    if not hooks:
        del data["hooks"]
    return changed


def wire(home: Path, *, check: bool, remove: bool, user: bool) -> int:
    """Add or remove the trace hooks; with check, only say which files still need them."""
    targets = (
        [
            (
                Path.home() / ".claude" / "settings.json",
                f'python3 "{ROOT}/core/bin/cos-trace.py" hook --role agent --if-untraced --home "{home}"',
            )
        ]
        if user
        else _targets(home)
    )
    pending = 0
    for path, command in targets:
        if not path.is_file():
            print(f"skip {path}: no settings file")
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        if not _merge(data, command, remove=remove):
            print(f"ok   {path}")
            continue
        pending += 1
        if check:
            print(f"todo {path}")
            continue
        backup = path.with_name(path.name + ".bak-debug")
        if not backup.exists():
            shutil.copy2(path, backup)
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"{'removed from' if remove else 'wired'} {path} (backup {backup.name}); new sessions pick it up")
    return 1 if check and pending else 0


def called_home(explicit: Path | None) -> Path:
    """The manager home the switch is read from.

    --home, else MANAGER_HOME, else the home whose core/bin this script was called through (a home
    beside its code links core/ to it), else this checkout. An initiative manager's home gives way
    to its parent (debug_trace.switch_home). Never raises: the hook calls it.
    """
    try:
        found = paths.home(explicit, sys.argv[0])
    except paths.NoHomeError:
        found = ROOT
    return cos_trace.switch_home(found)


def status(home: Path) -> int:
    """The switch, the files and the follower, in three lines."""
    folder = cos_trace.log_dir()
    pid = cos_trace.follower_pid()
    print(f"trace: {'on' if cos_trace.enabled(home) else 'off'} (COS_TRACE, else {home}/manager.toml [debug] trace)")
    print(f"files: {folder}/agents-<day>.jsonl, herdr-<day>.jsonl, herdr-app.log, trace-errors.log")
    print(f"follower: {'running, pid ' + str(pid) if pid else 'not running (the next traced SessionStart starts it)'}")
    return 0


def main(argv: list[str]) -> int:
    """Parse the command and run it."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    hook = sub.add_parser("hook")
    hook.add_argument("--role", default="")
    hook.add_argument("--home", type=Path)
    hook.add_argument("--if-untraced", action="store_true")
    sub.add_parser("follow").add_argument("--home", type=Path)
    sub.add_parser("status").add_argument("--home", type=Path)
    w = sub.add_parser("wire")
    w.add_argument("--home", type=Path)
    w.add_argument("--check", action="store_true")
    w.add_argument("--remove", action="store_true")
    w.add_argument("--user", action="store_true")
    args = parser.parse_args(argv)
    if args.cmd == "hook":
        switch = called_home(args.home)
        cos_trace.run_hook(sys.stdin.read(), args.role, args.home, if_untraced=args.if_untraced, switch=switch)
        return 0
    if args.cmd == "follow":
        return cos_trace.follow(called_home(args.home))
    if args.cmd == "status":
        return status(called_home(args.home))
    return wire(called_home(args.home).resolve(), check=args.check, remove=args.remove, user=args.user)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
