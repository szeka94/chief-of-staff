"""Adapt the demo's lifecycle cues and native permission checks."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from importlib import import_module
from typing import Any, cast

import action_grants
from place import Place

from .mcp_client import ToolReply


def initiative_args(args: list[str]) -> tuple[str, str, bool]:
    """Allow only starting or stopping the seeded initiative managers."""
    if args[1:2] in (["shop"], ["blog"]):
        verb, name, *flags = args
        if (verb in {"run", "stop"} and not flags) or (verb == "stop" and flags == ["--now"]):
            return verb, name, bool(flags)
    raise ValueError("initiative command not allowed in this tour")


def stop_result(status: int, text: str) -> ToolReply:
    """Log the expected timeout as an observation; reject other command failures."""
    if status and "wind-down timed out" not in text:
        raise ValueError(text.strip() or f"stop failed ({status})")
    return ToolReply(text, is_error=bool(status))


def answer_action(
    at: Place,
    item: dict[str, object],
    save: action_grants.AnswerWriter,
    *,
    token: str,
    now: datetime,
    payload: dict[str, object],
) -> None:
    """Record a demo panel answer, authenticated against the displayed action revision."""
    if not (revision := action_grants.revision(item)):
        save(grant_result="")
        return
    attention = import_module("attention")
    queue = attention.queue_dir(at.home)
    action_grants.record_answer(
        action_grants.folder_for(at.hub_dir, at.home),
        action_grants.PanelAnswer(revision, token, panel=True),
        load_item=lambda: cast(dict[str, Any], attention.load(queue, item["id"])[0]),
        save=save,
        checks=action_grants.AnswerChecks(
            lambda current: bool(attention.check_answer(current, payload)["choice"] == current.get("approves")),
            lambda: action_grants.enabled(at.home) and bool(attention.panel_ok(token, at.herdr_home / attention.TOKEN)),
        ),
        now=now,
    )


def native_gate(
    session: str,
    tool_input: dict[str, object],
    permission: Callable[[dict[str, object]], dict[str, object]],
) -> dict[str, object]:
    """Exercise a native Bash hook without ever executing the proposed command."""
    response = permission(
        {
            "hook_event_name": "PermissionRequest",
            "tool_name": "Bash",
            "session_id": session,
            "tool_input": tool_input,
        }
    )
    return {
        "command": tool_input.get("command"),
        "decision": "allow" if response == action_grants.allow_reply() else "ask",
    }
