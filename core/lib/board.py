"""What an initiative's agents may do on its own board without a prompt.

The board is declared in the initiative's `initiative.toml`:

    [board]
    tools   = ["mcp__claude_ai_Plane_MCP__*"]   # the board connector's tools (shell-style patterns)
    project = "<the board's project id>"         # the id its calls carry in `project_arg`
    # project_arg = "project_id"                 # the argument that names the project
    # action_arg  = "action"                     # the argument that names what a call does

A connector that puts several actions in one tool (`workitem` with create, update, delete…) can't
be split by a Claude Code permission rule, so `core/bin/board-gate.py` runs as a PreToolUse hook
and asks `decide()` instead:

- a call that says neither what to do nor on which project is refused: it can't do anything, so nobody is
  asked (12-23: an empty call, made to load the tool, kept an initiative manager waiting at a prompt for an hour);
- a delete (an action, or an action-less tool's name, that says delete, remove, destroy, purge or
  trash) asks the owner, on any board;
- any other call on this initiative's project is allowed, reads and writes alike;
- a write on another project, or one with no project (workspace-wide), asks;
- a read elsewhere, and every tool that isn't the board's, gets no decision: the session's own
  rules and mode decide, as before.

Python 3.9+, standard library only.
"""

from __future__ import annotations

import fnmatch
import re
from collections.abc import Mapping
from typing import NamedTuple

KEYS = ("tools", "project", "project_arg", "action_arg")
REMOVES = re.compile(r"delete|remove|destroy|purge|trash")
READS = re.compile(r"(list|retrieve|search|count|read|get)(_|$)")
# A tool for one thing says it in its name (create_issue). Any other one needs an action, or does nothing.
WRITES = re.compile(r"add|archive|assign|close|create|edit|link|log|move|post|put|save|send|set|start|update|write")
ALLOW, ASK, DENY = "allow", "ask", "deny"


class Board(NamedTuple):
    """An initiative's [board] table."""

    tools: tuple[str, ...]
    project: str
    project_arg: str = "project_id"
    action_arg: str = "action"


class Decision(NamedTuple):
    """The hook's answer for one call, and why."""

    decision: str  # ALLOW, ASK or DENY
    reason: str


def parse(raw: object) -> tuple[Board | None, list[str]]:
    """The [board] table as a Board, and what is wrong with it (then no Board)."""
    if not isinstance(raw, dict):
        return None, ["board must be a table, [board]"]
    problems = [f"board.{key}: unknown key (known: {', '.join(KEYS)})" for key in raw if key not in KEYS]
    tools = raw.get("tools")
    names = [t.strip() for t in tools if isinstance(t, str)] if isinstance(tools, list) else []
    if not names or not isinstance(tools, list) or len(names) != len(tools) or not all(names):
        problems.append(
            'board.tools: a list of the board connector\'s tool names or patterns, e.g. ["mcp__claude_ai_Plane_MCP__*"]'
        )
    elif not all(t.startswith("mcp__") for t in names):
        problems.append("board.tools: MCP tool names start with mcp__")
    values: dict[str, str] = {}
    for key in KEYS[1:]:
        value = raw.get(key, Board._field_defaults.get(key, ""))
        if not isinstance(value, str) or not value.strip():
            problems.append(f"board.{key}: a non-empty string")
        else:
            values[key] = value.strip()
    if problems:
        return None, problems
    return Board(tuple(names), values["project"], values["project_arg"], values["action_arg"]), []


def decide(board: Board, initiative: str, tool: str, args: Mapping[str, object]) -> Decision | None:
    """What the hook answers for one call; None when it has no opinion."""
    if not tool.startswith("mcp__") or not any(fnmatch.fnmatchcase(tool, p) for p in board.tools):
        return None
    action = args.get(board.action_arg)
    named = isinstance(action, str) and bool(action.strip())
    verb = str(action) if named else tool.rsplit("__", 1)[-1]
    if REMOVES.search(verb.lower()):
        return Decision(ASK, f"{verb}: deletes on a board wait for the owner")
    project = args.get(board.project_arg)
    if project == board.project:
        return Decision(ALLOW, f"{verb} on {initiative}'s own board")
    if READS.match(verb.lower()):
        return None
    if project:
        why = f"{verb} on another board ({board.project_arg} {project}): only {initiative}'s is its own"
    elif named or (args and WRITES.match(verb.lower())):
        why = f"{verb} with no {board.project_arg}: not on {initiative}'s board, so the owner decides"
    else:
        why = (
            f"this call says nothing to do, so it was not made and the owner was not asked. Name {board.action_arg} "
            f"and {board.project_arg} ({initiative}'s is {board.project}). To load a tool, use ToolSearch, not a call"
        )
        return Decision(DENY, why)
    return Decision(ASK, why)
