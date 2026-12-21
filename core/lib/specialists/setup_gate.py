"""A specialist setup's write gate: an edit or a write lands inside its interface, or it is denied.

Claude Code checks deny rules before allow rules, so no rule can deny every path but the interface:
a deny of `Edit(/**)` would deny the interface too. A PreToolUse hook's deny wins over the allow
rules instead, and it sees the real path (`..`, links) where a rule sees only the text.
"""

from __future__ import annotations

from pathlib import Path

WRITERS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
MATCHER = "^(" + "|".join(WRITERS) + ")$"


def _target(call: dict[str, object]) -> str:
    args = call.get("tool_input")
    if not isinstance(args, dict):
        return ""
    path = args.get("notebook_path" if call.get("tool_name") == "NotebookEdit" else "file_path")
    return path if isinstance(path, str) else ""


def inside(interface: Path, path: str, cwd: str) -> bool:
    """Whether path, read from cwd with every link followed, is in the interface (or is it)."""
    if not path:
        return False
    root = interface.resolve()
    real = (Path(cwd or "/") / path).resolve()  # "~" is not expanded: such a path is denied
    return real == root or root in real.parents


def decide(interface: Path, call: dict[str, object]) -> dict[str, object] | None:
    """Claude Code's PreToolUse answer: deny a write outside the interface, nothing for the rest."""
    if call.get("tool_name") not in WRITERS:
        return None
    path = _target(call)
    if inside(interface, path, str(call.get("cwd") or "")):
        return None
    return deny(f"a specialist's setup writes only its interface, {interface}; not {path or 'that'}")


def deny(reason: str) -> dict[str, object]:
    """A PreToolUse deny, with the reason the session sees."""
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": f"setup-gate: {reason}",
        }
    }
