"""Interpret a play without a model or a dependency on the hub server."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import cast

from .manifest import read_record, write_json
from .mcp_client import McpClient, ToolReply
from .model import (
    VERSION,
    CueFile,
    Cursor,
    PlaySpec,
    name_token,
    object_data,
    parse_cue,
    seconds,
    session_id,
    string,
    strings,
)

_COMMANDS = {"cos", "cos-bus", "specialist"}
_CHANNEL = "notifications/claude/channel"


def scoped_path(directory: Path, path: Path) -> Path:
    """Resolve a path and fail closed if it leaves its envelope."""
    path = (directory / path).resolve()
    if not path.is_relative_to(directory):
        raise ValueError(f"path leaves the demo folder: {path}")
    return path


def _cursor_path(demo_dir: Path, session: str) -> Path:
    return scoped_path(demo_dir, Path("sessions") / f"{session_id(session)}.json")


def _save(demo_dir: Path, cursor: Cursor) -> None:
    path = _cursor_path(demo_dir, cursor.session)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, {"version": VERSION, **asdict(cursor)})


def load_or_create_cursor(demo_dir: Path, session: str, spec: PlaySpec, *, resume: bool = False) -> Cursor:
    """Open only this role's cursor; never retry an interrupted cue implicitly."""
    path = _cursor_path(demo_dir, session)
    if not resume:
        if path.exists():
            raise ValueError("session already exists; use --resume")
        cursor = Cursor(session, spec.role)
        _save(demo_dir, cursor)
        return cursor
    raw = object_data(json.loads(path.read_text(encoding="utf-8")))
    if (raw.get("version"), raw.get("session"), raw.get("role")) != (VERSION, session, spec.role):
        raise ValueError("cursor does not belong to this session and role")
    if raw.get("in_flight") is not None:
        raise ValueError(f"cannot resume an interrupted cue: {raw['in_flight']}")
    first, cues = raw.get("first_done"), raw.get("done_cues")
    if not isinstance(first, bool) or not isinstance(cues, list):
        raise TypeError("invalid session cursor")
    return Cursor(session, spec.role, first, [name_token(cue) for cue in cues], strings(raw.get("vars")))


def _cues(demo_dir: Path, role: str) -> Path:
    return scoped_path(demo_dir, Path("cues") / name_token(role))


def write_cue(demo_dir: Path, cue: CueFile) -> Path:
    """Drop a complete cue file into a role's inbox."""
    path = scoped_path(demo_dir, _cues(demo_dir, cue.role) / f"{name_token(cue.id)}.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, {"version": VERSION, **asdict(cue)})
    return path


def _resolve(value: object, variables: dict[str, str]) -> object:
    if isinstance(value, list):
        return [_resolve(item, variables) for item in value]
    if not isinstance(value, dict):
        return value
    if set(value) == {"$ref"}:
        name = string(value["$ref"])
        if name not in variables:
            raise ValueError(f"missing play variable {name}")
        return variables[name]
    return {key: _resolve(item, variables) for key, item in value.items()}


def _match(when: dict[str, str], event: Mapping[str, object]) -> bool:
    return all(
        re.search(value, string(event.get(key, ""))) is not None if key == "text" else event.get(key) == value
        for key, value in when.items()
    )


def _push_event(params: dict[str, object]) -> dict[str, object]:
    meta = object_data(params.get("meta", {}))
    content = string(params.get("content", ""))
    header, separator, body = content.partition("\n\n")
    # The mailbox renders a sender line before the body. Match the message, not that line.
    prefix = f"{meta.get('kind')} from {meta.get('sender')} ("
    return {**meta, "input": "push", "text": body if separator and header.startswith(prefix) else content}


def _atomic_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as tmp:
        draft = Path(tmp) / path.name
        draft.write_text(text, encoding="utf-8")
        draft.replace(path)


@dataclass(frozen=True)
class PlayDeps:
    """The envelope and effects available to a play."""

    demo_dir: Path
    screen: Callable[[str], None]
    sleep: Callable[[float], None]
    runner: Callable[[list[str], Path], ToolReply]
    gate: Callable[[dict[str, object]], dict[str, object]]


class PlayRunner:
    """Run one role's rules serially, saving its cursors at input boundaries."""

    def __init__(self, spec: PlaySpec, cursor: Cursor, client: McpClient, deps: PlayDeps) -> None:
        self.spec, self.cursor, self.client, self.deps = spec, cursor, client, deps
        self.last = ToolReply("")

    def status(self, state: str) -> None:
        """Report Herdr's agent state using an OSC 7501 frame."""
        self.deps.screen(f"\x1b]7501;app=claude-code:state={state}\x07")
        self.client.observe("status", state=state)

    def _capture(self, captures: object) -> None:
        for name, regex in strings(captures).items():
            try:
                found = re.search(regex, self.last.text)
            except re.error as exc:
                raise ValueError(f"bad capture regex for {name}: {exc}") from exc
            if found is None or len(found.groups()) != 1 or found[1] is None:
                raise ValueError(f"capture {name} needs one matching group")
            self.cursor.vars[name] = found[1]

    def _call(self, data: dict[str, object]) -> None:
        self.last = self.client.call_tool(string(data.get("name")), object_data(data.get("arguments", {})))
        self._capture(data.get("capture", {}))

    def _gate(self, data: dict[str, object]) -> None:
        result = self.deps.gate({"tool": string(data.get("tool")), "input": object_data(data.get("input"))})
        self.client.observe("gate", **result)
        self.last = ToolReply(json.dumps(result), is_error=result.get("decision") != "allow")
        if "capture_denial" in data and result.get("denial"):
            self.cursor.vars[name_token(data["capture_denial"])] = string(result["denial"])

    def _run(self, data: dict[str, object]) -> None:
        raw = data.get("argv")
        if not isinstance(raw, list) or not raw:
            raise ValueError("run needs a command argv")
        argv = [string(part) for part in raw]
        if argv[0] not in _COMMANDS:
            raise ValueError(f"command not allowed in a play: {argv[0]}")
        self.last = self.deps.runner(argv, self.deps.demo_dir)
        tool = " ".join(argv[:2])
        self.client.observe("result", tool=tool, is_error=self.last.is_error, text=self.last.text)
        self.deps.screen(self.last.text + "\n")
        self._capture(data.get("capture", {}))

    def _expect(self, data: dict[str, object]) -> None:
        contains = string(data.get("contains", ""))
        is_error = data.get("is_error", self.last.is_error)
        if contains not in self.last.text or self.last.is_error is not is_error:
            raise ValueError(f"expected result containing {contains!r} (is_error={is_error})")

    def _write(self, data: dict[str, object]) -> None:
        path = scoped_path(self.deps.demo_dir, Path(string(data.get("path"))))
        _atomic_text(path, string(data.get("text")))

    def _notify(self, data: dict[str, object]) -> None:
        self.client.notify(string(data.get("method")), object_data(data.get("params", {})))

    def _execute(self, step: str, value: object) -> None:
        data = _resolve(value, self.cursor.vars)
        if step == "say":
            self.deps.screen(string(data) + "\n")
        elif step == "think":
            self.deps.sleep(seconds(data))
        elif step != "ignore":
            handlers = {
                "write": self._write,
                "call": self._call,
                "gate_check": self._gate,
                "expect": self._expect,
                "run": self._run,
                "notify": self._notify,
            }
            handlers[step](object_data(data))

    def _bind_match(self, when: dict[str, str], event: Mapping[str, object]) -> None:
        if "text" in when and (match := re.search(when["text"], string(event.get("text", "")))):
            self.cursor.vars.update({key: value for key, value in match.groupdict().items() if value is not None})

    def _step(self, event: Mapping[str, object]) -> bool:
        rules = [rule for rule in self.spec.rules if _match(rule.when, event)]
        if not rules:
            return False
        self.status("working")
        try:
            for rule in rules:
                self._bind_match(rule.when, event)
                for step, value in rule.steps:
                    self._execute(step, value)
        except (ValueError, TypeError, OSError, EOFError) as exc:
            self.client.observe("error", text=str(exc))
            self.status("error")
            raise
        self.status("idle")
        return True

    def step_first(self, text: str) -> bool:
        """Accept the first launch message once, including an empty message."""
        if self.cursor.first_done:
            return False
        matched = self._step({"input": "first", "text": text})
        self.cursor.first_done = True
        _save(self.deps.demo_dir, self.cursor)
        return matched

    def step_pushes(self) -> int:
        """Play available channel messages without blocking a cue or typed input."""
        count = 0
        for push in self.client.drain_pushes():
            if push["method"] == _CHANNEL:
                count += self._step(_push_event(object_data(push["params"])))
        if count:
            _save(self.deps.demo_dir, self.cursor)
        return count

    def step_cues(self) -> int:
        """Consume cue files in name order, journaling before acting."""
        count = 0
        folder = _cues(self.deps.demo_dir, self.spec.role)
        for offered in sorted(folder.glob("*.json")):
            path = scoped_path(self.deps.demo_dir, offered)
            if path != offered or not path.is_file():
                raise ValueError(f"not a regular cue file: {offered}")
            cue = parse_cue(object_data(json.loads(path.read_text(encoding="utf-8"))))
            if cue.role != self.spec.role or cue.id != path.stem:
                raise ValueError("cue does not match its role or file name")
            if cue.id in self.cursor.done_cues:
                path.unlink()
                continue
            self._finish_cue(cue)
            path.unlink()
            self.client.observe("cue_done", cue=cue.id, name=cue.name)
            count += 1
        return count

    def _finish_cue(self, cue: CueFile) -> None:
        self.cursor.in_flight = cue.id
        _save(self.deps.demo_dir, self.cursor)
        self._step({"input": "cue", "name": cue.name})
        self.cursor.done_cues.append(cue.id)
        self.cursor.in_flight = None
        _save(self.deps.demo_dir, self.cursor)

    def step_input(self, *, typed: str = "", timer: str = "") -> bool:
        """Deliver a typed line or an explicitly fired timer to the play."""
        if not typed.strip() and not timer:
            return False
        event = {"input": "timer", "name": timer} if timer else {"input": "typed", "text": typed}
        matched = self._step(event)
        if matched:
            _save(self.deps.demo_dir, self.cursor)
        return matched


@dataclass(frozen=True)
class FeedCue:
    """A beat input applied to the demo's feed directory."""

    directory: Path

    def _file(self, path: Path) -> Path:
        resolved = scoped_path(self.directory, path)
        if not resolved.is_relative_to(self.directory / "feed"):
            raise ValueError("demo feed input must stay in feed/")
        return resolved

    def apply(self, cue: dict[str, object]) -> None:
        """Release the next records or change a local input table."""
        if cue["op"] == "set_json":
            write_json(self._file(Path(string(cue["path"]))), object_data(cue["data"]))
            return
        path = self._file(Path("feed/cursor.json"))
        released = read_record(path)
        indices = set(cast(list[int], released["released"]))
        lines = self._file(Path("feed/events.jsonl")).read_text(encoding="utf-8").splitlines()
        indices.update(_selection(cue, lines, indices))
        write_json(path, {"released": sorted(indices)})


def _selection(cue: dict[str, object], lines: list[str], released: set[int]) -> list[int]:
    remaining = [index for index in range(len(lines)) if index not in released]
    if "count" in cue:
        count = cast(int, cue["count"])
        if len(remaining) < count:
            raise ValueError("not enough unreleased demo feed records")
        return remaining[:count]
    keys = {name_token(key) for key in cast(list[str], cue["keys"])}
    matching = {index: object_data(json.loads(lines[index])).get("key") for index in remaining}
    chosen = [index for index, key in matching.items() if isinstance(key, str) and key in keys]
    if {matching[index] for index in chosen} != keys:
        raise ValueError("unknown or already released demo feed key")
    return chosen
