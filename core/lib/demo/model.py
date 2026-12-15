"""Identity and on-disk records for a demo folder."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from hashlib import sha256
from math import isfinite
from pathlib import Path
from typing import NamedTuple, cast
from uuid import UUID

VERSION = 1


@dataclass(frozen=True)
class MachineContext:
    """The caller's paths and environment, supplied by the entry point."""

    env: Mapping[str, str]
    user_home: Path
    cwd: Path
    uid: int
    root: Path


class Marker(NamedTuple):
    """Identity of a demo at its resolved location."""

    directory: Path
    key: str

    def data(self) -> dict[str, object]:
        """Fields shared by the marker and manifest."""
        return {"version": VERSION, "dir": str(self.directory), "key": self.key}


class OutsideEntry(NamedTuple):
    """A path reserved for creation or identified by its device and inode."""

    kind: str
    path: Path
    dev: int | None = None
    ino: int | None = None

    def data(self) -> dict[str, object]:
        """Return the journal record for this entry."""
        data = {"kind": self.kind, "path": str(self.path)}
        if self.dev is None:
            return {**data, "state": "reserved"}
        return {**data, "state": "made", "dev": self.dev, "ino": self.ino}


class Manifest(NamedTuple):
    """A demo's outside-path journal."""

    marker: Marker
    outside: tuple[OutsideEntry, ...] = ()

    def data(self) -> dict[str, object]:
        """Return the journal with its demo identity."""
        return {**self.marker.data(), "outside": [entry.data() for entry in self.outside]}


def derive_key(demo_dir: Path) -> str:
    """Derive a short place key from the already resolved demo folder."""
    return f"demo-{sha256(str(demo_dir).encode('utf-8')).hexdigest()[:6]}"


def parse_marker(raw: dict[str, object]) -> Marker:
    """Check the version, absolute path and matching place key."""
    version, directory, key = (raw.get(name) for name in ("version", "dir", "key"))
    if type(version) is not int or version != VERSION or not isinstance(directory, str):
        raise ValueError("invalid demo marker identity")
    path = Path(directory)
    if not path.is_absolute() or "\0" in directory or key != derive_key(path):
        raise ValueError("invalid demo marker path or key")
    return Marker(path, derive_key(path))


@dataclass(frozen=True)
class TerminalPlace:
    """The demo window's metadata for one terminal."""

    terminal: str
    space: str
    tab: str
    folder: Path


@dataclass(frozen=True)
class CueFile:
    """One durable, named input addressed to a play."""

    id: str
    role: str
    name: str
    beat: str
    created: float


@dataclass(frozen=True)
class PlayRule:
    """A validated trigger and an ordered list of actions."""

    id: str
    when: dict[str, str]
    steps: tuple[tuple[str, object], ...]


@dataclass(frozen=True)
class PlaySpec:
    """The script for one role and wire mode."""

    role: str
    bridge: str
    rules: tuple[PlayRule, ...]


@dataclass
class Cursor:
    """Completed work and captured values for one conversation."""

    session: str
    role: str
    first_done: bool = False
    done_cues: list[str] = field(default_factory=list)
    vars: dict[str, str] = field(default_factory=dict)
    in_flight: str | None = None


_MATCHES = {
    "first": {"text"},
    "typed": {"text"},
    "push": {"kind", "sender", "label", "text"},
    "cue": {"name"},
    "timer": {"name"},
}
_STEPS = {"say", "think", "call", "notify", "gate_check", "write", "run", "expect", "ignore"}


def object_data(raw: object) -> dict[str, object]:
    """Require a JSON object, rather than a scalar or list."""
    if not isinstance(raw, dict) or not all(isinstance(key, str) for key in raw):
        raise ValueError("expected a JSON object")
    return cast(dict[str, object], raw)


def strings(raw: object) -> dict[str, str]:
    """Require an object containing only string values."""
    return {key: string(value) for key, value in object_data(raw).items()}


def string(raw: object) -> str:
    """Require a JSON string."""
    if not isinstance(raw, str):
        raise TypeError("expected a string")
    return raw


def name_token(raw: object) -> str:
    """Require a nonempty, path-safe name or dotted role."""
    text = string(raw)
    if not re.fullmatch(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*", text):
        raise ValueError(f"invalid demo name: {text!r}")
    return text


def session_id(raw: object) -> str:
    """Require the canonical lowercase UUID spelling used in session paths."""
    text = string(raw)
    if str(UUID(text)) != text:
        raise ValueError("session id must be a lowercase UUID")
    return text


def _rule(raw: object) -> PlayRule:
    data = object_data(raw)
    when = strings(data.get("when"))
    allowed = _MATCHES.get(when.get("input", ""))
    if allowed is None or when.keys() - {"input", *allowed}:
        raise ValueError("invalid play trigger")
    if "text" in when:
        try:
            re.compile(when["text"])
        except re.error as exc:
            raise ValueError(f"bad trigger regex: {exc}") from exc
    actions = data.get("do")
    if not isinstance(actions, list) or not actions:
        raise ValueError("play rule needs steps")
    return PlayRule(name_token(data.get("id")), when, tuple(_step(action) for action in actions))


def _references(value: object) -> None:
    if isinstance(value, dict):
        if "$ref" in value:
            if set(value) != {"$ref"}:
                raise ValueError("a play reference must only contain $ref")
            name_token(value["$ref"])
        else:
            for item in value.values():
                _references(item)
    elif isinstance(value, list):
        for item in value:
            _references(item)


def _step(action: object) -> tuple[str, object]:
    data = object_data(action)
    if len(data) != 1 or data.keys() - _STEPS:
        raise ValueError("expected one supported play action")
    key, value = next(iter(data.items()))
    _references(value)
    if key == "say":
        if not isinstance(value, dict) or "$ref" not in value:
            string(value)
    elif key == "think":
        seconds(value)
    elif key == "ignore":
        if value is not True:
            raise ValueError("ignore must be true")
    else:
        object_data(value)
    return key, value


def seconds(raw: object) -> float:
    """Require a finite nonnegative interval in seconds."""
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not isfinite(raw) or raw < 0:
        raise ValueError("expected nonnegative seconds")
    return float(raw)


def parse_play(raw: dict[str, object]) -> PlaySpec:
    """Check the play version, role, bridge and rule shapes."""
    rules = raw.get("rules")
    bridge = string(raw.get("bridge"))
    if (
        type(raw.get("version")) is not int
        or raw["version"] != VERSION
        or bridge not in ("claude", "pi")
        or not isinstance(rules, list)
    ):
        raise ValueError("invalid play version, bridge or rules")
    parsed = tuple(_rule(rule) for rule in rules)
    if len({rule.id for rule in parsed}) != len(parsed):
        raise ValueError("duplicate play rule id")
    return PlaySpec(name_token(raw.get("role")), bridge, parsed)


def parse_cue(raw: dict[str, object]) -> CueFile:
    """Check the durable cue record before running a rule."""
    if type(raw.get("version")) is not int or raw["version"] != VERSION:
        raise ValueError("invalid cue version")
    return CueFile(
        name_token(raw.get("id")),
        name_token(raw.get("role")),
        name_token(raw.get("name")),
        name_token(raw.get("beat")),
        seconds(raw.get("created")),
    )


@dataclass(frozen=True)
class Beat:
    """A tour step: inputs, observations and what a person sees."""

    id: str
    phase: str
    title: str
    cue: tuple[dict[str, object], ...]
    after: tuple[dict[str, object], ...]
    see: str


_CUE_FIELDS = {
    "agent_cue": {"agent", "name"},
    "advance_clock": {"seconds"},
    "owner_answer": {"title_contains", "choice"},
    "release_feed": {"count"},
    "set_json": {"path", "data"},
    "bus_cmd": {"args"},
    "cos_cmd": {"args"},
}
_CHECK_FIELDS = {
    "result": {"agent", "tool", "contains", "is_error"},
    "push": {"agent", "kind", "contains"},
    "gate": {"agent", "decision"},
    "tabs": {"space", "names"},
    "attention_item": {"state", "contains"},
    "unchanged_home": set(),
    "guard_clean": set(),
    "log_entry": {"entry_type", "contains"},
    "file_exists": {"path", "exists"},
}


def _beat_field(key: str, value: object) -> None:
    if key == "seconds":
        seconds(value)
        return
    if key == "choice":
        string(value)
    elif key == "data":
        object_data(value)
    elif key == "count" and type(value) is int and value >= 0:
        return
    elif key in {"names", "args", "keys"} and isinstance(value, list):
        for item in value:
            string(item)
    elif (key in {"is_error", "exists"} and isinstance(value, bool)) or (
        key not in {"names", "args", "keys", "is_error", "exists", "count"} and string(value)
    ):
        return
    else:
        raise ValueError(f"invalid beat field: {key}")


def _beat_steps(raw: object, tag: str, schemas: dict[str, set[str]]) -> tuple[dict[str, object], ...]:
    if not isinstance(raw, list):
        raise TypeError(f"beat needs a {tag} list")
    result = []
    for item in raw:
        row = object_data(item)
        operation = string(row.get(tag))
        fields = schemas.get(operation)
        if operation == "owner_answer" and "note" in row:
            fields = {*_CUE_FIELDS[operation], "note"}
        if operation == "release_feed" and "keys" in row:
            fields = {"keys"}
        if operation in {"gate", "log_entry", "push", "result"} and fields is not None and "count" in row:
            fields = {*fields, "count"}
        if fields is None or row.keys() != {tag, *fields}:
            raise ValueError(f"invalid beat {tag}: {row}")
        for key in fields:
            _beat_field(key, row[key])
        if row.get(tag) == "attention_item" and row["state"] not in ("open", "answered"):
            raise ValueError("attention_item state must be open or answered")
        result.append(row)
    return tuple(result)


def parse_beat(raw: dict[str, object], stem: str) -> Beat:
    """Validate a beat's identity, register names and required arguments."""
    if type(raw.get("version")) is not int or raw["version"] != VERSION:
        raise ValueError("invalid beat version")
    identity = name_token(raw.get("id"))
    if identity != stem or not re.fullmatch(r"[0-9]{3}-[a-z0-9]+(?:-[a-z0-9]+)*", identity):
        raise ValueError(f"invalid beat id for {stem}: {identity}")
    cue = _beat_steps(raw.get("cue"), "op", _CUE_FIELDS)
    after = _beat_steps(raw.get("after"), "check", _CHECK_FIELDS)
    title, see = string(raw.get("title")), string(raw.get("see"))
    if not after or not title.strip() or not see.strip():
        raise ValueError("a beat needs after checks, a title and what to see")
    return Beat(identity, name_token(raw.get("phase")), title, cue, after, see)
