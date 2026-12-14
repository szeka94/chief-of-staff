"""Discover source declarations and record exact program approvals without importing sources."""

from __future__ import annotations

import ast
import fcntl
import hashlib
import json
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from typing import NamedTuple, cast

from bus.schedule import Schedule, parse

_STEM = r"[a-zA-Z0-9][a-zA-Z0-9_-]*"
_INITIATIVE = r"[a-zA-Z0-9_-]+"
_PROGRAM = re.compile(rf"(?:sources|initiatives/{_INITIATIVE}/sources|signals/lookups)/{_STEM}\.py")
_TIMEOUT = 30
_LEGACY_INTERVAL = 300


@dataclass(frozen=True)
class SourceSpec:
    """A named source, with its schedule, execution context and approval snapshot."""

    name: str
    program: Path
    schedule: Schedule
    argv: tuple[str, ...]
    home: Path
    scope: str = ""
    secrets: tuple[str, ...] = ()
    timeout: int = _TIMEOUT
    on_missed: str = "once"
    access: str = "read"
    replaces: tuple[str, ...] = ()
    approved_sha: str | None = None
    rel_path: str = ""
    sha256: str = ""


class ApprovedProgram(NamedTuple):
    """The hash Ann approved for an install-relative program."""

    rel_path: str
    sha256: str
    approved_at: float


def _digest(code: bytes, declaration: bytes | None) -> str:
    # Length framing prevents moving bytes between the program and its declaration.
    digest = hashlib.sha256(code) if declaration is None else hashlib.sha256()
    if declaration is not None:
        digest.update(len(code).to_bytes(8, "big"))
        digest.update(code)
        digest.update(declaration)
    return digest.hexdigest()


def _optional_bytes(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def spec_sha256(program: Path, toml_path: Path | None = None) -> str:
    """Hash the program and its optional adjacent declaration as one approval unit."""
    return _digest(program.read_bytes(), _optional_bytes(toml_path or program.with_suffix(".toml")))


def _read_approvals(path: Path) -> dict[str, dict[str, object]]:
    text = _optional_bytes(path)
    data: object = json.loads(text) if text is not None else {}
    if not isinstance(data, dict) or any(not isinstance(row, dict) for row in data.values()):
        raise ValueError("approved.json must map program paths to approval records")
    return cast(dict[str, dict[str, object]], data)


def load_approved(bus_dir: Path) -> dict[str, str]:
    """Read approved hashes by home-relative program path."""
    return {
        path: sha
        for path, row in _read_approvals(bus_dir / "approved.json").items()
        if isinstance(sha := row.get("sha256"), str)
    }


def _target_path(target: str) -> str:
    if target.startswith("lookup:"):
        path = f"signals/lookups/{target.removeprefix('lookup:')}.py"
    elif "/" in target:
        path = target
    elif "." in target:
        initiative, _, stem = target.partition(".")
        path = f"initiatives/{initiative}/sources/{stem}.py"
    else:
        path = f"sources/{target}.py"
    if not _PROGRAM.fullmatch(path):
        raise ValueError(f"invalid program target: {target!r}")
    return path


def _inside(program: Path, folder: Path) -> None:
    for path in (program, program.with_suffix(".toml")):
        if not path.resolve().is_relative_to(folder.resolve()):
            raise ValueError(f"program or sidecar escapes {folder}: {path}")


def approve_program(home: Path, bus_dir: Path, target: str, *, now: float) -> ApprovedProgram:
    """Record approval for exactly the current program and sidecar bytes."""
    rel_path = _target_path(target)
    program = home / rel_path
    _inside(program, home)
    record = ApprovedProgram(rel_path, spec_sha256(program), now)
    bus_dir.mkdir(parents=True, exist_ok=True)
    path = bus_dir / "approved.json"
    with path.with_suffix(".lock").open("a", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = _read_approvals(path)
        data[rel_path] = {"sha256": record.sha256, "approved_at": record.approved_at}
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, allow_nan=False) + "\n", encoding="utf-8")
        tmp.replace(path)
    return record


def _names(raw: Mapping[str, object], field: str, pattern: str) -> tuple[str, ...]:
    value = raw.get(field, [])
    if not isinstance(value, list) or not all(isinstance(name, str) and re.fullmatch(pattern, name) for name in value):
        raise ValueError(f"{field} must list valid names")
    return tuple(cast(list[str], value))


@dataclass(frozen=True)
class _Declaration:
    schedule: Schedule
    secrets: tuple[str, ...] = ()
    timeout: int = _TIMEOUT
    on_missed: str = "once"
    replaces: tuple[str, ...] = ()


def _native(program: Path, declaration: bytes) -> _Declaration:
    raw = cast(Mapping[str, object], import_module("flat_toml").loads(declaration.decode("utf-8")))
    if raw.keys() - {"schedule", "secrets", "timeout", "on_missed", "access", "replaces"}:
        raise ValueError(f"{program}: unknown source setting")
    schedule = raw.get("schedule")
    timeout = raw.get("timeout", _TIMEOUT)
    missed = raw.get("on_missed", "once")
    if not isinstance(schedule, str):
        raise TypeError(f"{program}: schedule must be a string")
    if type(timeout) is not int or timeout <= 0:
        raise ValueError(f"{program}: timeout must be a positive integer")
    if not isinstance(missed, str) or missed not in ("once", "skip") or raw.get("access", "read") != "read":
        raise ValueError(f"{program}: expected read access and on_missed once or skip")
    return _Declaration(
        parse(schedule),
        secrets=_names(raw, "secrets", r"[a-zA-Z_][a-zA-Z_0-9]*"),
        timeout=timeout,
        on_missed=missed,
        replaces=_names(raw, "replaces", _STEM),
    )


def _assignment(node: ast.stmt) -> tuple[str, ast.expr] | None:
    if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
        return node.targets[0].id, node.value
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
        return node.target.id, node.value
    return None


def _number(node: ast.expr, values: dict[str, float]) -> float | None:
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return cast(float, node.value)
    if isinstance(node, ast.Name):
        return values.get(node.id)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
        left, right = _number(node.left, values), _number(node.right, values)
        if left is not None and right is not None:
            return left * right
    return None


def _legacy_classes(body: list[ast.stmt], values: dict[str, float]) -> list[ast.ClassDef]:
    classes = []
    for node in body:
        if isinstance(node, ast.ClassDef):
            classes.append(node)
        if isinstance(node, ast.If):
            # A legacy timer guards its class with a positive module constant.
            test = node.test
            enabled = _number(test.left, values) if isinstance(test, ast.Compare) else None
            if enabled is not None and isinstance(test, ast.Compare) and len(test.ops) == 1:
                bound = _number(test.comparators[0], values)
                if isinstance(test.ops[0], ast.Gt) and bound is not None:
                    classes.extend(_legacy_classes(node.body if enabled > bound else node.orelse, values))
                    continue
            classes.extend(_legacy_classes(node.body + node.orelse, values))
    return classes


def _is_source(base: ast.expr, aliases: set[str]) -> bool:
    return (isinstance(base, ast.Name) and base.id in aliases) or (
        isinstance(base, ast.Attribute) and base.attr == "Source"
    )


def _legacy_interval(code: bytes, program: Path) -> float | None:
    # Inspect metadata only. Importing here would run unapproved code outside the child boundary.
    tree = ast.parse(code, filename=str(program))
    values: dict[str, float] = {}
    aliases = {"Source"}
    for node in tree.body:
        if (item := _assignment(node)) and (value := _number(item[1], values)) is not None:
            values[item[0]] = value
        if isinstance(node, ast.ImportFrom) and node.module == "watch":
            aliases.update(alias.asname for alias in node.names if alias.name == "Source" and alias.asname)
    for cls in _legacy_classes(tree.body, values):
        if any(_is_source(base, aliases) for base in cls.bases):
            for stmt in cls.body:
                if (item := _assignment(stmt)) and item[0] == "every":
                    seconds = _number(item[1], values)
                    return seconds if seconds is not None and seconds > 0 else _LEGACY_INTERVAL
            return _LEGACY_INTERVAL
    return None


class _Scope(NamedTuple):
    home: Path
    root: Path
    target: Path
    name: str
    approved: dict[str, str]


def _command(program: Path, ctx: _Scope, *, legacy: bool) -> tuple[str, ...]:
    if not legacy:
        return sys.executable, str(program)
    adapter = (
        "import sys; sys.path.insert(0, sys.argv[1]); from bus.legacy_source import main; "
        "raise SystemExit(main(sys.argv[2:]))"
    )
    return sys.executable, "-c", adapter, str(ctx.root / "core" / "lib"), str(program), str(ctx.target)


def _declaration(program: Path, code: bytes, sidecar: bytes | None) -> _Declaration | None:
    if sidecar is not None:
        return _native(program, sidecar)
    interval = _legacy_interval(code, program)
    return None if interval is None else _Declaration(Schedule("every", interval=interval))


def _spec(program: Path, ctx: _Scope, *, installed: bool) -> SourceSpec | None:
    _inside(program, ctx.home if installed else ctx.root / "core")
    code = program.read_bytes()
    if not code.strip():
        return None
    sidecar = _optional_bytes(program.with_suffix(".toml"))
    declared = _declaration(program, code, sidecar)
    if declared is None:
        return None
    rel = program.relative_to(ctx.home).as_posix() if installed else ""
    name = f"{ctx.name}.{program.stem}" if ctx.name else program.stem
    return SourceSpec(
        name,
        program,
        declared.schedule,
        _command(program, ctx, legacy=sidecar is None),
        home=ctx.target,
        scope=ctx.name,
        rel_path=rel,
        approved_sha=ctx.approved.get(rel),
        sha256=_digest(code, sidecar),
        secrets=declared.secrets,
        timeout=declared.timeout,
        on_missed=declared.on_missed,
        replaces=declared.replaces,
    )


def _load_scope(ctx: _Scope) -> list[SourceSpec]:
    folders = [ctx.root / "core" / "sources"]
    if not ctx.name:
        folders.append(ctx.root / "core" / "bus-sources")
    folders.append(ctx.target / "sources")
    programs: dict[str, Path] = {}
    for folder in folders:
        for program in sorted(folder.glob("*.py")):
            if folder == folders[0] and program.name in {"initiative_loops.py", "specialist_health.py"}:
                continue  # These bundled sources belong to the classic watch.
            if re.fullmatch(_STEM, program.stem):
                programs[program.stem] = program
    specs = []
    for stem, program in programs.items():
        if not ctx.name and stem == "initiative_inbox":
            continue
        if spec := _spec(program, ctx, installed=program.parent == folders[-1]):
            specs.append(spec)
    replaced = {stem for spec in specs for stem in spec.replaces}
    prefix = f"{ctx.name}." if ctx.name else ""
    return [spec for spec in specs if spec.name.removeprefix(prefix) not in replaced or spec.argv[1] != "-c"]


def load_all(home: Path, root: Path, bus_dir: Path) -> list[SourceSpec]:
    """Load manager and initiative sources, with local overrides in each scope."""
    approved = load_approved(bus_dir)
    specs = _load_scope(_Scope(home, root, home, "", approved))
    initiatives = cast(dict[str, Path], import_module("instance").initiative_managers(home))
    for name, target in initiatives.items():
        if not re.fullmatch(_INITIATIVE, name):
            raise ValueError(f"invalid initiative name: {name!r}")
        specs.extend(_load_scope(_Scope(home, root, target, name, approved)))
    return specs
