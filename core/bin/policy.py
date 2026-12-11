#!/usr/bin/env python3
"""Check and manage an initiative's pi policy (a guard, not an OS sandbox)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import hub  # noqa: E402
import instance  # noqa: E402
import policy  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, help="manager home (defaults to MANAGER_HOME)")
    parser.add_argument("--hub", type=Path, help="hub runtime folder (MCP config and denials)")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="read a call ({tool, input}) from stdin")
    check.add_argument("--json", action="store_true", required=True)
    for action in ("grant", "revoke"):
        change = commands.add_parser(action)
        change.add_argument("initiative")
        change.add_argument("--role", choices=policy.ROLES, required=True)
        change.add_argument("--allow", required=True, metavar="RULE")
        change.add_argument("--why", required=True)
        change.add_argument("--agent", default="")
        if action == "grant":
            change.add_argument("--until", default="", help="expiry as an ISO 8601 time")
    commands.add_parser("show").add_argument("initiative")
    commands.add_parser("expire").add_argument("initiative", nargs="?", default="")
    explain = commands.add_parser("explain", help="say what a call does and which rule decides it")
    explain.add_argument("call", help="a shell command or JSON {tool, input}")
    explain.add_argument("--initiative", default=os.environ.get("COS_INITIATIVE", ""))
    explain.add_argument("--role", choices=policy.ROLES, default=os.environ.get("COS_ROLE"))
    seed = commands.add_parser("seed", help="propose rules from Claude Code history; write only with --write")
    seed.add_argument("initiative")
    seed.add_argument("--days", type=int, default=14)
    seed.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)

    try:
        home = instance.load(args.home or instance.default_home())
        manager = home.parent if home.kind == "initiative" else home.home
        if args.command in ("check", "explain"):
            terminal = os.environ.get("HC_TERMINAL_ID", "")
            run = args.hub or instance.hub_dir()
            servers = ()
            if terminal:
                if not policy.NAME.fullmatch(terminal):
                    raise ValueError("invalid Herdr terminal id")
                servers = policy.mcp_servers(run / "harness" / f"{terminal}.mcp.json")
            if args.command == "check":
                name, role = os.environ.get("COS_INITIATIVE", ""), os.environ.get("COS_ROLE", "")
                call, cwd, user_home = json.load(sys.stdin), Path.cwd(), Path.home()
                session = hub.read_session(run, terminal)
                result = policy.check(manager, name, role, call, cwd=cwd, user_home=user_home, servers=servers,
                                      agent=terminal, session=session)
                if result["decision"] == "deny":
                    policy.record_denial(run, manager, name, role, call, result, cwd=cwd, user_home=user_home,
                                         servers=servers, agent=terminal, session=session)
            else:
                call = json.loads(args.call) if args.call.lstrip().startswith("{") else {
                    "tool": "bash", "input": {"command": args.call}}
                role = args.role or ("initiative-manager" if home.kind == "initiative" else "agent")
                result = policy.explain(manager, args.initiative or home.initiative, role, call, cwd=Path.cwd(),
                                        user_home=Path.home(), servers=servers, agent=terminal)
        elif args.command == "grant":
            result = policy.grant(manager, args.initiative, args.role, args.allow, why=args.why, until=args.until,
                                  agent=args.agent, user_home=Path.home())
        elif args.command == "revoke":
            result = {"revoked": policy.revoke(manager, args.initiative, args.role, args.allow,
                                               why=args.why, agent=args.agent)}
        elif args.command == "show":
            result = policy.show(manager, args.initiative)
        elif args.command == "expire":
            result = {"expired": policy.expire(manager, args.initiative)}
        else:
            result = policy.seed(manager, args.initiative, user_home=Path.home(), days=args.days, write=args.write)
        print(json.dumps(result, ensure_ascii=False, indent=None if args.command == "check" else 2))
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"policy.py: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
