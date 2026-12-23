"""Discover hub tool specs and keep their wire order stable.

A manager home may add tools of its own in `hub-tools/<name>.py`, the way it adds signal sources:
each file defines `specs(session)` and, to offer MCP resources, `resource(session, method, params)`.
They come after the core tools, by name, and never replace one.
"""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from types import ModuleType
from typing import Protocol, TypedDict, cast

from code_stamp import UpdatedUnderItError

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
    "ticket",
    "app_logs",
    "review_guide",
    "changes",
    "commit",
    "push",
    "open_pr",
    "push_worker",
    "github",
    "usage",
)


HOME_TOOLS = "hub-tools"
# What a home's own tool code may raise; the hub logs it and serves the rest.
_HOME_ERRORS = (
    ArithmeticError,
    AttributeError,
    ImportError,
    LookupError,
    NameError,
    OSError,
    RuntimeError,
    SyntaxError,
    TypeError,
    ValueError,
)


class _ToolSpec(TypedDict):
    name: str
    description: str
    inputSchema: dict[str, object]
    handler: Callable[..., str]


class ToolSpec(_ToolSpec, total=False):
    """A wire tool description with its session-bound handler (and, from a home tool, `_meta`)."""

    _meta: dict[str, object]


class Session(Protocol):
    """The tool folder and module loader supplied by the hub."""

    @property
    def tool_folder(self) -> Path:
        """The folder where tool modules live."""
        ...

    def load_tool_module(self, name: str) -> ModuleType:
        """Load a module from the tool package."""
        ...


_Specs = Callable[[Session], "dict[str, ToolSpec]"]
_Resource = Callable[[Session, str, "dict[str, object]"], "dict[str, object] | None"]


def tools(hub: Session) -> list[ToolSpec]:
    """List the available specs in wire order, regardless of their source module, then the home's."""
    found: dict[str, ToolSpec] = {}
    for path in sorted(hub.tool_folder.glob("[a-z]*.py")):
        if path.is_file():
            try:
                module = hub.load_tool_module(f"hubtools.{path.stem}")
            except UpdatedUnderItError:  # a tool file newer than this hub: the loaded ones still serve
                continue
            specs = cast("_Specs | None", getattr(module, "specs", None))
            if specs is not None:
                found.update(specs(hub))
    return [found[name] for name in ORDER if name in found] + _home_tools(hub, found)


def _home_tools(hub: Session, core: dict[str, ToolSpec]) -> list[ToolSpec]:
    own: dict[str, ToolSpec] = {}
    for module in home_modules(hub):
        specs = cast("_Specs | None", getattr(module, "specs", None))
        try:
            offered = specs(hub) if specs is not None else {}
        except _HOME_ERRORS as exc:  # a home's broken tool must not take the hub's tools with it
            _log(f"{module.__name__}: {exc!r}")
            continue
        for name, spec in offered.items():
            if name in ORDER or name in core or name in own:
                _log(f"{module.__name__}: {name} is taken, skipped")
            else:
                own[name] = spec
    return [own[name] for name in sorted(own)]


def home_modules(hub: Session) -> list[ModuleType]:
    """Load the home's own tool files, again only when one changes."""
    home: Path | None = getattr(hub, "manager_home", None)
    if home is None:
        return []
    found = []
    for path in sorted((home / HOME_TOOLS).glob("[a-z]*.py")):
        if path.is_file():
            module = _load(path, path.stat().st_mtime_ns)
            if module is not None:
                found.append(module)
    return found


@lru_cache(maxsize=64)
def _load(path: Path, _mtime: int) -> ModuleType | None:
    spec = importlib.util.spec_from_file_location(f"cos_hub_tool_{path.stem}", path)
    if spec is None or spec.loader is None:
        _log(f"{path}: not a Python module")
        return None
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except _HOME_ERRORS as exc:  # logged once per version of the file
        _log(f"{path}: {exc!r}")
        return None
    return module


def has_resources(hub: Session) -> bool:
    """Whether a home tool offers MCP resources, so the hub announces the capability."""
    return any(callable(getattr(module, "resource", None)) for module in home_modules(hub))


def resource(hub: Session, method: str, params: dict[str, object]) -> dict[str, object] | None:
    """Answer resources/list and resources/templates/list from every home tool; resources/read from the first."""
    lists = {"resources/list": "resources", "resources/templates/list": "resourceTemplates"}
    merged: list[object] = []
    for module in home_modules(hub):
        handler = cast("_Resource | None", getattr(module, "resource", None))
        if handler is None:
            continue
        try:
            answer = handler(hub, method, params)
        except _HOME_ERRORS as exc:
            _log(f"{module.__name__}: {exc!r}")
            continue
        if answer is None:
            continue
        if method not in lists:
            return answer
        entries = answer.get(lists[method])
        merged.extend(entries if isinstance(entries, list) else [])
    return {lists[method]: merged} if method in lists else None


def _log(text: str) -> None:
    sys.stderr.write(f"cos-mcp: home tool {text}\n")
