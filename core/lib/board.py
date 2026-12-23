"""What an initiative's agents may do on its own board without a prompt.

The board is declared in the initiative's `initiative.toml`:

    [board]
    tools   = ["mcp__claude_ai_Plane_MCP__*"]   # the board connector's tools (shell-style patterns)
    project = "<the board's project id>"         # the id its calls carry in `project_arg`
    names   = ["SHOP", "Web Shop"]              # its short name and full name, when calls may carry those instead
    # project_arg = "project_id"                 # the argument that names the project
    # action_arg  = "action"                     # the argument that names what a call does

A connector that puts several actions in one tool (`workitem` with create, update, delete…) can't
be split by a Claude Code permission rule, so `core/bin/board-gate.py` runs as a PreToolUse hook
and asks `decide()` instead:

- a call with no arguments, or with a blank action, is refused: it can't do anything, so nobody is
  asked (12-23: an empty call, made to load the tool, kept an initiative manager waiting at a prompt for an hour);
- a delete (an action, or an action-less tool's name, that says delete, remove, destroy, purge or
  trash) asks the owner, on any board;
- any other call on this initiative's project is allowed, reads and writes alike;
- a write on another project, or one with no project (workspace-wide), asks; so does one on its own that names
  another project's work item (`BLOG-12`) or project, and creating a project;
- a read elsewhere, and every tool that isn't the board's, gets no decision: the session's own
  rules and mode decide, as before.

Python 3.9+, standard library only.
"""

from __future__ import annotations

import fnmatch
import json
import re
import string
from collections.abc import Iterator, Mapping
from typing import NamedTuple

import initiative_keys

TEXTS = ("project", "project_arg", "action_arg")
REMOVES = re.compile(r"delete|remove|destroy|purge|trash")
READS = re.compile(r"(list|retrieve|search|count|read|get)(_|$)")
# The arguments that name work items; a cycle or a label may be called "Sprint-24" too.
ITEMS = frozenset(
    {"workitem_id", "workitem_ids", "workitem_identifier", "related_workitem_id", "parent", "duplicate_to"}
    | {"add_ids", "remove_ids", "link_ids", "unlink_ids", "id", "ids"}
)
NUMBER = re.compile(r"([A-Za-z][A-Za-z0-9_]{0,40})-[0-9]{1,9}")
SEPARATOR = re.compile(r"[,;\[\]\"']")
_LOWER = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)
ALLOW, ASK, DENY = "allow", "ask", "deny"


def fold(name: str) -> str:
    """The name without its capitals: A to Z only, so no other letter passes for one of them."""
    return name.translate(_LOWER)


class Board(NamedTuple):
    """An initiative's [board] table."""

    tools: tuple[str, ...]
    project: str
    project_arg: str = "project_id"
    action_arg: str = "action"
    names: tuple[str, ...] = ()

    def owns(self, project: object) -> bool:
        """Whether a call's project is this board's: its id or one of its names, in any case."""
        own = (self.project, *self.names)
        return isinstance(project, str) and fold(project) in {fold(name) for name in own}


class Decision(NamedTuple):
    """The hook's answer for one call, and why."""

    decision: str  # ALLOW, ASK or DENY
    reason: str


def parse(raw: object) -> tuple[Board | None, list[str]]:
    """The [board] table as a Board, and what is wrong with it (then no Board)."""
    if not isinstance(raw, dict):
        return None, ["board must be a table, [board]"]
    known = initiative_keys.KEYS["board"]
    allowed = (*known, *initiative_keys.skipped("board", raw))
    problems = [f"board.{key}: unknown key (known: {', '.join(known)})" for key in raw if key not in allowed]
    tools = raw.get("tools")
    names = [t.strip() for t in tools if isinstance(t, str)] if isinstance(tools, list) else []
    if not names or not isinstance(tools, list) or len(names) != len(tools) or not all(names):
        problems.append(
            'board.tools: a list of the board connector\'s tool names or patterns, e.g. ["mcp__claude_ai_Plane_MCP__*"]'
        )
    elif not all(t.startswith("mcp__") for t in names):
        problems.append("board.tools: MCP tool names start with mcp__")
    called = raw.get("names", [])
    if not isinstance(called, list) or not all(isinstance(n, str) and n.strip() for n in called):
        problems.append('board.names: a list of the project\'s other names on the board, e.g. ["SHOP", "Web Shop"]')
        called = []
    values: dict[str, str] = {}
    for key in TEXTS:
        value = raw.get(key, Board._field_defaults.get(key, ""))
        if not isinstance(value, str) or not value.strip():
            problems.append(f"board.{key}: a non-empty string")
        else:
            values[key] = value.strip()
    if problems:
        return None, problems
    return Board(
        tuple(names), values["project"], values["project_arg"], values["action_arg"], tuple(n.strip() for n in called)
    ), []


def _opened(value: object) -> object:
    """A list or table that was given as JSON text, as what it is, however often it was encoded."""
    if not isinstance(value, str) or value.lstrip()[:1] not in ("[", "{", '"'):
        return value
    try:
        inner = json.loads(value)
    except ValueError:
        return value
    return _opened(inner)


def _named(args: object, keys: frozenset[str], *, inside: bool = False) -> Iterator[str]:
    """The names in these arguments, at any depth; a text may list several. `inside`: under one of the keys."""
    args = _opened(args)
    if isinstance(args, Mapping):
        for key, value in args.items():
            yield from _named(value, keys, inside=inside or key in keys)
    elif isinstance(args, list):
        for row in args:
            yield from _named(row, keys, inside=inside)
    elif inside and isinstance(args, str):
        yield from filter(None, map(str.strip, SEPARATOR.split(args)))


def _elsewhere(board: Board, tool: str, verb: str, args: Mapping[str, object]) -> str:
    """What a write on its own project does beyond it; empty for nothing that shows."""
    if verb.lower() == "create_project" or (verb.lower() == "create" and tool.rsplit("__", 1)[-1] == "project"):
        return "creates a project"
    try:
        rest = {key: value for key, value in args.items() if key != board.project_arg}  # that one was compared
        projects = list(_named(rest, frozenset({board.project_arg, f"{board.project_arg}s"})))
        # Without names its own numbers can't be told from others.
        words = [word for name in _named(args, ITEMS) for word in name.split()] if board.names else []
    except RecursionError:
        return "is nested too deeply to check"
    foreign = [f"names another project ({name})" for name in projects if not board.owns(name)]
    numbers = [(word, NUMBER.fullmatch(word)) for word in words]
    foreign += [f"names another project's {word}" for word, hit in numbers if hit and not board.owns(hit[1])]
    return foreign[0] if foreign else ""


def _verb(board: Board, tool: str, args: Mapping[str, object]) -> str:
    action = args.get(board.action_arg)
    return action if isinstance(action, str) and action.strip() else tool.rsplit("__", 1)[-1]


def reads(board: Board, tool: str, args: object) -> bool:
    """Whether a call only reads."""
    return READS.match(_verb(board, tool, args if isinstance(args, Mapping) else {}).lower()) is not None


def covers(board: Board, tool: str) -> bool:
    """Whether a tool is one of the board's."""
    return tool.startswith("mcp__") and any(fnmatch.fnmatchcase(tool, pattern) for pattern in board.tools)


def decide(board: Board, initiative: str, tool: str, args: Mapping[str, object]) -> Decision | None:
    """What the hook answers for one call; None when it has no opinion."""
    if not covers(board, tool):
        return None
    action = args.get(board.action_arg)
    named = isinstance(action, str) and bool(action.strip())
    verb = _verb(board, tool, args)
    if REMOVES.search(verb.lower()):
        return Decision(ASK, f"{verb}: deletes on a board wait for the owner")
    project = args.get(board.project_arg)
    reads = READS.match(verb.lower())
    if board.owns(project):
        why = "" if reads else _elsewhere(board, tool, verb, args)
        own = f"{verb} on {initiative}'s own board"
        return Decision(ASK, f"{own} {why}: that is the owner's to allow") if why else Decision(ALLOW, own)
    blank = board.action_arg in args and not named
    if reads and not blank:
        return None
    if blank or not args:
        why = (
            f"this call says nothing to do, so it was not made and the owner was not asked. Name {board.action_arg} "
            f"and {board.project_arg} ({initiative}'s is {board.project}). To load a tool, use ToolSearch, not a call"
        )
        return Decision(DENY, why)
    where = f"on another board ({board.project_arg} {project}): only {initiative}'s is its own"
    nowhere = f"with no {board.project_arg}: not on {initiative}'s board, so the owner decides"
    return Decision(ASK, f"{verb} {where if project else nowhere}")
