"""Render the conversation bound to a live agent, without replaying its tool data."""

from __future__ import annotations

import json
import os
import re
import stat
from collections import deque
from pathlib import Path
from typing import Iterator, Optional

import codex_record

READ_LINES, MAX_LINES, READ_TURNS = 40, 2000, 3
MODES = ("clean", "transcript", "raw")
MAX_RECORD = 64 * 1024 * 1024
UUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
ANSI = re.compile(r"\x1b(?:\][^\x07\x1b]*(?:\x07|\x1b\\)|\[[0-?]*[ -/]*[@-~]|[@-_])")
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\ud800-\udfff]")
TOOL_NAME = re.compile(r"[A-Za-z0-9_.:-]{1,120}")
PI_DENIAL = re.compile(r"^Blocked by policy \([^\n]+?\): .*? Denial (d-[0-9a-f]{32})\.")
CLAUDE_DENIAL = re.compile(r"^(?:The user (?:has declined|rejected|denied)|Permission (?:to use [^\n]+? )?denied\b)", re.I)
INTERNAL = re.compile(r"<(system-reminder|local-command-caveat|local-command-stdout|local-command-stderr|"
                      r"command-name|command-message|command-args|channel)\b[^>]*>.*?(?:</\1>|\Z)", re.S)
CHANNEL = re.compile(r"<channel\b[^>]*>.*?(?:</channel>|\Z)", re.S)
PERMISSION = re.compile(r"^(?:Do you want to (?:allow|proceed|run|make this edit)\b|(?:Tool use|Permission) request\b)", re.I)


def clean_text(text: str) -> str:
    return CONTROL.sub("", ANSI.sub("", text.replace("\r\n", "\n")))


def record_path(home: Path, app: str, cwd: str, session: str) -> Optional[Path]:
    if not isinstance(session, str) or not UUID.fullmatch(session) or not isinstance(cwd, str) or not cwd.startswith("/"):
        return None
    if app == "codex":
        return codex_record.locate(home, cwd, session)
    if app == "claude-code":
        # Claude replaces punctuation (including path separators and underscores) with dashes, and
        # keys the folder by the real path: a cwd reached through a symlink is stored under its target.
        path: Path | None = None
        for folder in dict.fromkeys((cwd, os.path.realpath(cwd))):
            key = re.sub(r"[^a-zA-Z0-9-]", "-", folder)
            path = home / ".claude" / "projects" / key / f"{session}.jsonl"
            if path.is_file():
                break
    elif app == "pi":
        key = "--" + re.sub(r"[/\\:]", "-", cwd[1:]) + "--"
        store = home / ".pi" / "agent" / "sessions" / key
        matches = list(store.glob(f"*_{session}.jsonl"))
        if len(matches) != 1:
            return None
        path = matches[0]
    else:
        return None
    # Don't follow a link to another session (or to a file outside the harness store).
    return path if path is not None and path.resolve() == path and path.is_file() else None


def records(path: Path) -> Iterator[dict]:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as src:
        st = os.fstat(src.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_RECORD:
            raise ValueError("not a regular session record of readable size")
        remaining = st.st_size
        while remaining:
            line = src.readline(remaining)
            if not line:
                break
            remaining -= len(line)
            try:
                row = json.loads(line)
            except ValueError:
                if not remaining and not line.endswith(b"\n"):
                    break                       # the harness may still be writing its last entry
                raise
            if not isinstance(row, dict):
                raise ValueError("not a session entry")
            yield row


def pi_messages(rows: Iterator[dict], cwd: str, session: str) -> Iterator[dict]:
    head = next(rows, {})
    if head.get("type") != "session" or head.get("id") != session or not same_folder(head.get("cwd"), cwd):
        raise ValueError("not this pi session")
    entries = {}
    leaf = None
    for row in rows:
        key, parent = row.get("id"), row.get("parentId")
        if not isinstance(key, str) or key in entries or "parentId" not in row or (
                parent is not None and (not isinstance(parent, str) or parent not in entries)):
            raise ValueError("unclear pi session tree")
        entries[key] = row
        leaf = key
    messages = []
    while leaf is not None:
        row = entries[leaf]
        if row.get("type") == "message" and isinstance(row.get("message"), dict):
            messages.append(row["message"])
        leaf = row["parentId"]
    yield from reversed(messages)


def same_folder(a: object, b: object) -> bool:
    """One working folder, a symlink to it included: Claude Code records the real path."""
    return a == b or (isinstance(a, str) and isinstance(b, str) and os.path.realpath(a) == os.path.realpath(b))


def claude_messages(rows: Iterator[dict], cwd: str, session: str) -> Iterator[dict]:
    """Require an exact cwd on the main conversation, not on every row: it can change."""
    bound = False
    for row in rows:
        role = row.get("type")
        if role not in ("user", "assistant") or row.get("isSidechain"):
            continue
        if row.get("sessionId") != session:
            raise ValueError("not this Claude Code session")
        message = row.get("message")
        if not row.get("isMeta") and not row.get("isCompactSummary") and isinstance(message, dict):
            bound = bound or same_folder(row.get("cwd"), cwd)
            yield {**message, "role": role}
    if not bound:
        raise ValueError("no matching working folder in the Claude Code conversation")


def text_blocks(content: object) -> Iterator[str]:
    if isinstance(content, str):
        yield content
    elif isinstance(content, list):
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str):
                yield block["text"]


def denial(content: object) -> str:
    """Recognize a denial without copying its command, arguments or raw result."""
    for text in text_blocks(content):
        match = PI_DENIAL.match(text)
        if match:
            return f"policy ({match[1]})"
        if text.startswith("Blocked by policy (") and "The policy check failed." in text:
            return "policy check failed"
        if CLAUDE_DENIAL.match(text):
            return "permission"
    return ""


def render(messages: Iterator[dict], turns: Optional[int], lines: int) -> Optional[str]:
    out = deque(maxlen=lines)
    seen = False
    turn = 0
    calls = {}

    def add(label: str, text: str) -> None:
        nonlocal seen
        text = clean_text(INTERNAL.sub("", text)).strip()
        if text:
            shown = text.splitlines()
            out.append((turn, label, shown[0][:1000], False))
            out.extend((turn, label, line[:1000], True) for line in shown[1:])
            seen = True

    for message in messages:
        role, content = message.get("role"), message.get("content")
        if role == "user":
            texts = [clean_text(text).lstrip() for text in text_blocks(content)]
            if any(text.startswith("[cos hub]") or re.match(r"<channel\b", text) for text in texts):
                continue                        # hub messages may include private request details
            if any(INTERNAL.sub("", text).strip() for text in texts):
                turn += 1
        if role in ("user", "assistant"):
            # Walk blocks in order, so tools appear where the assistant called them.
            blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content
            for block in blocks if isinstance(blocks, list) else []:
                if not isinstance(block, dict):
                    continue
                kind, name, call = block.get("type"), block.get("name"), block.get("id")
                if kind == "text" and isinstance(block.get("text"), str):
                    add("User" if role == "user" else "Assistant", block["text"])
                elif role == "assistant" and kind in ("toolCall", "tool_use"):
                    name = name if isinstance(name, str) and TOOL_NAME.fullmatch(name) else "tool"
                    if isinstance(call, str):
                        calls[call] = name
                    add("Tool", name)
                elif role == "user" and kind == "tool_result" and block.get("is_error") is True:
                    why, call = denial(block.get("content")), block.get("tool_use_id")
                    if why:
                        name = calls.get(call, "tool") if isinstance(call, str) else "tool"
                        add("Denied", f"{name} — {why}")
        elif role == "toolResult" and message.get("isError") is True:
            why, name = denial(content), message.get("toolName")
            if why:
                name = name if isinstance(name, str) and TOOL_NAME.fullmatch(name) else "tool"
                add("Denied", f"{name} — {why}")
    if not seen:
        return None
    tail = [(label, line, continued) for at, label, line, continued in out
            if turns is None or at > turn - turns]
    return "\n".join(("  " if continued and i else f"{label}: " + ("… " if continued else "")) + line
                     for i, (label, line, continued) in enumerate(tail))


def transcript(home: Path, app: str, cwd: str, session: str, turns: Optional[int], lines: int) -> Optional[str]:
    """None means the screen is a better source. Never search another working folder or id."""
    try:
        path = record_path(home.resolve(), app, cwd, session)
        if path is None:
            return None
        rows = records(path)
        decoder = {"pi": pi_messages, "codex": codex_record.messages, "claude-code": claude_messages}
        with_rows = decoder[app](rows, cwd, session)
        try:
            return render(with_rows, turns, lines)
        finally:
            rows.close()
    except (OSError, ValueError, RuntimeError):
        return None


def permission_prompt(text: str) -> bool:
    last = [line.strip(" │") for line in screen_text(text).splitlines() if line.strip()]
    return any(PERMISSION.match(line) for line in last[-16:])


BORDER = re.compile(r"^[\s─━═┄╌┌┐└┘╭╮╯╰├┤┬┴┼│┃║]+$")
CHROME = re.compile(r"^(?:Welcome to (?:Claude Code|Pi)\b|Claude Code v\d|Loading development channels\b|"
                    r"(?:\?|/hotkeys) for shortcuts\b|(?:esc|ctrl\+c) to interrupt\b|"
                    r".*[»⏵] (?:accept edits|bypass permissions)\b|↑[\d.,]+[kKmM]?\s+↓[\d.,]+|[❯›]\s*$)", re.I)
DIFF = re.compile(r"^(?:diff --git |index [0-9a-f]+\.\.|@@ |--- [a/]|\+\+\+ [b/]|\d+\s+[+-]\s)")
TOOL_PREVIEW = re.compile(r"^(?:⎿|(?:…|\.\.\.)\s*\+\d+ lines?\b)")


def screen_text(text: str) -> str:
    return CHANNEL.sub("", clean_text(text))


def clean_screen(text: str, lines: int) -> str:
    """Best effort: a screen is not a transcript, and not every harness labels its chrome."""
    out = deque(maxlen=lines or MAX_LINES)
    in_diff = False
    for raw in screen_text(text).splitlines():
        line = raw.strip().strip("│┃║").strip()
        if DIFF.match(line):
            in_diff = True
            continue
        if in_diff and re.match(r"^\s*[+-][^+-]", raw):
            continue
        in_diff = False
        if not line or BORDER.fullmatch(line) or CHROME.match(line) or TOOL_PREVIEW.match(line):
            continue
        if line.startswith("Blocked by policy ("):
            why = denial(line)
            line = f"Denied: {why or 'policy'}"
        out.append(line[:1000])
    return "\n".join(out)
