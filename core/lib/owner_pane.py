"""Open a handoff pane beside the manager that requested it."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TextIO

import hub
import instance
import login_path
import owner_command
from herdr import Herdr, HerdrError, Snapshot


def _location(snapshot: Snapshot, terminal: str) -> tuple[str, str, str] | None:
    matches = [
        (space.get("id"), tab.get("id"), pane.get("pane"))
        for space in snapshot.spaces
        for tab in space.get("tabs", [])
        for pane in tab.get("terminals", [])
        if pane.get("terminal") == terminal
    ]
    if len(matches) != 1:
        return None
    space_id, tab_id, pane_id = matches[0]
    if not space_id or not tab_id or not pane_id:
        return None
    return space_id, tab_id, pane_id


def _is_manager(herdr: Herdr, home: Path, caller: str) -> bool:
    scope = instance.load(home)
    role = hub.INITIATIVE_MANAGER if scope.kind == "initiative" else hub.MANAGER
    labels = herdr.labels_of(caller)
    return (
        labels.get("cos") == "1"
        and labels.get("cos.role") == role
        and labels.get("cos.initiative", "") == scope.scope
        and hub.pid_alive(int(labels.get("cos.pid") or "0"))
    )


def _verify(
    herdr: Herdr,
    caller: str,
    source: tuple[str, str, str],
    terminal: str,
    pane: str,
    sleep: Callable[[float], None],
) -> dict[str, str]:
    space_id, tab_id, _ = source
    for _ in range(10):
        after = herdr.snapshot()
        target = _location(after, terminal)
        if _location(after, caller) != source or (target and target != (space_id, tab_id, pane)):
            break
        if target and terminal in after.live:
            return {"space": space_id, "tab": tab_id, "pane": pane, "terminal": terminal}
        sleep(0.25)
    raise HerdrError(f"could not verify owner terminal {terminal} in the manager tab. Inspect before retrying.")


def open_pane(
    herdr: Herdr,
    home: Path,
    caller: str,
    command: str,
    *,
    path: str,
    sleep: Callable[[float], None],
) -> dict[str, str]:
    """Split the caller's registered manager pane and verify the resulting placement.

    The command runs with `path` as its PATH: a new pane has Herdr's, not the caller's.
    """
    if not caller:
        raise HerdrError("open this handoff from the requesting manager's Herdr terminal")
    before = herdr.snapshot()
    source = _location(before, caller)
    if caller not in before.live or not source:
        raise HerdrError("could not find the requesting manager's live Herdr pane")
    if not _is_manager(herdr, home, caller):
        raise HerdrError("the calling terminal is not registered for this manager home")

    result = herdr.do(
        "pane.split",
        {
            "pane": source[2],
            "direction": "down",
            "argv": [
                *("/usr/bin/env", f"PATH={path}"),
                *(sys.executable, str(home / "core/bin/for-owner.py"), "--home", str(home), command),
            ],
        },
    )
    terminal, pane = result.get("terminal"), result.get("pane")
    if (
        not isinstance(terminal, str)
        or not terminal
        or terminal in before.live
        or not isinstance(pane, str)
        or not pane
    ):
        raise HerdrError("Herdr did not identify a new owner pane. Inspect the tab before retrying.")
    return _verify(herdr, caller, source, terminal, pane, sleep)


def _why(gone: owner_command.Missing) -> str:
    if gone.unrunnable:
        return f"`{gone.word}` exists but is not executable (a folder, or a file without the x permission)."
    return (
        f"`{gone.word}` is not found, on your PATH or the owner's login PATH (their aliases and shell "
        "functions don't work here). Give its full path, or install it first."
    )


def request(
    home: Path,
    command: str,
    env: Mapping[str, str],
    stdout: TextIO,
    stderr: TextIO,
    *,
    sleep: Callable[[float], None],
) -> int:
    """Write a verified pane receipt for the caller without running the owner's command.

    A command whose program can't be found gets no pane: the owner's Enter would be wasted.
    """
    path = owner_command.search_path(env)
    if not login_path.read(env):
        stderr.write("for-owner: the owner's login shell gave no PATH: the command gets yours alone.\n")
    gone = owner_command.missing(command, path)
    if gone and gone.sure:
        stderr.write(f"for-owner: no pane opened: {_why(gone)}\n")
        return 1
    if gone:
        stderr.write(f"for-owner: `{gone.word}` can't run now: fine only if an earlier step installs it.\n")
    try:
        at = instance.place_for(home)
        caller = at.terminal(env.get("HC_TERMINAL_ID", ""), env)
        receipt = open_pane(Herdr(at), home, caller, command, path=path, sleep=sleep)
        stdout.write(json.dumps(receipt) + "\n")
    except (HerdrError, OSError, ValueError) as exc:
        stderr.write(f"for-owner: {exc}\n")
        return 1
    return 0
