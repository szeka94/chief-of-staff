"""Read the public items in a Codex terminal's own rollout."""

from __future__ import annotations

import json
import os
import re
import stat
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, NamedTuple
from uuid import UUID

import codex_home

NAME = re.compile(r"[A-Za-z0-9_.:-]{1,120}")
MARKER = re.compile(r"\nHerdr launch ID: [0-9a-f]{32}\Z")
UUID_VERSION = 7
HEADER_MAX = 8 * 1024 * 1024
MILLISECOND = 1_000_000
SECOND = 1000
Row = dict[str, Any]


def validate(row: Row, cwd: str, session: str) -> None:
    """Reject another folder, a child conversation or an unexpected session."""
    meta = row.get("payload")
    if (
        row.get("type") != "session_meta"
        or not isinstance(meta, dict)
        or meta.get("id") != session
        or meta.get("parent_thread_id")
        or not cwd
        or not meta.get("cwd")
        or Path(meta["cwd"]).resolve() != Path(cwd).resolve()
    ):
        raise ValueError("unbound Codex thread")


def locate(home: Path, cwd: str, session: str) -> Path | None:
    """Use the date in a UUIDv7 and check both adjacent days for local time."""
    try:
        ident = UUID(session)
        if str(ident) != session or ident.version != UUID_VERSION:
            return None
        day = datetime.fromtimestamp((ident.int >> 80) / SECOND, timezone.utc)
        days = [(day + timedelta(days=offset)).strftime("%Y/%m/%d") for offset in (0, -1, 1)]
        for folder in (store / name for store in codex_home.stores(home) for name in days):
            for path in folder.glob(f"rollout-*-{session}.jsonl"):
                if path.resolve() == path and path.is_file():
                    # Opened without following a link, and only kept when it is still a plain file.
                    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as src:
                        if not stat.S_ISREG(os.fstat(src.fileno()).st_mode):
                            continue
                        validate(json.loads(src.readline(HEADER_MAX)), cwd, session)
                    return path
    except (ValueError, TypeError, OSError, OverflowError, AttributeError):
        return None
    return None


def item(row: Row) -> Row:
    """Read completed public items only, ignoring model context and wrapper payloads."""
    payload = row.get("payload")
    if row.get("type") != "event_msg" or not isinstance(payload, dict) or payload.get("type") != "item_completed":
        return {}
    result = payload.get("item")
    return result if isinstance(result, dict) else {}


def text(entry: Row) -> str:
    """Keep only text segments of public user and assistant messages."""
    content = entry.get("content")
    if entry.get("type") not in ("UserMessage", "AgentMessage") or not isinstance(content, list):
        return ""
    return "\n".join(
        c["text"]
        for c in content
        if isinstance(c, dict) and c.get("type") in ("text", "Text") and isinstance(c.get("text"), str)
    )


def _name(value: object, fallback: str) -> str:
    return value if isinstance(value, str) and NAME.fullmatch(value) else fallback


def activity(row: Row) -> tuple[str, bool] | None:
    """Track transient requests separately from the tools they invoke."""
    payload = row.get("payload")
    if not isinstance(payload, dict):
        return None
    kind = payload.get("type")
    if row.get("type") == "event_msg" and kind in ("task_started", "turn_aborted", "task_complete"):
        return "", False
    if row.get("type") == "response_item" and kind in (
        "custom_tool_call",
        "function_call",
        "custom_tool_call_output",
        "function_call_output",
    ):
        call = _name(payload.get("call_id"), "")
        if call:
            return call, not kind.endswith("_output")
    return None


class Step(NamedTuple):
    """Tool metadata safe to display without exposing arguments, output or patches."""

    name: str
    summary: str
    status: str


def _tool_name(entry: Row) -> str:
    kind = entry.get("type")
    if kind == "CommandExecution":
        parsed = entry.get("parsed_cmd")
        if isinstance(parsed, list) and len(parsed) == 1 and isinstance(parsed[0], dict):
            names = {"read": "Read file", "search": "Search", "list_files": "List files"}
            return names.get(str(parsed[0].get("type")), "Shell")
        return "Shell"
    if kind == "McpToolCall":
        return _name(entry.get("server"), "MCP") + "." + _name(entry.get("tool"), "tool")
    names = {
        "FileChange": "Apply patch",
        "WebSearch": "Web search",
        "ImageView": "View image",
        "ImageGeneration": "Generate image",
        "CollabAgentToolCall": "Agent",
        "DynamicToolCall": "Tool",
    }
    return names.get(str(kind), "")


def _duration(value: object) -> str:
    if isinstance(value, dict):
        secs, nanos = value.get("secs"), value.get("nanos", 0)
        if type(secs) is int and type(nanos) is int and 0 <= secs < 10**8 and 0 <= nanos < 10**9:
            ms = secs * SECOND + nanos // MILLISECOND
            return f"{ms} ms" if ms < SECOND else f"{ms / SECOND:.1f} s"
    return ""


def step(entry: Row) -> Step | None:
    """Summarize one real tool call, even if several shared a single request."""
    name = _tool_name(entry)
    if not name:
        return None
    status = entry.get("status")
    failed = status in ("failed", "error", "cancelled", "canceled", "aborted")
    summary = []
    result = entry.get("result")
    if isinstance(result, dict):
        failed |= bool(result.get("isError") or result.get("is_error") or result.get("error"))
    code = entry.get("exit_code")
    if type(code) is int:
        failed |= code != 0
        summary.append(f"exit {code}")
    changes = entry.get("changes")
    if isinstance(changes, (dict, list)):
        summary.append(f"{len(changes)} file{'s' if len(changes) != 1 else ''}")
    if duration := _duration(entry.get("duration")):
        summary.append(duration)
    denied = status in ("denied", "declined", "rejected")
    return Step(name, " · ".join(summary), "denied" if denied else "error" if failed else "ok")


def launch_prompt(body: str) -> bool:
    """A manager's own launch prompt: its records and role, not something the owner said."""
    return body.startswith("You are the installed ") and bool(MARKER.search(body))


def messages(rows: Iterator[Row], cwd: str, session: str) -> Iterator[Row]:
    """Supply the shared read_agent renderer with messages and tool names."""
    validate(next(rows, {}), cwd, session)
    for row in rows:
        entry = item(row)
        if body := text(entry):
            role = "user" if entry["type"] == "UserMessage" else "assistant"
            if role == "user" and launch_prompt(body):
                continue
            yield {"role": role, "content": MARKER.sub("", body)}
        elif tool := step(entry):
            yield {"role": "assistant", "content": [{"type": "tool_use", "name": tool.name}]}
