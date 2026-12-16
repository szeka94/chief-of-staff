"""What a thread's agent can run with a slash command: its harness's own commands and its skills.

The window's composer offers them when the owner types "/" (core/herdr/chat/main.js). Typed and
sent, a command goes into the agent's terminal like any message; this only says what is there.

Claude Code's skills come from the live session's record when it has them: Claude Code writes the
skills it gave the session as `skill_listing` rows (the first one whole, later ones adding), which
already counts the plugins that are on, wherever they were turned on. A record without one, and a
pi session, give the skills in the folders the harness reads: the agent's folder, the home for an
initiative manager (started with `--add-dir <home>`), and the owner's own (`~/.claude/skills`, for
pi only with `[pi] user_skills`). pi runs a skill as `/skill:<name>`.

The harness's commands are a fixed list of the ones that do their work without a dialog in the
terminal: the window never answers one.
"""

from __future__ import annotations

import html
import json
from collections.abc import Iterable
from pathlib import Path

import agent_read

ABOUT_MAX, SKILLS_MAX = 200, 500
LISTING = b'"skill_listing"'
# (name, what it does): typed after the name, a word is its argument.
COMMANDS: dict[str, tuple[tuple[str, str], ...]] = {
    "claude-code": (
        ("/clear", "Start a new conversation (the chat follows it)"),
        ("/compact", "Summarise the conversation so far to free context; a note after it says what to keep"),
        ("/model", "Switch model: give its name, e.g. /model opus (alone it opens a picker in the terminal)"),
        ("/context", "How full the context is (shown in the terminal)"),
        ("/cost", "What this session has used so far (shown in the terminal)"),
        ("/btw", "Ask a side question without adding it to the conversation"),
        ("/add-dir", "Give the agent another folder to work in: its path"),
    ),
    "pi": (
        ("/new", "Start a new session (the chat follows it)"),
        ("/compact", "Summarise the session so far to free context"),
        ("/model", "Switch model: give provider/model (alone it opens a picker in the terminal)"),
        ("/thinking", "Set the thinking level: give it"),
        ("/name", "Name the session"),
        ("/session", "Session info and stats (shown in the terminal)"),
        ("/reload", "Reload skills, prompts, extensions and context files"),
    ),
}


def listing(
    app: str, record: Path | None, folders: Iterable[Path], *, owner_skills: Path | None
) -> tuple[str, list[dict[str, str]]]:
    """(source, commands): the harness's commands, then its skills, as the composer offers them.

    `source` says where the skills came from: "session" (the record's own list) or "folders".
    """
    found = session_skills(record) if app == "claude-code" and record is not None else None
    source = "session" if found is not None else "folders"
    if found is None:
        roots = [*folders, *([owner_skills] if owner_skills is not None else [])]
        found = folder_skills(roots)
    prefix = "/skill:" if app == "pi" else "/"
    # The agent's own skills first, then the plugins' (plugin:skill), each by name.
    skills = sorted(((prefix + n, a) for n, a in found.items()), key=lambda s: (":" in s[0][1:], s[0].lower()))
    commands = [{"name": n, "about": a, "kind": "command"} for n, a in COMMANDS.get(app, ())]
    return source, commands + [{"name": n, "about": a, "kind": "skill"} for n, a in skills[:SKILLS_MAX]]


def session_skills(record: Path) -> dict[str, str] | None:
    """{name: description} of the skills Claude Code gave this session; None when the record has no list.

    The last whole list counts, with the skills added after it.
    """
    skills: dict[str, str] | None = None
    try:
        with record.open("rb") as f:
            for line in f:
                if LISTING not in line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                part = _listed(row.get("attachment") if isinstance(row, dict) else None)
                if part is None:
                    continue
                initial, names = part
                skills = dict(names) if initial or skills is None else {**skills, **names}
    except OSError:
        return None
    return skills


def _listed(attachment: object) -> tuple[bool, dict[str, str]] | None:
    """(whole list?, {name: description}) of one skill_listing attachment; None for anything else."""
    if not isinstance(attachment, dict) or attachment.get("type") != "skill_listing":
        return None
    names = attachment.get("names")
    if not isinstance(names, list):
        return None
    about: dict[str, str] = {}
    content = attachment.get("content")
    for line in content.splitlines() if isinstance(content, str) else ():
        if line.startswith("- "):
            name, _, text = line[2:].partition(": ")
            about.setdefault(name.strip(), text)
    found = {
        clean: _one_line(html.unescape(about.get(n, "")))
        for n in names
        if isinstance(n, str) and (clean := _one_line(n)) and " " not in clean
    }
    return attachment.get("isInitial") is True, found


def folder_skills(roots: Iterable[Path]) -> dict[str, str]:
    """{name: description} of the skills in these skills folders; a name found twice keeps the first."""
    found: dict[str, str] = {}
    for root in roots:
        try:
            paths = sorted(root.glob("*/SKILL.md"))
        except OSError:
            continue
        for path in paths:
            name = _one_line(path.parent.name)
            if name and " " not in name and name not in found:
                found[name] = _description(path)
    return found


def _description(path: Path) -> str:
    """A SKILL.md's description, on one line: quoted, plain, or a folded or literal block."""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    if not lines or lines[0].strip() != "---":
        return ""
    front = lines[1 : lines.index("---", 1)] if "---" in lines[1:] else []
    for n, line in enumerate(front):
        if not line.startswith("description:"):
            continue
        value = line[len("description:") :].strip()
        if value[:1] in ("|", ">"):
            block = []
            for more in front[n + 1 :]:
                if more and not more[0].isspace():
                    break
                block.append(more.strip())
            return _one_line(" ".join(block))
        if value[:1] in ("'", '"') and value.endswith(value[0]) and value != value[0]:
            value = value[1:-1]
        return _one_line(value)
    return ""


def _one_line(value: str) -> str:
    """Control characters out, whitespace folded, cut with an ellipsis."""
    text = " ".join(agent_read.clean_text(value).split())
    return text if len(text) <= ABOUT_MAX else text[: ABOUT_MAX - 1] + "…"
