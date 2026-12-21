"""Record the two onboarding decisions and derive whether a specialist can be used."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple, cast

from . import interface, manifest, store
from .manifest import SpecialistClass
from .store import HomeRef

_VERSION = 1
_Record = dict[str, object]


READY, CLASS, SETUP, CHECK, APPROVAL, SUSPENDED = "ready", "class", "setup", "check", "approval", "suspended"
_ENABLED = ("onboarded", "suspended")


class Availability(NamedTuple):
    """One answer for callers, with the onboarding task when there is one.

    `state` says what stands in the way, for the window's list: ready; class (the class itself is
    not approved, or changed); setup (the home's interface lacks something); check (it needs a
    passing check); approval (an MCP binding waits for the owner); suspended.
    """

    ok: bool
    reason: str
    task: str
    state: str = READY


@dataclass(frozen=True)
class Run:
    """The check runner and the timestamp to put on its result."""

    runner: interface.Runner
    at: str
    user_home: Path | None = None


@dataclass(frozen=True)
class Command:
    """A specialist command and its selected class or home."""

    action: str
    name: str = ""
    ref: HomeRef | None = None
    task: str = ""
    attention_id: str = ""


def _object(value: object) -> _Record:
    return cast(_Record, value) if isinstance(value, dict) else {}


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


def _read(path: Path, name: str, ref: HomeRef | None = None) -> _Record:
    try:
        record = _object(json.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return {}
    expected = _record(name, ref)
    if any(record.get(key) != value for key, value in expected.items()):
        raise ValueError(f"{path}: not an onboarding record for this specialist")
    return record


def _record(name: str, ref: HomeRef | None = None) -> _Record:
    record: _Record = {"version": _VERSION, "class": name}
    if ref is not None:
        record["home"] = ref.label
    return record


def _write(path: Path, record: _Record) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as folder:
        staging = Path(folder) / path.name
        staging.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        staging.replace(path)


def _class(home: Path, name: str) -> SpecialistClass:
    loaded = manifest.load(store.class_dir(home, name))
    if loaded.specialist is None:
        raise ValueError("; ".join(loaded.problems))
    return loaded.specialist


def _approved(record: _Record) -> bool:
    approved = _object(record.get("approved"))
    return approved.get("by") == "owner" and bool(_text(approved.get("at")) and _text(approved.get("attention")))


def _class_state(record: _Record, specialist: SpecialistClass) -> str:
    if not record:
        return "not onboarded into cos"
    if record.get("state") != "onboarded" or not _approved(record):
        return "pending class approval"
    if record.get("class_sha") != specialist.class_sha:
        return "class changed; run dry-run and get the owner's approval again"
    return ""


def class_reason(home: Path, name: str) -> str:
    """Why the class itself can't be used ("" when it is approved as it stands)."""
    try:
        return _class_state(_read(store.class_onboarding(home, name), name), _class(home, name))
    except (OSError, ValueError, RecursionError) as exc:
        return str(exc)


def _current(home: Path, name: str) -> SpecialistClass:
    specialist = _class(home, name)
    if reason := _class_state(_read(store.class_onboarding(home, name), name), specialist):
        raise ValueError(reason)
    return specialist


def _check_record(
    home: Path, specialist: SpecialistClass, ref: HomeRef, snapshot_of: Callable[[], interface.Snapshot], *, run: Run
) -> _Record:
    snapshot = snapshot_of()
    folder = store.class_dir(home, specialist.name)
    result = interface.check(folder, specialist, snapshot, ref, runner=run.runner)
    if result.ok and (manifest.load(folder).specialist != specialist or snapshot_of() != snapshot):
        result = interface.CheckResult(ok=False, output="Class or interface changed during the check; check again.")
    return {
        "at": run.at,
        "ok": result.ok,
        "class_sha": specialist.class_sha,
        "interface_sha": "" if snapshot.problems else snapshot.interface_sha,
        "output": result.output,
    }


def _matches(check: _Record, specialist: SpecialistClass, snapshot: interface.Snapshot) -> bool:
    sha = "" if snapshot.problems else snapshot.interface_sha
    return check.get("class_sha") == specialist.class_sha and check.get("interface_sha") == sha


def _bindings(snapshot: interface.Snapshot) -> dict[str, str]:
    return dict(snapshot.bindings)


def _covered(record: _Record, snapshot: interface.Snapshot) -> bool:
    """Whether the owner has seen what this home connects: nothing to see, or these bindings.

    Approving the class covers every home. Only a binding of an MCP slot to one of a home's own
    servers needs the owner's click for that home. An approval recorded before bindings were
    tracked covered the whole interface, so it still does.
    """
    if not snapshot.bindings:
        return True
    if not _approved(record):
        return False
    approved = _object(record.get("approved"))
    return "bindings" not in approved or _object(approved["bindings"]) == _bindings(snapshot)


def _save_check(path: Path, record: _Record, checked: _Record, *, cleared: bool) -> None:
    """Keep the check; a home is enabled by its first pass that needs no one's click."""
    record["check"] = checked
    ok = checked.get("ok") is True
    if record.get("state") in _ENABLED or _approved(record) or (ok and cleared):
        record["state"] = "onboarded" if ok else "suspended"
    _write(path, record)


def _availability_reason(
    home: Path,
    specialist: SpecialistClass,
    ref: HomeRef,
    record: _Record,
    *,
    snapshot_of: Callable[[], interface.Snapshot],
    run_check: Run | None,
) -> tuple[str, str]:
    snapshot = snapshot_of()
    check = _object(record.get("check"))
    moved = not _matches(check, specialist, snapshot)
    problem = "; ".join(snapshot.problems)
    # A home with nothing to check against keeps no record: a list of every home stays read-only.
    if run_check is not None and (record or not problem) and (moved or (problem and problem != check.get("output"))):
        record = record or {**_record(specialist.name, ref), "state": "pending"}
        check = _check_record(home, specialist, ref, snapshot_of, run=run_check)
        _save_check(
            store.instance_onboarding(home, ref, specialist.name), record, check, cleared=_covered(record, snapshot)
        )
        moved = not _matches(check, specialist, snapshot)
    if problem:
        return SETUP, problem
    if moved:
        return CHECK, "interface needs a check for the current class and interface"
    if check.get("ok") is not True:
        return CHECK, _text(check.get("output")) or "interface check failed"
    if not _covered(record, snapshot):
        return APPROVAL, f"its MCP binding ({_binding_text(snapshot)}) waits for the owner's approval"
    if record.get("state") == "suspended":
        return SUSPENDED, "suspended; run check to restore availability"
    return READY, ""


def _binding_text(snapshot: interface.Snapshot) -> str:
    return ", ".join(f"{slot} -> {server}" for slot, server in snapshot.bindings)


def availability(
    home: Path, ref: HomeRef, name: str, *, run_check: Run | None = None, user_home: Path | None = None
) -> Availability:
    """Say whether this home can use the class; refresh stale checks only when asked.

    The class's approval covers every home. A home still needs what the class asks of it (its
    interface files and required MCP bindings), a passing check, and the owner's click only for an
    MCP binding.
    """
    task, state = "", CHECK
    try:
        record = _read(store.instance_onboarding(home, ref, name), name, ref)
        task, state = _text(record.get("task")), CLASS
        specialist = _current(home, name)
        user_home, state = user_home or (run_check.user_home if run_check is not None else None), CHECK
        state, reason = _availability_reason(
            home,
            specialist,
            ref,
            record,
            snapshot_of=lambda: interface.load(home, ref, specialist, user_home=user_home),
            run_check=run_check,
        )
    except (OSError, ValueError, RecursionError) as exc:
        reason = str(exc)
    return Availability(not reason, reason, task, state)


def _prompt(specialist: SpecialistClass, ref: HomeRef | None, snapshot: interface.Snapshot | None = None) -> str:
    if ref is None or snapshot is None:
        return f"Onboard {specialist.name} into cos (class {specialist.class_sha})?"
    target = "the owner's" if ref.is_owner else f"initiative {ref.initiative}'s"
    return (
        f"Connect {specialist.name} to {target} MCP servers ({_binding_text(snapshot)})"
        f" (class {specialist.class_sha}, interface {snapshot.interface_sha})?"
    )


def _owner_answer(home: Path, item_id: str, prompt: str, at: str) -> _Record:
    attention = import_module("attention")
    item, _ = cast("tuple[_Record, str]", attention.find(attention.queue_dir(home), item_id))
    if (
        item.get("status") != attention.ANSWERED
        or item.get("decided_by") != attention.OWNER
        or not _text(item.get("answered"))
    ):
        raise ValueError("the Attention item needs the owner's answer")
    answer = _object(item.get("answer"))
    if item.get("kind") != "approve" or item.get("decide") != prompt or answer.get("choice") != "Approve":
        raise ValueError(f"an Attention approval must say Approve to: {prompt}")
    return {"by": "owner", "at": at, "attention": item["id"]}


def _request_text(checked: _Record, prompt: str) -> tuple[bool, str]:
    output = _text(checked.get("output"))
    if checked.get("ok") is not True:
        return False, output or "check failed"
    instructions = f'In Attention, raise an approve item with options "Approve" and "Not yet". Set decide to:\n{prompt}'
    return True, "\n".join(filter(None, (output, instructions)))


def _dry_run(home: Path, name: str, run: Run) -> tuple[bool, str]:
    specialist = _class(home, name)
    path = store.class_onboarding(home, name)
    record = _read(path, name) or {**_record(name), "state": "pending"}
    dry = _check_record(home, specialist, HomeRef.owner(), lambda: interface.sample(home, specialist), run=run)
    record["dry_run"] = dry
    _write(path, record)
    ok, message = _request_text(dry, _prompt(specialist, None))
    if not ok:
        return ok, message
    needs = specialist.interface.required or any(slot.required for _, slot in specialist.mcp)
    note = "\nIt needs files or MCP bindings from each home but ships no setup skill ([interface] setup)." * bool(
        needs and not specialist.interface.setup
    )
    covers = "Approving it lets every initiative use it, so include the class policy, MCP slots and secrets"
    return ok, f"{covers} in the approval item.{note}\n{message}"


def _approve_class(home: Path, name: str, item_id: str, run: Run) -> str:
    specialist = _class(home, name)
    path = store.class_onboarding(home, name)
    record = _read(path, name)
    dry = _object(record.get("dry_run"))
    if dry.get("ok") is not True or dry.get("class_sha") != specialist.class_sha:
        raise ValueError("run a passing dry-run for the current class before approval")
    approved = _owner_answer(home, item_id, _prompt(specialist, None), run.at)
    approved["covers"] = ["policy", "mcp", "secrets"]
    record.update(state="onboarded", class_sha=specialist.class_sha, approved=approved)
    _write(path, record)
    return "onboarded into cos"


def _onboard(home: Path, name: str, ref: HomeRef, task: str) -> str:
    """Point a home's record at the task that builds its interface (the list shows it)."""
    _current(home, name)
    path = store.instance_onboarding(home, ref, name)
    _home(home, ref)
    if not task.strip() or Path(task).is_absolute() or ".." in Path(task).parts or "\0" in task:
        raise ValueError("the onboarding task needs a path relative to the manager home")
    record = _read(path, name, ref) or {**_record(name, ref), "state": "pending"}
    record["task"] = task
    _write(path, record)
    return f"task: {task}"


def _home(home: Path, ref: HomeRef) -> None:
    if not ref.is_owner and not (home / "initiatives" / ref.initiative / "initiative.toml").is_file():
        raise ValueError(f"no initiative {ref.initiative}")


def _home_record(home: Path, name: str, ref: HomeRef) -> tuple[Path, _Record]:
    path = store.instance_onboarding(home, ref, name)
    record = _read(path, name, ref)
    if not record:
        raise ValueError(f"run check for {name} and {ref.label} first")
    return path, record


def _check_home(home: Path, name: str, ref: HomeRef, run: Run) -> tuple[bool, str]:
    specialist = _current(home, name)
    path = store.instance_onboarding(home, ref, name)
    record = _read(path, name, ref)
    if not record:
        _home(home, ref)
        record = {**_record(name, ref), "state": "pending"}
    snapshot = interface.load(home, ref, specialist, user_home=run.user_home)
    checked = _check_record(
        home, specialist, ref, lambda: interface.load(home, ref, specialist, user_home=run.user_home), run=run
    )
    cleared = _covered(record, snapshot)
    _save_check(path, record, checked, cleared=cleared)
    if cleared or checked["ok"] is not True:
        ok = checked["ok"] is True
        return ok, _text(checked["output"]) or ("check passed" if ok else "check failed")
    return _request_text(checked, _prompt(specialist, ref, snapshot))


def _approve_home(home: Path, command: Command, ref: HomeRef, run: Run) -> str:
    specialist = _current(home, command.name)
    path, record = _home_record(home, command.name, ref)
    snapshot = interface.load(home, ref, specialist, user_home=run.user_home)
    if snapshot.problems:
        raise ValueError("; ".join(snapshot.problems))
    if not snapshot.bindings:
        raise ValueError(f"{ref.label} binds no MCP server for {command.name}: nothing to approve; run check")
    if _covered(record, snapshot):
        raise ValueError("the owner already approved these MCP bindings; run check to restore availability")
    checked = _object(record.get("check"))
    if checked.get("ok") is not True or not _matches(checked, specialist, snapshot):
        raise ValueError("run a passing check for the current interface before approval")
    approved = _owner_answer(home, command.attention_id, _prompt(specialist, ref, snapshot), run.at)
    approved["bindings"] = _bindings(snapshot)
    record.update(state="onboarded", approved=approved)
    _write(path, record)
    return f"MCP bindings approved for {ref.label}"


def _suspend(home: Path, name: str, ref: HomeRef) -> str:
    path, record = _home_record(home, name, ref)
    if record.get("state") not in _ENABLED:
        raise ValueError("only an enabled home can be suspended")
    record["state"] = "suspended"
    _write(path, record)
    return f"suspended for {ref.label}"


def _status(home: Path, command: Command, user_home: Path | None) -> tuple[bool, str]:
    name, ref = command.name, command.ref
    if ref is None:
        reason = _class_state(_read(store.class_onboarding(home, name), name), _class(home, name))
        return not reason, f"{name}: {reason or 'onboarded into cos'}"
    result = availability(home, ref, name, user_home=user_home)
    task = f"; task: {result.task}" if result.task else ""
    return result.ok, f"{ref.label} · {name}: {result.reason or 'ok'}{task}"


def execute(home: Path, command: Command, run: Run) -> tuple[bool, str]:
    """Carry out one command, returning its success and what to show the caller."""
    action, name, ref = command.action, command.name, command.ref
    if action == "list":
        names = sorted(path.parent.name for path in store.classes_dir(home).glob("*/specialist.toml"))
        return True, "\n".join(names) or "no specialist classes"
    if action == "status":
        return _status(home, command, run.user_home)
    if action == "dry-run":
        return _dry_run(home, name, run)
    if action == "approve":
        message = (
            _approve_class(home, name, command.attention_id, run)
            if ref is None
            else _approve_home(home, command, ref, run)
        )
        return True, message
    return _home_command(home, command, run)


def _home_command(home: Path, command: Command, run: Run) -> tuple[bool, str]:
    action, name, ref = command.action, command.name, command.ref
    if ref is None:
        raise ValueError(f"{action} needs an initiative name or owner")
    if action == "onboard":
        return True, _onboard(home, name, ref, command.task)
    if action == "check":
        return _check_home(home, name, ref, run)
    if action == "suspend":
        return True, _suspend(home, name, ref)
    raise ValueError(f"unknown specialist command: {action}")


def _enabled_names(home: Path, ref: HomeRef) -> tuple[str, ...]:
    names = []
    for path in sorted(store.home_specialists_dir(home, ref).glob("*/onboarding.json")):
        name = path.parent.name
        try:
            record = _read(store.instance_onboarding(home, ref, name), name, ref)
        except (OSError, ValueError, RecursionError):
            continue
        if record.get("state") in _ENABLED:
            names.append(name)
    return tuple(names)


def enabled_instances(home: Path, ref: HomeRef | None = None) -> tuple[tuple[HomeRef, str], ...]:
    """List the homes a class has been usable in (suspensions included), without inspecting the classes.

    A home is enabled by its first passing check that needed no click, or by the owner's approval of
    its MCP bindings.
    """
    refs = (ref,) if ref is not None else (HomeRef.owner(), *store.initiative_refs(home))
    return tuple((target, name) for target in refs for name in _enabled_names(home, target))


def health_enabled(home: Path) -> bool:
    """Register the bundled source only when its selected scope has an enabled home."""
    try:
        root, ref = store.health_scope(home)
        return bool(enabled_instances(root, ref))
    except (OSError, ValueError):
        return False


def standing_class(home: Path, name: str) -> SpecialistClass | None:
    """Identify standing session classes without implying they are available."""
    cls = manifest.load(store.class_dir(home, name)).specialist
    return cls if cls is not None and cls.mode == "session" and cls.lifetime == "standing" else None


def listeners(home: Path, *, user_home: Path | None = None) -> tuple[str, ...]:
    """Name available standing listeners; owner instances have no initiative branch."""
    return tuple(
        f"specialist.{ref.initiative}.{name}"
        for ref, name in enabled_instances(home)
        if not ref.is_owner and standing_class(home, name) and availability(home, ref, name, user_home=user_home).ok
    )


def validate_listener(home: Path, listener: str, branch: str, *, user_home: Path | None = None) -> str | None:
    """Return a problem unless the address names an available standing specialist in this branch."""
    if not branch or not listener.startswith(f"specialist.{branch}."):
        return f"{listener!r} is only allowed inside its own initiative's branch"
    name = listener.removeprefix(f"specialist.{branch}.")
    try:
        ref = HomeRef.for_initiative(branch)
        if (
            (home / "initiatives" / branch / "initiative.toml").is_file()
            and standing_class(home, name) is not None
            and availability(home, ref, name, user_home=user_home).ok
        ):
            return None
    except (OSError, ValueError):
        pass
    return f"{listener!r} is not an available standing specialist"
