"""Discover hub tool specs and keep their wire order stable."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Protocol, TypedDict, cast

ORDER = (
    "send",
    "context",
    "feedback_guide",
    "feedback",
    "feedback_history",
    "feedback_triage",
    "list_agents",
    "raise",
    "answer",
    "attention",
    "show",
    "herdr_space",
    "herdr_open",
    "herdr_arrange",
    "herdr_close",
    "herdr_shot",
    "read_messages",
    "resolve",
    "signals",
    "journal",
    "status",
    "start",
    "stop",
    "ready_to_stop",
    "restart",
    "set_codex_model",
    "check",
    "open_agent",
    "read_agent",
    "close_agent",
    "restart_agent",
    "notify_when",
    "request_permission",
    "decide_permission",
    "new_initiative",
    "progress",
)


class ToolSpec(TypedDict):
    """A wire tool description with its session-bound handler."""

    name: str
    description: str
    inputSchema: dict[str, object]
    handler: Callable[..., str]


class Session(Protocol):
    """The tool folder and module loader supplied by the hub."""

    @property
    def tool_folder(self) -> Path:
        """The folder where tool modules live."""
        ...

    def load_tool_module(self, name: str) -> ModuleType:
        """Load a module from the tool package."""
        ...


def tools(hub: Session) -> list[ToolSpec]:
    """List the available specs in wire order, regardless of their source module."""
    found: dict[str, ToolSpec] = {}
    for path in sorted(hub.tool_folder.glob("[a-z]*.py")):
        if path.is_file():
            module = hub.load_tool_module(f"hubtools.{path.stem}")
            specs = cast("Callable[[Session], dict[str, ToolSpec]] | None", getattr(module, "specs", None))
            if specs is not None:
                found.update(specs(hub))
    return [found[name] for name in ORDER if name in found]
