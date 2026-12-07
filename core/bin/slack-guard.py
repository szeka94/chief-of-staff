#!/usr/bin/env python3
"""slack-guard: the PreToolUse hook that keeps each session to its initiative's Slack workspaces.

    slack-guard.py --home <manager home>                   the hook: a PreToolUse payload on stdin
    slack-guard.py --home <home> --explain <folder> [tool…]   what a session in <folder> may use,
                                                           and the decision for each tool named

Installed in the owner's ~/.claude/settings.json by `cos slack install`, so it runs before every
Slack tool call of every Claude session on the machine. It refuses with a one-line reason the model
reads, and otherwise says nothing, so the call goes on through the usual permission rules (it never
approves anything). Anything that goes wrong refuses the Slack call and says why; it never fails the
session. The rules: core/lib/slack.py.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import slack  # noqa: E402


def deny(reason: str) -> None:
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                             "permissionDecisionReason": reason}}))


def hook(home: Path, stdin) -> int:
    try:
        payload = json.loads(stdin.read() or "{}")
        if not isinstance(payload, dict):
            raise ValueError("the payload is not a JSON object")
    except ValueError as exc:
        deny(f"Slack guard: the hook's input can't be read ({exc}), so the Slack call is refused.")
        return 0
    try:
        reason = slack.guard(home, payload)
    except Exception as exc:             # noqa: BLE001  fail closed, never break the session
        tool = str(payload.get("tool_name") or "")
        server = (slack.split(tool) or ("", ""))[0]
        reason = f"Slack guard failed ({type(exc).__name__}: {exc}), so the Slack call is refused." \
            if "slack" in server.lower() else ""
        if not reason:
            return 0
    if reason:
        deny(reason)
    return 0


def explain(home: Path, folder: str, tools) -> int:
    try:
        config = slack.load(home)
    except slack.ConfigError as exc:
        print(f"config: {exc}\nevery Slack call is refused until it is fixed")
        return 1
    who = slack.place(config, folder)
    print(f"{folder}: " + ({slack.MANAGER: "the manager", slack.NOBODY: "no initiative's (every server, read only)"}
                           .get(who) or f"initiative {who}"))
    access = config.access(who)
    for server, mode in config.servers.items():
        seen = access.get(server)
        what = {"write": "every tool", "read": f"read only ({len(slack.READ_TOOLS)} read tools)"}.get(seen, "refused")
        print(f"  {server}: {what}")
    if who not in (slack.MANAGER, slack.NOBODY):
        hidden = slack.hide_args(home, who)
        print("  hidden from the sessions cos starts: " +
              (hidden[0].split("=", 1)[1].replace(",", " ") if hidden else "nothing"))
    for tool in tools:
        reason = slack.decide(config, who, tool)
        print(f"{tool}: " + (f"REFUSED: {reason}" if reason else "allowed"))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="slack-guard.py", description=__doc__.split("\n")[0])
    ap.add_argument("--home", required=True, help="the manager's home (its manager.toml and initiatives/)")
    ap.add_argument("--explain", metavar="FOLDER", help="say what a session in FOLDER may use, and decide each TOOL")
    ap.add_argument("tools", nargs="*", help="with --explain: full tool names, mcp__<server>__<tool>")
    args = ap.parse_args(argv)
    home = Path(args.home).expanduser()
    if args.explain is not None:
        return explain(home, args.explain, args.tools)
    return hook(home, sys.stdin)


if __name__ == "__main__":
    sys.exit(main())
