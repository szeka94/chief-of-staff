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


class Availability(NamedTuple):
    """One answer for callers, with the onboarding task when there is one."""

    ok: bool
    reason: str
    task: str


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


def _save_check(path: Path, record: _Record, checked: _Record) -> None:
    record["check"] = checked
    if _approved(record):
        record["state"] = "onboarded" if checked.get("ok") is True else "suspended"
    _write(path, record)


def _availability_reason(
    home: Path,
    specialist: SpecialistClass,
    ref: HomeRef,
    record: _Record,
    *,
    snapshot_of: Callable[[], interface.Snapshot],
    run_check: Run | None,
) -> str:
    snapshot = snapshot_of()
    if record.get("state") not in ("onboarded", "suspended") or not _approved(record):
        return "; ".join(snapshot.problems) or "interface is not approved for this home"
    check = _object(record.get("check"))
    moved = not _matches(check, specialist, snapshot)
    problem = "; ".join(snapshot.problems)
    if run_check is not None and (moved or (problem and problem != check.get("output"))):
        check = _check_record(home, specialist, ref, snapshot_of, run=run_check)
        _save_check(store.instance_onboarding(home, ref, specialist.name), record, check)
        moved = not _matches(check, specialist, snapshot)
    if problem:
        return problem
    if moved:
        return "interface needs a check for the current class and interface"
    if check.get("ok") is not True:
        return _text(check.get("output")) or "interface check failed"
    return "suspended; run check to restore availability" if record.get("state") == "suspended" else ""


def availability(
    home: Path, ref: HomeRef, name: str, *, run_check: Run | None = None, user_home: Path | None = None
) -> Availability:
    """Say whether this home can use the class; refresh stale checks only when asked."""
    task = ""
    try:
        record = _read(store.instance_onboarding(home, ref, name), name, ref)
        task = _text(record.get("task"))
        specialist = _current(home, name)
        user_home = user_home or (run_check.user_home if run_check is not None else None)
        reason = _availability_reason(
            home,
            specialist,
            ref,
            record,
            snapshot_of=lambda: interface.load(home, ref, specialist, user_home=user_home),
            run_check=run_check,
        )
    except (OSError, ValueError, RecursionError) as exc:
        reason = str(exc)
    return Availability(not reason, reason, task)


def _prompt(specialist: SpecialistClass, ref: HomeRef | None, sha: str = "") -> str:
    if ref is None:
        return f"Onboard {specialist.name} into cos (class {specialist.class_sha})?"
    target = "the owner" if ref.is_owner else f"initiative {ref.initiative}"
    return f"Onboard {specialist.name} for {target} (class {specialist.class_sha}, interface {sha})?"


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
    return ok, f"Include the class policy, MCP slots and secrets in the approval item.\n{message}" if ok else message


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
    _current(home, name)
    path = store.instance_onboarding(home, ref, name)
    if not ref.is_owner and not (home / "initiatives" / ref.initiative / "initiative.toml").is_file():
        raise ValueError(f"no initiative {ref.initiative}")
    if not task.strip() or Path(task).is_absolute() or ".." in Path(task).parts or "\0" in task:
        raise ValueError("the onboarding task needs a path relative to the manager home")
    if _read(path, name, ref):
        raise ValueError(f"{name} already has an onboarding record for {ref.label}")
    _write(path, {**_record(name, ref), "state": "pending", "task": task})
    return f"pending: {task}"


def _home_record(home: Path, name: str, ref: HomeRef) -> tuple[Path, _Record]:
    path = store.instance_onboarding(home, ref, name)
    record = _read(path, name, ref)
    if not record:
        raise ValueError(f"run onboard for {name} and {ref.label} first")
    return path, record


def _check_home(home: Path, name: str, ref: HomeRef, run: Run) -> tuple[bool, str]:
    specialist = _current(home, name)
    path, record = _home_record(home, name, ref)
    checked = _check_record(
        home, specialist, ref, lambda: interface.load(home, ref, specialist, user_home=run.user_home), run=run
    )
    _save_check(path, record, checked)
    if _approved(record):
        ok = checked["ok"] is True
        return ok, _text(checked["output"]) or ("check passed" if ok else "check failed")
    return _request_text(checked, _prompt(specialist, ref, _text(checked.get("interface_sha"))))


def _approve_home(home: Path, command: Command, ref: HomeRef, run: Run) -> str:
    specialist = _current(home, command.name)
    path, record = _home_record(home, command.name, ref)
    if _approved(record):
        raise ValueError("this home is already approved; run check to restore availability")
    snapshot = interface.load(home, ref, specialist, user_home=run.user_home)
    if snapshot.problems:
        raise ValueError("; ".join(snapshot.problems))
    checked = _object(record.get("check"))
    if checked.get("ok") is not True or not _matches(checked, specialist, snapshot):
        raise ValueError("run a passing check for the current interface before approval")
    prompt = _prompt(specialist, ref, snapshot.interface_sha)
    approved = _owner_answer(home, command.attention_id, prompt, run.at)
    record.update(state="onboarded", approved=approved)
    _write(path, record)
    return f"onboarded for {ref.label}"


def _suspend(home: Path, name: str, ref: HomeRef) -> str:
    path, record = _home_record(home, name, ref)
    if not _approved(record):
        raise ValueError("only an approved home can be suspended")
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


def _approved_names(home: Path, ref: HomeRef) -> tuple[str, ...]:
    names = []
    for path in sorted(store.home_specialists_dir(home, ref).glob("*/onboarding.json")):
        name = path.parent.name
        try:
            record = _read(store.instance_onboarding(home, ref, name), name, ref)
        except (OSError, ValueError, RecursionError):
            continue
        if record.get("state") in ("onboarded", "suspended") and _approved(record):
            names.append(name)
    return tuple(names)


def approved_instances(home: Path, ref: HomeRef | None = None) -> tuple[tuple[HomeRef, str], ...]:
    """List approved home records, including suspensions, without inspecting the classes."""
    refs = (ref,) if ref is not None else (HomeRef.owner(), *store.initiative_refs(home))
    return tuple((target, name) for target in refs for name in _approved_names(home, target))


def health_enabled(home: Path) -> bool:
    """Register the bundled source only when its selected scope has an approved record."""
    try:
        root, ref = store.health_scope(home)
        return bool(approved_instances(root, ref))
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
        for ref, name in approved_instances(home)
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
