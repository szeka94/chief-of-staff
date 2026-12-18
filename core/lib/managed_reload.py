"""Reload an exact manager session through an installation-owned launcher."""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import flat_toml
import hub
import initiative
import paths
from herdr import AT_REST, BLOCKED, Herdr, HerdrError, clean_env
from reload_receipt import Json, ReloadError, fleet_lock, read, receipt_path, save, status
from reload_target import (
    ADAPTER,
    Runtime,
    Target,
    await_ready,
    find_slot,
    observe,
    plan_launch,
    registered_pid,
    role,
    role_matches,
)

WAIT_IDLE = 300


def _config(home: Path) -> dict[str, flat_toml.Value] | None:
    path = home / "manager.toml"
    raw = flat_toml.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    settings = raw.get("reload")
    if settings is None:
        return None
    if not isinstance(settings, dict) or any(
        key not in {"enabled", "manager_may_reload_initiatives"} or not isinstance(value, bool)
        for key, value in settings.items()
    ):
        raise ReloadError("manager.toml [reload] needs boolean enabled and manager_may_reload_initiatives settings")
    return settings


def applies(ui: Herdr, home: Path, name: str, space_name: str, tab_name: str) -> bool:
    """Keep legacy launchers usable in installations without a fleet reload configuration."""
    if _config(home) is not None or (home / ADAPTER).exists() or receipt_path(home, name).exists():
        return True
    snap = ui.snapshot()
    if any(
        snap.live[t["terminal"]].get("agent") == "codex" or t.get("app") == "codex"
        for s in snap.spaces
        if space_name in (s.get("name"), s.get("id"))
        for tab in s.get("tabs", [])
        if tab.get("name") == tab_name
        for t in snap.live_terminals(tab)
    ):
        return True
    return any(
        snap.live.get(tid, {}).get("agent") == "codex" and role_matches(labels, name)
        for tid, labels in ui.labeled().items()
    )


def _policy(run: Runtime, name: str, caller: str, target: str) -> int:
    settings = _config(run.home) or {}
    if settings.get("enabled") is not True:
        raise ReloadError("managed reload is off in manager.toml")
    if not caller:
        return 0
    labels = run.herdr.labels_of(caller)
    pid = registered_pid(labels)
    if not pid or not role_matches(labels, ""):
        raise ReloadError("this session cannot reload that manager")
    if caller == target and not name:
        return pid
    if name:
        if settings.get("manager_may_reload_initiatives") is True:
            return pid
        raise ReloadError("the owner has not enabled manager delegation for initiative reloads")
    raise ReloadError("this session cannot reload that manager")


def _idle(run: Runtime, old: Target, *, wait: bool) -> None:
    deadline = run.clock() + WAIT_IDLE
    quiet = 0
    while True:
        seen, state = observe(run, old["initiative"], Path(old["cwd"]), old["space_name"], old["tab_name"])
        if seen != old:
            raise ReloadError("the target identity changed before close")
        if state in AT_REST:
            quiet += 1
            if quiet == (2 if wait else 1):
                return
        else:
            quiet = 0
            if state == BLOCKED:
                raise ReloadError("the target is blocked")
            if state != "working" or not wait:
                raise ReloadError("the target has no positive idle status")
        if run.clock() >= deadline:
            raise ReloadError("timed out waiting for the target to be idle")
        run.sleep(run.poll)


def _wait_closed(run: Runtime, old: Target, space: Json) -> bool:
    deadline = run.clock() + 10
    while True:
        snap = run.herdr.snapshot()
        same = next((s for s in snap.spaces if s.get("id") == old["space"]), None)
        if any(s is not same and old["space_name"] in (s.get("name"), s.get("id")) for s in snap.spaces):
            raise ReloadError("a conflicting space appeared while closing the old terminal")
        if same and (
            same.get("name") != space.get("name")
            or any(t.get("name") == old["tab_name"] and t.get("id") != old["tab"] for t in same["tabs"])
        ):
            raise ReloadError("the slot was occupied or renamed during close")
        if not snap.tab_by_id(old["tab"]) and old["terminal"] not in snap.live:
            if same is None and len(space["tabs"]) != 1:
                raise ReloadError("the original space disappeared with other tabs in it")
            return same is not None
        if run.clock() >= deadline:
            raise ReloadError("the old terminal did not leave its slot after close")
        run.sleep(run.poll)


def _reopen(run: Runtime, path: Path, record: Json, old: Target, plan: Json) -> tuple[str, str, int]:
    snap = run.herdr.snapshot()
    space, tab = find_slot(snap, old["space_name"], old["tab_name"])
    index = space["tabs"].index(tab) + 1
    session_home = Path(record["session_home"])
    watch = session_home / ".signals" / "watch.lock"
    watch_pid = watch.read_text(encoding="utf-8").strip() if watch.is_file() else ""
    spec: Json = {
        "name": old["tab_name"],
        "folder": old["cwd"],
        "focus": False,
        "argv": run.place.argv(plan["argv"], Path(record["session_home"])),
    }
    if plan["task"]:
        spec["task"] = plan["task"]
    save(path, record, "closing")
    try:
        current, current_tab = find_slot(run.herdr.snapshot(), old["space_name"], old["tab_name"])
        if [t["id"] for t in current["tabs"]] != [t["id"] for t in space["tabs"]] or current_tab["id"] != old["tab"]:
            raise ReloadError("the old tab position changed before close")
        _idle(run, old, wait=False)
    except (OSError, ValueError, HerdrError):
        save(path, record, "checking")
        raise
    run.herdr.do("tab.close", {"id": old["tab"], "confirmed": True})
    same = _wait_closed(run, old, space)
    if watch_pid.isdecimal():
        run.end_old_watch(session_home, "managed reload", expected_pid=watch_pid)
    if same:
        command, spec = "tab.new", {**spec, "space": old["space"]}
    else:
        command, spec = "space.new", {**spec, "name": old["space_name"], "tab": old["tab_name"]}
    save(path, record, "opening")
    result = run.herdr.do(command, spec)
    ready_space, ready_tab = find_slot(run.herdr.snapshot(), old["space_name"], old["tab_name"])
    space_id, tab_id = ready_space["id"], ready_tab["id"]
    if tab_id == old["tab"] or (result.get("tab") and result["tab"] != tab_id):
        raise ReloadError("the replacement tab identity is ambiguous")
    if (same and space_id != old["space"]) or (result.get("space") and result["space"] != space_id):
        raise ReloadError("the replacement space identity is ambiguous")
    if index != ready_space["tabs"].index(ready_tab) + 1:
        run.herdr.do("tab.move", {"id": tab_id, "index": index})
    return space_id, tab_id, index


@dataclass(frozen=True)
class Slot:
    """The configured names and working directories for one manager."""

    space: str
    tab: str
    cwd: Path
    session_home: Path


@dataclass(frozen=True)
class Options:
    """The request controls shared by the shell and MCP entry points."""

    session: str = ""
    when_idle: bool = False
    force: bool = False
    resume: str = ""
    fresh: bool = False


def _reload(run: Runtime, name: str, slot: Slot, options: Options, env: Mapping[str, str]) -> int:
    """Handle a reload once, leaving a receipt before any destructive operation."""
    caller = run.place.terminal(run.me, env)
    path = receipt_path(run.home, name)
    try:
        with fleet_lock(paths.user_home(env), run.clock, run.sleep, handoff=bool(options.resume)):
            return _run(run, path, name, slot, caller, options)
    except ReloadError as exc:
        run.say(f"managed reload: {exc}")
        return 1
    except (OSError, ValueError, HerdrError):
        run.say("managed reload could not access its lock, configuration or receipt; inspect reload status")
        return 1


def _request(prior: Json, name: str, slot: Slot, caller: str, options: Options) -> Json:
    state = prior.get("state")
    if options.force:
        raise ReloadError("--force is unavailable for managed reload")
    if options.resume:
        if caller or state != "queued" or options.resume != prior.get("request"):
            raise ReloadError("the detached request does not match the queued reload")
        return prior
    if state in {"queued", "checking", "closing", "opening", "awaiting_registration", "registered", "unknown"}:
        raise ReloadError("a prior reload still needs reconciliation; inspect reload status")
    return {
        "request": uuid.uuid4().hex,
        "role": role(name),
        "initiative": name,
        "session_home": str(slot.session_home),
        "caller": caller,
    }


def _queue(run: Runtime, path: Path, record: Json, name: str) -> None:
    save(path, record, "queued")
    cli = paths.ROOT / "core" / "bin" / "cos.py"
    run.spawn(
        [
            sys.executable,
            str(cli),
            "restart",
            *([name] if name else ["--manager"]),
            "--reload-request",
            record["request"],
        ],
        clean_env({"MANAGER_HOME": str(run.home)}, at=run.place),
        path.with_suffix(".log"),
    )
    run.say("managed reload queued; inspect the reload receipt after the target's turn ends")


def _run(run: Runtime, path: Path, name: str, slot: Slot, caller: str, options: Options) -> int:
    prior = read(path)
    record = _request(prior, name, slot, caller, options)
    try:
        old, _ = observe(run, name, slot.cwd, slot.space, slot.tab)
        caller_pid = _policy(run, name, record["caller"], old["terminal"])
        if options.session and options.session != old["session"]:
            raise ReloadError("the requested session differs from the current native session")
        if options.resume and (
            record["old"] != old
            or record["session_home"] != str(slot.session_home)
            or record["caller_pid"] != caller_pid
        ):
            raise ReloadError("the queued target, requester or session home changed")
        if (
            not (options.resume or options.fresh)
            and prior.get("state") == "tools-ready"
            and (
                prior.get("terminal"),
                prior.get("pid"),
            )
            == (old["terminal"], old["pid"])
        ):
            run.say(f"managed reload already tools-ready in terminal {old['terminal']}; use --new for another reload")
            return 0
        record.update(old=old, caller_pid=caller_pid)
        if caller:
            _queue(run, path, record, name)
            return 0
        save(path, record, "checking")
        _idle(run, old, wait=options.when_idle or bool(options.resume))
        plan = plan_launch(run, old)
        if _policy(run, name, record["caller"], old["terminal"]) != caller_pid:
            raise ReloadError("the requester changed before close")
        opened = _reopen(run, path, record, old, plan)
        await_ready(run, path, record, old, opened, plan.get("verification", ""))
    except (OSError, ValueError, HerdrError, KeyError, TypeError) as exc:
        reason = str(exc) if isinstance(exc, ReloadError) else "a system or Herdr operation failed"
        state = record.get("state")
        uncertain = state in {"closing", "opening", "awaiting_registration", "registered"}
        if state or prior.get("state") != "tools-ready":
            save(path, record, "unknown" if uncertain else "refused", reason=reason, phase=state)
        run.say(f"managed reload: {reason}")
        return 1
    run.say(f"managed reload tools-ready in terminal {record['terminal']}")
    return 0


def show_status(run: Runtime, name: str) -> int:
    """Print the exact scope's receipt."""
    try:
        run.say(json.dumps(status(run.home, name), ensure_ascii=False))
    except (OSError, ValueError):
        run.say("managed reload receipt could not be read")
        return 1
    return 0


def _target(run: Runtime, name: str) -> Slot | None:
    if not name:
        return Slot(hub.MANAGER_SPACE, hub.MANAGER_TAB, run.home.resolve(), run.home.resolve())
    ini = run.load(name)
    part = ini.parts.get(initiative.MANAGER) if ini else None
    if ini is None or part is None:
        return None
    return Slot(ini.space, part.tab, part.folder.resolve(), ini.notes.resolve())


def dispatch(
    run: Runtime,
    name: str | None,
    words: list[str],
    options: Options,
    env: Mapping[str, str],
) -> int | None:
    """Run the managed path when it applies and otherwise return control to the legacy launcher."""
    key = name or ""
    requested = options.resume or options.fresh
    try:
        slot = _target(run, key) if all(word == initiative.MANAGER for word in words) else None
        if slot and (requested or applies(run.herdr, run.home, key, slot.space, slot.tab)):
            return _reload(run, key, slot, options, env)
        if not requested:
            return None
    except (OSError, ValueError, HerdrError):
        pass
    run.say("managed reload could not resolve the target or its configuration")
    return 1


def arguments(parser: argparse.ArgumentParser) -> None:
    """Add the managed controls to the existing restart command."""
    parser.add_argument("--status", action="store_true", help="read the exact target's managed reload receipt")
    parser.add_argument("--new", action="store_true", help="request another reload after a verified replacement")
    parser.add_argument("--reload-request", default="", help=argparse.SUPPRESS)


def cli(parser: argparse.ArgumentParser, args: argparse.Namespace, run: Runtime, env: Mapping[str, str]) -> int | None:
    """Handle the extra managed CLI controls before the legacy restart entry point."""
    name = None if args.manager else args.initiative
    if args.status:
        if args.words or args.force or args.when_idle or args.session or args.new or args.reload_request:
            parser.error("restart --status takes only the target")
        return show_status(run, name or "")
    if args.reload_request or args.new:
        options = Options(args.session, args.when_idle, args.force, args.reload_request, args.new)
        return dispatch(run, name, args.words, options, env)
    return None
