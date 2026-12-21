"""Inspect a home's interface and run its class check with a clean environment."""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import stat
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from typing import NamedTuple, cast

from . import store
from .manifest import SpecialistClass

_OUTPUT_LINES = 20
_EMPTY = hashlib.sha256().hexdigest()  # a missing interface is an empty one: a class may need nothing


@dataclass(frozen=True)
class Snapshot:
    """The interface fingerprint, its configuration and what still needs filling in."""

    folder: Path
    interface_sha: str
    problems: tuple[str, ...]
    missing_optional: tuple[str, ...] = ()
    bindings: tuple[tuple[str, str], ...] = ()
    narrow: tuple[tuple[str, tuple[str, ...]], ...] = ()


@dataclass(frozen=True)
class Invocation:
    """Everything a runner gets; no inherited environment or shell is needed."""

    argv: tuple[str, ...]
    cwd: Path
    env: dict[str, str]
    timeout: int


class CheckResult(NamedTuple):
    """Whether a check passed and the last lines explaining what happened."""

    ok: bool
    output: str


Runner = Callable[[Invocation], CheckResult]


def _table(value: object, label: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise TypeError(f"{label}: expected a table")
    return cast(dict[str, object], value)


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip()) and "\0" not in value


def _bindings(raw: object, specialist: SpecialistClass) -> dict[str, str]:
    bindings = _table(raw, "interface.toml [mcp]")
    if extra := bindings.keys() - dict(specialist.mcp).keys():
        raise ValueError(f"interface.toml: unknown MCP slot {min(extra)}")
    if not all(_text(value) for value in bindings.values()):
        raise ValueError("interface.toml [mcp]: each slot needs a server name")
    return cast(dict[str, str], bindings)


def _narrow(raw: object) -> tuple[tuple[str, tuple[str, ...]], ...]:
    table = _table(raw, "interface.toml [narrow]")
    if extra := table.keys() - {"deny", "ask", "only"}:
        raise ValueError(f"interface.toml [narrow]: unknown field {min(extra)}")
    result = []
    for key, values in sorted(table.items()):
        if not isinstance(values, list) or not all(_text(value) for value in values):
            raise ValueError(f"interface.toml narrow.{key}: expected a list of rules")
        result.append((key, tuple(cast(list[str], values))))
    return tuple(result)


def _toml(path: Path) -> dict[str, object]:
    try:
        return cast(dict[str, object], import_module("toml_lite").loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return {}
    except ValueError as exc:
        raise ValueError(f"{path.name}: {exc}") from None


def _digest(folder: Path) -> tuple[str, set[str]]:
    digest = hashlib.sha256()
    if not stat.S_ISDIR(folder.lstat().st_mode):
        raise ValueError("interface: expected a directory, not a link or special file")
    names: set[str] = set()
    pending = sorted(folder.iterdir(), reverse=True)
    while pending:
        path = pending.pop()
        name = path.relative_to(folder).as_posix()
        mode = path.lstat().st_mode
        if stat.S_ISDIR(mode):
            pending.extend(sorted(path.iterdir(), reverse=True))
            content = b""
        elif stat.S_ISREG(mode):
            content = path.read_bytes()
        else:
            raise ValueError(f"{name}: interface must not contain links or special files")
        names.add(name)
        for part in (os.fsencode(name), mode.to_bytes(4, "big"), content):
            digest.update(len(part).to_bytes(8, "big"))
            digest.update(part)
    return digest.hexdigest(), names


def _server_names(raw: object, label: str) -> set[str]:
    table = _table(raw, label)
    if not all(isinstance(server, dict) for server in table.values()):
        raise ValueError(f"{label}: each server needs a table")
    return set(table)


def _initiative_folder(notes: Path, raw: object, user_home: Path | None) -> Path:
    if not isinstance(raw, str) or not raw.strip() or "\0" in raw:
        raise ValueError("initiative.toml folder: expected a path")
    if raw == "~" or raw.startswith("~/"):
        if user_home is None:
            raise ValueError("initiative.toml folder: resolving '~' needs the user's home")
        return user_home / raw.removeprefix("~").lstrip("/")
    return notes / raw


def _servers(home: Path, ref: store.HomeRef, user_home: Path | None) -> set[str]:
    if ref.is_owner:
        return _server_names(_toml(home / "manager.toml").get("mcp", {}), "manager.toml [mcp]")
    notes = home / "initiatives" / ref.initiative
    config = _toml(notes / "initiative.toml")
    known = _server_names(config.get("mcp", {}), "initiative.toml [mcp]")
    folder = _initiative_folder(notes, config.get("folder", "."), user_home)
    try:
        data = _table(json.loads((folder / ".mcp.json").read_text(encoding="utf-8")), ".mcp.json")
    except FileNotFoundError:
        return known
    return known | _server_names(data.get("mcpServers", {}), ".mcp.json mcpServers")


def _binding_problems(specialist: SpecialistClass, bindings: dict[str, str], known: set[str]) -> list[str]:
    problems = []
    for name, slot in specialist.mcp:
        if name in bindings:
            if bindings[name] not in known:
                problems.append(f"MCP slot {name}: unknown server {bindings[name]!r}")
        elif slot.required:
            problems.append(f"MCP slot {name} needs a binding in interface.toml")
    return problems


def _config(path: Path) -> dict[str, object]:
    raw = _toml(path)
    if extra := raw.keys() - {"mcp", "narrow"}:
        raise ValueError(f"interface.toml: unknown field {min(extra)}")
    return raw


def _inspect(
    folder: Path, config: Path, specialist: SpecialistClass, *, servers: Callable[[], set[str]] | None = None
) -> Snapshot:
    try:
        sha, names = _digest(folder) if os.path.lexists(folder) else (_EMPTY, set())
        raw = _config(config)
        bindings = _bindings(raw.get("mcp", {}), specialist)
        narrow = _narrow(raw.get("narrow", {}))
        problems = [f"{name} missing" for name in specialist.interface.required if name not in names]
        if servers is not None:
            problems.extend(_binding_problems(specialist, bindings, servers() if bindings else set()))
        optional = tuple(name for name in specialist.interface.optional if name not in names)
        return Snapshot(folder, sha, tuple(problems), optional, tuple(sorted(bindings.items())), narrow)
    except FileNotFoundError:
        required = ", ".join(specialist.interface.required)
        return Snapshot(folder, "", (f"interface missing: {required}" if required else "interface missing",))
    except (OSError, TypeError, ValueError, RecursionError) as exc:
        return Snapshot(folder, "", (str(exc),))


def load(home: Path, ref: store.HomeRef, specialist: SpecialistClass, *, user_home: Path | None = None) -> Snapshot:
    """Inspect the required and optional parts and validate the home's MCP bindings."""
    return _inspect(
        store.interface_dir(home, ref, specialist.name),
        store.interface_config(home, ref, specialist.name),
        specialist,
        servers=lambda: _servers(home, ref, user_home),
    )


def sample(home: Path, specialist: SpecialistClass) -> Snapshot:
    """Inspect a class's dry-run interface, without expecting a home's MCP servers."""
    folder = store.class_interface_sample(home, specialist.name)
    return _inspect(folder, folder / "interface.toml", specialist)


def run_process(invocation: Invocation) -> CheckResult:
    """Run one check with a timeout and capture its combined output."""
    try:
        result = subprocess.run(
            invocation.argv,
            cwd=invocation.cwd,
            env=invocation.env,
            timeout=invocation.timeout,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        output = (exc.stdout or b"").decode("utf-8", errors="replace")
        return CheckResult(ok=False, output=f"{output}\nCheck timed out after {invocation.timeout} seconds.")
    except OSError as exc:
        return CheckResult(ok=False, output=f"Could not run the check: {exc}")
    output = result.stdout.decode("utf-8", errors="replace")
    return CheckResult(result.returncode == 0, output or f"Check exited with status {result.returncode}.")


def check(
    class_folder: Path, specialist: SpecialistClass, snapshot: Snapshot, ref: store.HomeRef, *, runner: Runner
) -> CheckResult:
    """Refuse incomplete interfaces; otherwise run the check and keep its last 20 lines."""
    if snapshot.problems:
        return CheckResult(ok=False, output="; ".join(snapshot.problems))
    argv = shlex.split(specialist.interface.check)
    if argv[0] != "python3":
        argv[0] = "./" + argv[0].removeprefix("./")
    env = {
        "PATH": os.defpath,
        "COS_INTERFACE": str(snapshot.folder),
        "COS_SPECIALIST": specialist.name,
        "COS_SPECIALIST_HOME": ref.label,
    }
    result = runner(Invocation(tuple(argv), class_folder, env, specialist.interface.check_timeout))
    return CheckResult(result.ok, "\n".join(result.output.splitlines()[-_OUTPUT_LINES:]))
