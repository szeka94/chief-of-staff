#!/usr/bin/env python3
"""Check and manage an initiative's pi policy (a guard, not an OS sandbox)."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
from collections.abc import Callable, Mapping
from datetime import datetime
from functools import partial
from pathlib import Path
from types import ModuleType

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import attention  # noqa: E402
import hub  # noqa: E402
import hubtools
import initiative
import instance  # noqa: E402
import policy  # noqa: E402
import policy_deny
import policy_requests
from herdr import HerdrError
from policy_limits import Limits
from specialists import class_policy


def _manager_hub(manager: Path, args: argparse.Namespace) -> tuple[ModuleType, hubtools.Hub]:
    """The hub's own operations, as the manager's session in this terminal; with its module."""
    spec = importlib.util.spec_from_file_location("cos_mcp", Path(__file__).with_name("cos-mcp.py"))
    mcp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mcp)
    h = mcp.Hub(manager, me=os.environ.get("HC_TERMINAL_ID", ""), role=hub.MANAGER,
                spool=hub.Spool(args.hub or hub.default_spool()))
    return mcp, h


def _decide(manager: Path, args: argparse.Namespace) -> dict:
    """decide_permission from the manager's shell, for when its session can't."""
    mcp, h = _manager_hub(manager, args)
    try:
        d = h.directory()
        me = d.get(h.me)
        if me is None or me.role != hub.MANAGER:
            raise ValueError("only the manager answers a request from the shell, in its own session")
        return {"decided": h.answer_permission(d, me, args.request, verdict=args.verdict, note=args.note,
                                               scope=args.scope)}
    except (mcp.Refused, HerdrError) as exc:
        raise ValueError(str(exc)) from None


def _grant_recorded(manager: Path) -> dict:
    """What a hub's decide_permission runs: the recorded call and the reviewer come on stdin."""
    asked = json.load(sys.stdin)
    return {"rules": policy.grant_request(manager, asked["denial"], asked["request"], asked["scope"],
                                          reviewer=asked["reviewer"], by=asked["by"], why=asked["why"])}


def restart_after_grant(manager: Path, args: argparse.Namespace) -> str:
    """Use the hub's restart operations, not a second way of starting workers."""
    mcp, h = _manager_hub(manager, args)
    try:
        if args.role == hub.INITIATIVE_MANAGER:
            reviewer = h.directory().initiative_manager(args.initiative)
            if reviewer is None or (args.agent and args.agent != reviewer.id):
                raise ValueError("the initiative manager is not running at the requested terminal")
            session = hub.read_session(h.spool.root, reviewer.id)
            if (not session or h.herdr.snapshot().live.get(reviewer.id, {}).get("agent") !=
                    mcp.harness_lib.AGENT_NAMES["pi"]):
                raise ValueError("the initiative manager is not running pi with a conversation to resume")
            if h.me == reviewer.id:
                raise ValueError("run the grant and restart from the manager, not the initiative manager")
            return h.cos(lambda c: c.restart(args.initiative, [], session=session))
        worker = h.agent(args.agent)
        if worker.initiative != args.initiative or worker.role != args.role:
            raise ValueError("--agent does not match this initiative and role")
        return h.restart_agent(args.agent)
    except (mcp.Refused, HerdrError) as exc:
        raise ValueError(str(exc)) from None


def _session_source(manager: Path, role: str, name: str, env: Mapping[str, str]) -> tuple[
    str, Callable[[], class_policy.Effective] | None
]:
    if role != policy.SPECIALIST:
        return name, None
    ref = env.get("COS_SPECIALIST_HOME", "")
    if name and ref != name:
        raise ValueError("the specialist home does not match this initiative")
    source = partial(class_policy.load, manager, env.get("COS_SPECIALIST", ""), ref, user_home=Path.home())
    return ref, source


def _grant_source(manager: Path, args: argparse.Namespace) -> Callable[[], class_policy.Effective] | None:
    if args.role != policy.SPECIALIST:
        if args.specialist:
            raise ValueError("--specialist needs --role specialist")
        return None
    if args.restart or not args.specialist:
        raise ValueError("a specialist grant needs --specialist and does not support --restart")
    return partial(class_policy.load, manager, args.specialist, args.initiative, user_home=Path.home())


def _check_or_explain(manager: Path, home: instance.Instance | None, args: argparse.Namespace) -> dict:
    terminal = os.environ.get("HC_TERMINAL_ID", "")
    run = args.hub or instance.hub_dir()
    servers, reach = (), {}
    if terminal:
        if not policy.NAME.fullmatch(terminal):
            raise ValueError("invalid Herdr terminal id")
        config = run / "harness" / f"{terminal}.mcp.json"
        servers, reach = policy.mcp_servers(config), policy.mcp_reach(config)
    if args.command == "check":
        name, role = os.environ.get("COS_INITIATIVE", ""), os.environ.get("COS_ROLE", "")
        name, source = _session_source(manager, role, name, os.environ)
        call, cwd, user_home = json.load(sys.stdin), Path.cwd(), Path.home()
        session = hub.read_session(run, terminal)
        result = policy.check(manager, name, role, call, cwd=cwd, user_home=user_home, servers=servers,
                              reach=reach, agent=terminal, session=session, panel_token_path=attention.token_path(),
                              rule_source=source)
        result = {**result, "call": policy.shown(call, servers)}
        if result["decision"] == "deny":
            policy.record_denial(run, manager, name, role, call, result, cwd=cwd, user_home=user_home,
                                 servers=servers, agent=terminal, session=session)
        return result
    call = json.loads(args.call) if args.call.lstrip().startswith("{") else {
        "tool": "bash", "input": {"command": args.call}}
    role = args.role or ("initiative-manager" if home and home.kind == "initiative" else "agent")
    name, source = _session_source(manager, role, args.initiative or (home.initiative if home else ""), os.environ)
    if role != policy.SPECIALIST:
        ini = initiative.load(manager, name)
        folder, reach = _as_live(ini, args.folder, reach)
        servers = tuple(reach)
    else:
        folder = args.folder or Path.cwd()
    result = policy.explain(manager, name, role, call, cwd=folder, user_home=Path.home(),
                            servers=(*servers, *({hub.SERVER} - set(servers))), reach=reach, agent=terminal,
                            rule_source=source)
    return {**result, "folder": str(folder)}


def _as_live(ini: initiative.Initiative, folder: Path | None, reach: Mapping[str, str]) -> tuple[Path, dict[str, str]]:
    """Where a session of this initiative would start, and the MCP servers it would have.

    Asked from anywhere else (the manager's home, say), that is the initiative's folder, not this one.
    """
    here = Path.cwd()
    if folder is None:
        roots = hub.Folders({ini.name: [ini.folder, *ini.repos, ini.notes]})
        folder = here if roots.initiative([str(here)]) else ini.folder
    folder = folder.expanduser().resolve()
    if not folder.is_dir():
        raise ValueError(f"{folder} is not a folder")
    found = {hub.SERVER: "", **policy.reach_of(ini.mcp)}
    for path in (ini.folder / ".mcp.json", folder / ".mcp.json"):
        found.update(policy.mcp_reach(path))
    return folder, {**found, **reach}


def _add_protect(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    protect = commands.add_parser("protect", help="put branches, addresses or folders on an initiative's never-list")
    protect.add_argument("initiative")
    protect.add_argument("--branch", action="append", default=[], help="a branch agents never push to or delete")
    protect.add_argument("--endpoint", action="append", default=[], metavar="HOST:PORT",
                         help="an address agents never call (localhost covers every loopback name)")
    protect.add_argument("--path", action="append", default=[],
                         help="a folder or file agents never touch, wherever they start, nor search from above")
    protect.add_argument("--hide", action="append", default=[], metavar="PATH",
                         help="the same for a path inside a folder they search: a search from above leaves it out")
    protect.add_argument("--why", required=True)


def _add_decide(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    decide = commands.add_parser("decide", help="answer a waiting permission request, from the manager's shell")
    decide.add_argument("request", help="r-…")
    decide.add_argument("--verdict", choices=("grant", "done", "deny", "escalate"), required=True)
    decide.add_argument("--scope", choices=policy.SCOPES, default="once")
    decide.add_argument("--note", default="", help="needed for done and deny; the agent reads it")
    commands.add_parser("grant-recorded", help="for the hub: grant a recorded call, read from stdin")


def _parser() -> argparse.ArgumentParser:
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
            change.add_argument("--specialist", help="class for a specialist grant")
            change.add_argument("--until", default="", help="expiry as an ISO 8601 time")
            change.add_argument("--restart", action="store_true", help="resume the agent after a change to its start")
            change.add_argument("--im-may-grant", action="store_true", help="delegate this rule instead of allowing it")
    _add_protect(commands)
    deny = commands.add_parser("deny", help="add deny rules for a role; with only the initiative, list them")
    deny.add_argument("initiative")
    deny.add_argument("--role", action="append", choices=policy_deny.ROLES, default=[])
    deny.add_argument("--rule", action="append", default=[])
    deny.add_argument("--why", default="")
    deny.add_argument("--remove", action="store_true", help="take these rules out instead")
    _add_decide(commands)
    commands.add_parser("show").add_argument("initiative")
    commands.add_parser("expire").add_argument("initiative", nargs="?", default="")
    explain = commands.add_parser("explain", help="say what a call does and which rule decides it")
    explain.add_argument("call", help="a shell command or JSON {tool, input}")
    explain.add_argument("--initiative", default=os.environ.get("COS_INITIATIVE", ""))
    explain.add_argument("--role", choices=policy.ROLES, default=os.environ.get("COS_ROLE"))
    explain.add_argument("--folder", type=Path, help="where the agent runs (default: here, when that is the "
                         "initiative's or a worktree of it, else the initiative's folder)")
    seed = commands.add_parser("seed", help="propose rules from Claude Code history; write only with --write")
    seed.add_argument("initiative")
    seed.add_argument("--days", type=int, default=14)
    seed.add_argument("--write", action="store_true")
    return parser


def _policy_home(args: argparse.Namespace, env: Mapping[str, str]) -> tuple[Path, instance.Instance | None]:
    selected = args.home or instance.default_home()
    role = env.get("COS_ROLE") if args.command == "check" else getattr(args, "role", None)
    if role == policy.SPECIALIST:
        # Specialist launches select the manager home; its MCP tables are read by the interface loader.
        return selected, None
    home = instance.load(selected)
    return (home.parent if home.kind == "initiative" else home.home), home


def _grant(manager: Path, args: argparse.Namespace) -> dict:
    if args.im_may_grant:
        if args.role != hub.INITIATIVE_MANAGER or args.until or args.agent or args.restart:
            raise ValueError("--im-may-grant needs --role initiative-manager, without --until, --agent or --restart")
        return policy.delegate(manager, args.initiative, args.allow, why=args.why, user_home=Path.home())
    if args.restart and args.role != hub.INITIATIVE_MANAGER and not args.agent:
        raise ValueError("--restart for a worker needs its terminal id in --agent")
    source = _grant_source(manager, args)
    result = policy.grant(manager, args.initiative, args.role, args.allow, why=args.why, until=args.until,
                          agent=args.agent, user_home=Path.home(), root=args.hub or hub.default_spool(),
                          rule_source=source)
    if closed := policy_requests.settle(manager, args.hub or hub.default_spool(), args.initiative,
                                         now=datetime.now().astimezone()):
        result = {**result, "closed_requests": closed}
    if args.restart:
        try:
            return {**result, "restart": restart_after_grant(manager, args)}
        except (OSError, ValueError, RuntimeError) as exc:
            raise ValueError(f"the grant was written, but the restart failed: {exc}") from None
    return result


def _deny(manager: Path, args: argparse.Namespace) -> dict:
    if not (args.role or args.rule or args.why or args.remove):
        return policy_deny.listed(manager, args.initiative)
    rules = dict.fromkeys(args.role, args.rule)
    now = datetime.now().astimezone()
    return policy_deny.change(manager, args.initiative, rules, why=args.why, now=now, remove=args.remove)


def main(argv: list[str] | None = None) -> int:
    """Run one policy command."""
    args = _parser().parse_args(argv)

    try:
        manager, home = _policy_home(args, os.environ)
        if args.command in ("check", "explain"):
            result = _check_or_explain(manager, home, args)
        elif args.command == "grant":
            result = _grant(manager, args)
        elif args.command == "revoke":
            result = {"revoked": policy.revoke(manager, args.initiative, args.role, args.allow,
                                               why=args.why, agent=args.agent)}
        elif args.command == "protect":
            limits = Limits(tuple(args.branch), tuple(args.endpoint), tuple(args.path), tuple(args.hide))
            result = policy.protect(manager, args.initiative, limits, why=args.why)
        elif args.command == "deny":
            result = _deny(manager, args)
        elif args.command in ("decide", "grant-recorded"):
            result = _decide(manager, args) if args.command == "decide" else _grant_recorded(manager)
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
