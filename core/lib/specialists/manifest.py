"""Read an explicit specialist class folder without running any of its code."""

from __future__ import annotations

import hashlib
import json
import re
import shlex
import stat
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path, PurePosixPath
from typing import NamedTuple, TypedDict, cast

_NAME = re.compile(r"[A-Za-z0-9_-]+")
_VERSION = 1
_SESSION = frozenset(
    [
        "lifetime",
        "mission",
        "policy",
        "harness",
        "model",
        "folder",
        "path",
        "owner_fields",
        "outward",
        "inputs",
        "mcp",
        "secrets",
        "output_schema",
    ]
)
_COMMON = frozenset(["name", "schema", "summary", "mode", "skills", "interface"])
_POLICY = "allow", "ask", "deny", "may_grant"


@dataclass(frozen=True)
class JobInput:
    """One input a job brief can supply."""

    kind: str
    about: str
    required: bool


@dataclass(frozen=True)
class McpSlot:
    """A server slot to bind, with exact tool names for read access."""

    required: bool
    access: str
    tools: tuple[str, ...]


@dataclass(frozen=True)
class Interface:
    """The files a home provides and the command it will be checked with."""

    required: tuple[str, ...]
    optional: tuple[str, ...]
    check: str
    check_timeout: int
    setup: str = ""  # the class's skill that builds a home's interface ("" = none)


@dataclass(frozen=True)
class ClassPolicy:
    """Validated class rules before slot binding or any narrowing."""

    version: int
    allow: tuple[str, ...]
    ask: tuple[str, ...]
    deny: tuple[str, ...]
    may_grant: tuple[str, ...]


@dataclass(frozen=True)
class SpecialistClass:
    """A validated class; only session classes have launch and job declarations."""

    name: str
    schema: int
    summary: str
    mode: str
    skills: tuple[str, ...]
    interface: Interface
    class_sha: str
    lifetime: str = ""
    mission: str = ""
    policy: str = ""
    rules: ClassPolicy | None = None
    harness: str = ""
    model: str = ""
    folder: str = ""
    path: tuple[str, ...] = ()
    owner_fields: tuple[str, ...] = ()
    outward: tuple[str, ...] = ()
    inputs: tuple[tuple[str, JobInput], ...] = ()
    mcp: tuple[tuple[str, McpSlot], ...] = ()
    secrets: tuple[str, ...] = ()
    output_schema: str = ""


class LoadResult(NamedTuple):
    """A class ready to use, or a list of problems that prevent using it."""

    specialist: SpecialistClass | None
    problems: list[str]


class _Fields:
    def __init__(self, value: object, label: str, keys: frozenset[str] | None = None) -> None:
        if not isinstance(value, dict):
            raise TypeError(f"{label}: expected a table or object")
        self.data = cast(dict[str, object], value)
        self.label = label
        if keys is not None and (extra := self.data.keys() - keys):
            raise ValueError(f"{label}: unknown field {min(extra)}")

    def field(self, key: str) -> str:
        return f"{self.label}.{key}"

    def text(self, key: str, default: str | None = None) -> str:
        value = self.data.get(key, default)
        if not isinstance(value, str) or (value != "" and not value.strip()) or "\x00" in value:
            raise ValueError(f"{self.field(key)}: expected text")
        if value == "" and default != "":
            raise ValueError(f"{self.field(key)}: expected non-empty text")
        return value

    def choice(self, key: str, *values: str, default: str | None = None) -> str:
        value = self.text(key, default)
        if value not in values:
            raise ValueError(f"{self.field(key)}: expected one of {', '.join(map(repr, values))}")
        return value

    def integer(self, key: str, default: int | None = None) -> int:
        value = self.data.get(key, default)
        if type(value) is not int or value < 1:
            raise ValueError(f"{self.field(key)}: expected a positive integer")
        return value

    def required(self) -> bool:
        value = self.data.get("required", True)
        if not isinstance(value, bool):
            raise TypeError(f"{self.field('required')}: expected true or false")
        return value

    def strings(self, key: str) -> tuple[str, ...]:
        value = self.data.get(key, [])
        if not isinstance(value, list) or any(not isinstance(s, str) or not s.strip() or "\x00" in s for s in value):
            raise ValueError(f"{self.field(key)}: expected a list of non-empty strings")
        items = tuple(cast(list[str], value))
        if len(set(items)) != len(items):
            raise ValueError(f"{self.field(key)}: duplicate entry")
        return items

    def names(self, key: str) -> tuple[str, ...]:
        return tuple(_name(name, self.field(key)) for name in self.strings(key))

    def paths(self, key: str) -> tuple[str, ...]:
        return tuple(_relative(name, self.field(key)) for name in self.strings(key))

    def table(self, key: str, *keys: str) -> _Fields:
        return _Fields(self.data.get(key, {}), self.field(key), frozenset(keys) if keys else None)


def _name(value: str, label: str) -> str:
    if not _NAME.fullmatch(value):
        raise ValueError(f"{label}: expected a name made of letters, digits, '_' or '-'")
    return value


def _relative(value: str, label: str) -> str:
    if "\\" in value or any(part in {"", ".", ".."} for part in value.split("/")):
        raise ValueError(f"{label}: expected a relative path without empty, '.' or '..' segments")
    return value


def _entry(folder: Path, name: str, *, directory: bool = False) -> Path:
    path = folder
    parts = PurePosixPath(name).parts
    for index, part in enumerate(parts, 1):
        path /= part
        predicate = stat.S_ISDIR if directory or index < len(parts) else stat.S_ISREG
        if not predicate(path.lstat().st_mode):
            kind = "directory" if predicate is stat.S_ISDIR else "regular file"
            raise ValueError(f"{name}: expected a {kind}, not a link or special file")
    return path


def _object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    out: dict[str, object] = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"policy: duplicate field {key}")
        out[key] = value
    return out


def _rule(rule: str, label: str) -> tuple[str, str | None]:
    try:
        return cast("tuple[str, str | None]", vars(import_module("policy"))["_rule"](rule))
    except ValueError as exc:
        raise ValueError(f"{label}: {exc}") from None


def _policy(source: bytes) -> ClassPolicy:
    data = json.loads(source.decode("utf-8"), object_pairs_hook=_object)
    fields = _Fields(data, "policy", frozenset(("version", *_POLICY)))
    version = fields.integer("version")
    if version != _VERSION:
        raise ValueError("policy.version: expected 1")
    rules = {key: fields.strings(key) for key in _POLICY}
    for key, items in rules.items():
        for item in items:
            _rule(item, fields.field(key))
    return ClassPolicy(version, **rules)


def _glob_covers(outer: str, inner: str) -> bool:
    if outer in (inner, "*"):
        return True
    # A single star covers the inner pattern when its fixed ends fit inside the inner's.
    prefix, star, suffix = outer.partition("*")
    if star and "*" not in suffix:
        return inner.startswith(prefix) and inner.endswith(suffix) and len(inner) >= len(prefix) + len(suffix)
    return False


def _covers(rule: tuple[str, str | None], outward: tuple[str, str | None]) -> bool:
    tool, pattern = rule
    target, detail = outward
    if tool == target:
        return pattern is None or pattern == detail
    if not (tool.startswith("mcp__") and target.startswith("mcp__")):
        return False
    if tool == "mcp__*__*":
        return True
    if any(part.count("__") != 1 or "___" in part for part in (tool[5:], target[5:])):
        return False
    server, method = tool[5:].rsplit("__", 1)
    target_server, target_method = target[5:].rsplit("__", 1)
    return _glob_covers(server, target_server) and _glob_covers(method, target_method)


def _check_policy(rules: ClassPolicy, outward: tuple[str, ...], folder: str) -> None:
    barriers = tuple(_rule(item, "policy") for item in (*rules.ask, *rules.deny))
    for item in outward:
        target = _rule(item, "outward")
        if not any(_covers(rule, target) for rule in barriers):
            raise ValueError(f"outward: {item} must be covered by an ask or deny rule")
    if folder:
        for item in rules.allow:
            tool, pattern = _rule(item, "policy.allow")
            if tool in {"Edit", "Write"} and not (pattern and pattern.startswith(("//", "~/"))):
                raise ValueError(f"folder: policy.allow must not grant writes to the third-party folder ({item})")


def _check_file(command: str) -> str:
    words = shlex.split(command)
    if words[:1] == ["python3"]:
        words = words[1:]
    if not words or words[0].removeprefix("./") not in {"check.py", "check"}:
        raise ValueError("interface.check: name the class's check.py or check")
    return words[0].removeprefix("./")


def _interface(fields: _Fields) -> Interface:
    required, optional = fields.paths("required"), fields.paths("optional")
    if set(required).intersection(optional):
        raise ValueError("interface: a path cannot be both required and optional")
    setup = fields.text("setup", "")
    check, timeout = fields.text("check"), fields.integer("check_timeout", 60)
    return Interface(required, optional, check, timeout, _name(setup, "interface.setup") if setup else "")


def _inputs(fields: _Fields) -> tuple[tuple[str, JobInput], ...]:
    items = []
    for name in fields.data:
        entry = fields.table(_name(name, "inputs"), "kind", "about", "required")
        kind = entry.choice("kind", "text", "file", "folder", "url")
        items.append((name, JobInput(kind, entry.text("about"), entry.required())))
    return tuple(items)


def _slots(fields: _Fields) -> tuple[tuple[str, McpSlot], ...]:
    items = []
    for name in fields.data:
        entry = fields.table(_name(name, "mcp"), "required", "access", "tools")
        access, tools = entry.choice("access", "read", "all"), entry.names("tools")
        if access == "read" and not tools:
            raise ValueError(f"{entry.label}.tools: read access needs exact tool names")
        if access == "all" and tools:
            raise ValueError(f"{entry.label}.tools: only read access takes a tool list")
        items.append((name, McpSlot(entry.required(), access, tools)))
    return tuple(items)


class _Session(TypedDict, total=False):
    lifetime: str
    mission: str
    policy: str
    rules: ClassPolicy
    harness: str
    model: str
    folder: str
    path: tuple[str, ...]
    owner_fields: tuple[str, ...]
    outward: tuple[str, ...]
    inputs: tuple[tuple[str, JobInput], ...]
    mcp: tuple[tuple[str, McpSlot], ...]
    secrets: tuple[str, ...]
    output_schema: str


def _session(fields: _Fields, folder: Path, files: dict[str, bytes]) -> _Session:
    lifetime = fields.choice("lifetime", "on-demand", "standing")
    mission, policy = (_relative(fields.text(key), key) for key in ("mission", "policy"))
    harness, model = fields.choice("harness", "", "claude", "pi", default=""), fields.text("model", "")
    if model and harness != "pi":
        raise ValueError("model: set harness to 'pi' to choose a model")
    workdir, search_path = fields.text("folder", ""), fields.paths("path")
    for entry in search_path:
        _entry(folder, entry, directory=True)
    for name in (mission, policy):
        files[name] = _entry(folder, name).read_bytes()
    rules, outward = _policy(files[policy]), fields.strings("outward")
    _check_policy(rules, outward, workdir)
    return _Session(
        output_schema=_output_schema(fields, folder, files),
        lifetime=lifetime,
        mission=mission,
        policy=policy,
        rules=rules,
        harness=harness,
        model=model,
        folder=workdir,
        path=search_path,
        owner_fields=fields.names("owner_fields"),
        outward=outward,
        inputs=_inputs(fields.table("inputs")),
        mcp=_slots(fields.table("mcp")),
        secrets=fields.table("secrets", "names").strings("names"),
    )


def _output_schema(fields: _Fields, folder: Path, files: dict[str, bytes]) -> str:
    name = fields.text("output_schema", "")
    if not name:
        return ""
    name = _relative(name, "output_schema")
    schema = _entry(folder, name).read_bytes()
    if not isinstance(json.loads(schema), dict):
        raise TypeError("output_schema: expected a JSON Schema object")
    files[name] = schema
    return name


def _skill_tree(root: Path, files: dict[str, bytes]) -> None:
    directory = root / "skills"
    try:
        _entry(root, "skills", directory=True)
    except FileNotFoundError:
        return
    pending = list(directory.iterdir())
    while pending:
        path = pending.pop()
        mode = path.lstat().st_mode
        if stat.S_ISDIR(mode):
            pending.extend(path.iterdir())
        elif stat.S_ISREG(mode):
            files[path.relative_to(root).as_posix()] = path.read_bytes()
        else:
            raise ValueError(f"{path.relative_to(root)}: skills must not contain links or special files")


def _digest(files: dict[str, bytes]) -> str:
    digest = hashlib.sha256()
    for name, content in sorted(files.items()):
        label = name.encode("utf-8")
        for part in (label, content):
            digest.update(len(part).to_bytes(8, "big"))
            digest.update(part)
    return digest.hexdigest()


def _load(folder: Path) -> SpecialistClass:
    if not stat.S_ISDIR(folder.lstat().st_mode):
        raise ValueError("expected a class directory, not a link or special file")
    files = {"specialist.toml": _entry(folder, "specialist.toml").read_bytes()}
    data = cast(dict[str, object], import_module("toml_lite").loads(files["specialist.toml"].decode("utf-8")))
    fields = _Fields(data, "specialist.toml", _COMMON | _SESSION)
    name, schema = _name(fields.text("name"), "name"), fields.integer("schema")
    if name != folder.name:
        raise ValueError("name: must equal the class folder name")
    if schema != _VERSION:
        raise ValueError("schema: expected 1")
    mode = fields.choice("mode", "session", "skills")
    if mode == "skills" and (extra := data.keys() & _SESSION):
        raise ValueError(f"{min(extra)}: not allowed in skills mode")
    summary, skills = fields.text("summary"), fields.names("skills")
    interface = _interface(fields.table("interface", "required", "optional", "check", "check_timeout", "setup"))
    check = _check_file(interface.check)
    files[check] = _entry(folder, check).read_bytes()
    session: _Session = _session(fields, folder, files) if mode == "session" else {}
    for skill in (*skills, *filter(None, [interface.setup])):
        _entry(folder, f"skills/{skill}/SKILL.md")
    _skill_tree(folder, files)
    return SpecialistClass(name, schema, summary, mode, skills, interface, _digest(files), **session)


def load(folder: Path) -> LoadResult:
    """Read and fingerprint a class, or report why it is unusable without raising."""
    try:
        return LoadResult(_load(folder), [])
    except (TypeError, ValueError, OSError, RecursionError) as exc:
        return LoadResult(None, [f"{folder}: {exc}"])
