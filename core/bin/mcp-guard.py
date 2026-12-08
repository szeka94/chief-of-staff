#!/usr/bin/env python3
"""mcp-guard: the PreToolUse hook that keeps each session to its initiative's scoped MCP servers.

    mcp-guard.py --home <manager home>                     the hook: a PreToolUse payload on stdin
    mcp-guard.py --home <home> --explain <folder> [tool…]  what a session in <folder> may use of the
                                                           scoped servers, and the decision for each
                                                           tool named

Installed in the owner's ~/.claude/settings.json by `cos mcp install`, with a matcher that names
only the servers manager.toml [scoped_mcp] lists, so it runs before their calls and no others. It
refuses with a one-line reason the model reads, and otherwise says nothing, so the call goes on
through the usual permission rules (it never approves anything). Anything that goes wrong refuses
the call and says why; it never fails the session. The rules: core/lib/mcp_scope.py.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import mcp_scope  # noqa: E402


def deny(reason: str) -> None:
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                             "permissionDecisionReason": reason}}))


def hook(home: Path, stdin) -> int:
    try:
        payload = json.loads(stdin.read() or "{}")
        if not isinstance(payload, dict):
            raise ValueError("the payload is not a JSON object")
    except ValueError as exc:
        deny(f"MCP guard: the hook's input can't be read ({exc}), so the call is refused.")
        return 0
    try:
        reason = mcp_scope.guard(home, payload)
    except Exception as exc:             # noqa: BLE001  fail closed, never break the session
        # The matcher sends only the scoped servers' calls here: refuse whatever came.
        reason = f"MCP guard failed ({type(exc).__name__}: {exc}), so the call is refused."
    if reason:
        deny(reason)
    return 0


def explain(home: Path, folder: str, tools) -> int:
    try:
        config = mcp_scope.load(home)
    except mcp_scope.ConfigError as exc:
        print(f"config: {exc}\nevery call to a scoped server is refused until it is fixed")
        return 1
    if not config.scoped:
        print(f"{home}/manager.toml scopes no MCP server ([{mcp_scope.SECTION}]): every session uses every server")
        return 0
    who = mcp_scope.place(config, folder)
    print(f"{folder}: " + ({mcp_scope.MANAGER: "the manager",
                            mcp_scope.NOBODY: "no initiative's (none of the scoped servers)"}.get(who)
                           or f"initiative {who}"))
    mine = config.access(who)
    for server in config.scoped:
        if server in config.broken:
            what = f"refused everywhere: {config.broken[server]}"
        else:
            what = mine[server].describe() if server in mine else "refused"
        print(f"  {server}: {what}")
    print("  any other MCP server: not scoped, every tool")
    if who not in (mcp_scope.MANAGER, mcp_scope.NOBODY):
        hidden = mcp_scope.hide_args(home, who)
        print("  hidden from the sessions cos starts: " +
              (hidden[0].split("=", 1)[1].replace(",", " ") if hidden else "nothing"))
    for tool in tools:
        reason = mcp_scope.decide(config, who, tool)
        print(f"{tool}: " + (f"REFUSED: {reason}" if reason else "allowed"))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="mcp-guard.py", description=__doc__.split("\n")[0])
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
