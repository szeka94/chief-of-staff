"""Observe a manager's identity and verify its installation-owned resume."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Protocol, TypedDict

import hub
from herdr import BLOCKED, Herdr, Snapshot, clean_env
from initiative import Initiative
from place import Place
from reload_receipt import TOOLS_LABEL, Json, ReloadError, save

ADAPTER = Path("overrides/herdr-launchers/reload.py")
WAIT_READY = 90
ADAPTER_TIMEOUT = 10


class Runtime(Protocol):
    """Host operations supplied by the existing cos command."""

    home: Path
    herdr: Herdr
    place: Place
    me: str
    poll: float

    def load(self, name: str) -> Initiative | None:
        """Read the configured initiative."""
        ...

    def sleep(self, seconds: float, /) -> None:
        """Wait for Herdr to settle."""
        ...

    def clock(self) -> float:
        """Return monotonic time."""
        ...

    def say(self, text: str, /) -> None:
        """Write a short status line."""
        ...

    def end_old_watch(self, home: Path, label: str, *, expected_pid: str | None = None) -> None:
        """Clear the old scoped classic watch if its lock still matches."""
        ...

    def spawn(self, command: list[str], env: dict[str, str], log: Path, /) -> int:
        """Launch a detached coordinator."""
        ...


def role_matches(labels: Json, name: str) -> bool:
    """Match the registration to both the role and its scope."""
    return labels.get("cos.role") == role(name) and labels.get("cos.initiative", "") == name


class Target(TypedDict):
    """The versioned identity sent to the installation adapter."""

    version: int
    home: str
    role: str
    initiative: str
    harness: str
    session: str
    cwd: str
    terminal: str
    tab: str
    space: str
    pid: int
    space_name: str
    tab_name: str


def role(name: str) -> str:
    """Select the manager role from the exact scope."""
    return hub.INITIATIVE_MANAGER if name else hub.MANAGER


def find_slot(snap: Snapshot, space_name: str, tab_name: str) -> tuple[Json, Json]:
    """Identify a unique space and tab without choosing among duplicates."""
    spaces = [s for s in snap.spaces if space_name in (s.get("name"), s.get("id"))]
    if len(spaces) != 1:
        raise ReloadError("the target space is missing or ambiguous")
    tabs = [t for t in spaces[0]["tabs"] if t.get("name") == tab_name]
    if len(tabs) != 1:
        raise ReloadError("the target tab is missing or ambiguous")
    return spaces[0], tabs[0]


def registered_pid(labels: Json) -> int:
    """Read the live hub PID from its Herdr registration."""
    try:
        pid = int(labels.get("cos.pid", ""))
    except (ValueError, TypeError):
        return 0
    registered = labels.get("cos") == "1" and labels.get("cos.hub") in {"tools", "channel"}
    return pid if registered and hub.pid_alive(pid) else 0


def _role_registration(run: Runtime, name: str, tid: str) -> Json:
    labels = run.herdr.labeled()
    if [key for key, lab in labels.items() if role_matches(lab, name)] != [tid]:
        raise ReloadError("the exact role has no unique registered terminal in its slot")
    label = labels[tid]
    if label.get("attention.space_name") or label.get("attention.name"):
        raise ReloadError("end the Attention discussion before reloading")
    return label


def observe(
    run: Runtime,
    name: str,
    cwd: Path,
    space_name: str,
    tab_name: str,
    *,
    replacing: bool = False,
) -> tuple[Target, str]:
    """Check that the slot contains one registered agent with the expected identity."""
    snap = run.herdr.snapshot()
    space, tab = find_slot(snap, space_name, tab_name)
    terms = snap.live_terminals(tab)
    if len(tab.get("terminals", [])) != 1 or len(terms) != 1:
        raise ReloadError("the target must be alone in its tab")
    term = terms[0]
    tid = term["terminal"]
    live = snap.live[tid]
    label = _role_registration(run, name, tid)
    pid = registered_pid(label)
    session = label.get("cos.session", "")
    app = live.get("agent")
    if (
        not pid
        or not isinstance(session, str)
        or (not session and not replacing)
        or app not in {"codex", "pi", "claude-code"}
        or term.get("app") not in (None, "", app)
        or live.get("cwd") != str(cwd)
        or not space.get("id")
        or not tab.get("id")
        or not hub.TERMINAL_ID.fullmatch(tid)
    ):
        raise ReloadError("the target's directory, harness, registration or native session is unverified")
    return Target(
        version=1,
        home=str(run.home),
        role=role(name),
        initiative=name,
        harness=app,
        session=session,
        cwd=str(cwd),
        terminal=tid,
        tab=tab["id"],
        space=space["id"],
        pid=pid,
        space_name=space_name,
        tab_name=tab_name,
    ), term.get("status", "")


def _adapter(run: Runtime, payload: Json) -> Json:
    path = run.home / ADAPTER
    try:
        if not path.is_file() or not path.resolve().is_relative_to(run.home.resolve()):
            raise ReloadError("the installation reload adapter is missing or outside the installation")
        result = subprocess.run(
            [sys.executable, str(path)],
            cwd=run.home,
            env=clean_env(at=run.place),
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            timeout=ADAPTER_TIMEOUT,
            check=True,
        )
        data = json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        raise ReloadError("the reload adapter failed or returned invalid JSON") from None
    if not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != 1:
        raise ReloadError("the reload adapter returned an unsupported protocol")
    if data.get("harness") != payload["harness"]:
        raise ReloadError("the reload adapter did not verify the requested harness")
    return data


def plan_launch(run: Runtime, old: Target) -> Json:
    """Ask the install adapter to verify and prepare the native resume."""
    plan = _adapter(run, dict(old))
    argv, task, marker = plan.get("argv"), plan.get("task"), plan.get("verification", "")
    if (
        not isinstance(argv, list)
        or not argv
        or not argv[0]
        or any(not isinstance(arg, str) or "\0" in arg for arg in argv)
        or not isinstance(task, str)
        or "\0" in task
        or not isinstance(marker, str)
        or "\0" in marker
        or ("verification" in plan and not marker)
    ):
        raise ReloadError("the reload adapter did not return valid launch arguments")
    return plan


def _listed_tools(run: Runtime, record: Json, new: Target) -> list[str]:
    raw = run.herdr.labels_of(new["terminal"]).get(TOOLS_LABEL, "")
    if not raw:
        return []
    try:
        report = json.loads(raw)
    except ValueError:
        raise ReloadError("the replacement reported invalid tools evidence") from None
    if (
        not isinstance(report, dict)
        or report.get("pid") != new["pid"]
        or report.get("role") != new["role"]
        or report.get("home") != record["session_home"]
    ):
        raise ReloadError("the replacement tools report does not match its registration")
    names = report.get("names")
    if not isinstance(names, list) or not all(isinstance(tool, str) for tool in names):
        raise ReloadError("the replacement reported invalid tools evidence")
    portfolio = new["role"] == hub.MANAGER
    required = {"restart", "status", "list_agents", "feedback", "feedback_guide"}
    portfolio_only = {"new_initiative", "feedback_history"}
    if not required <= set(names) or (set(names) & portfolio_only) != (portfolio_only if portfolio else set()):
        raise ReloadError("the replacement answered tools/list with the wrong role scope")
    return sorted(names)


def _verify_native(run: Runtime, old: Target, new: Target, marker: str) -> bool:
    proof = _adapter(run, {**new, "session": old["session"], "action": "verify", "verification": marker})
    if proof.get("pending") is True and "session" not in proof:
        return False
    if proof.get("session") != old["session"]:
        raise ReloadError("the adapter did not verify the requested native session")
    seen, state = observe(run, new["initiative"], Path(new["cwd"]), new["space_name"], new["tab_name"], replacing=True)
    if seen != new or state == BLOCKED:
        raise ReloadError("the replacement registration changed during native verification")
    if not new["session"]:
        run.herdr.label(new["terminal"], {"cos.session": old["session"]})
    return True


def _unregistered(path: Path, record: Json, tid: str) -> None:
    if record.get("pid"):
        raise ReloadError("the replacement lost its hub registration")
    if "terminal" not in record:
        save(path, record, "awaiting_registration", terminal=tid)


def _replacement(
    run: Runtime,
    path: Path,
    record: Json,
    old: Target,
    slot: tuple[str, str, int],
) -> Target | None:
    snap = run.herdr.snapshot()
    space, tab = find_slot(snap, old["space_name"], old["tab_name"])
    if (space["id"], tab["id"], space["tabs"].index(tab) + 1) != slot:
        raise ReloadError("the replacement moved or the slot changed")
    terms = snap.live_terminals(tab)
    if not terms:
        return None
    if len(terms) != 1 or terms[0].get("status") == BLOCKED:
        raise ReloadError("the replacement is blocked or shares its tab")
    tid = terms[0]["terminal"]
    if tid == old["terminal"] or record.get("terminal", tid) != tid:
        raise ReloadError("the replacement terminal identity changed")
    labels = run.herdr.labels_of(tid)
    if not registered_pid(labels):
        _unregistered(path, record, tid)
        return None
    new, _ = observe(run, old["initiative"], Path(old["cwd"]), old["space_name"], old["tab_name"], replacing=True)
    if (new["space"], new["tab"], new["terminal"]) != (slot[0], slot[1], tid) or (
        new["pid"] == old["pid"] or new["harness"] != old["harness"] or record.get("pid", new["pid"]) != new["pid"]
    ):
        raise ReloadError("the replacement identity does not match the launch")
    if record["state"] != "registered":
        save(path, record, "registered", terminal=tid, pid=new["pid"])
    if new["session"] and new["session"] != old["session"]:
        raise ReloadError("the replacement registered a different native session")
    return new


def await_ready(
    run: Runtime,
    path: Path,
    record: Json,
    old: Target,
    slot: tuple[str, str, int],
    marker: str,
) -> None:
    """Check the replacement registration, native conversation and real tool list."""
    deadline = run.clock() + WAIT_READY
    native_verified = not marker
    save(path, record, "awaiting_registration", replacement_space=slot[0], replacement_tab=slot[1])
    while True:
        new = _replacement(run, path, record, old, slot)
        if new:
            if not native_verified:
                native_verified = _verify_native(run, old, new, marker)
            if native_verified and new["session"] == old["session"] and (names := _listed_tools(run, record, new)):
                if _replacement(run, path, record, old, slot) != new:
                    raise ReloadError("the registration changed while checking tools/list")
                save(path, record, "tools-ready", tools=names)
                return
        if run.clock() >= deadline:
            raise ReloadError("timed out waiting for the replacement's native session and role-scoped tools/list")
        run.sleep(run.poll)
