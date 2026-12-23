"""Render the conversation bound to a live agent, without replaying its tool data."""

from __future__ import annotations

import html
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
HUB_CHANNEL = re.compile(r"<channel\b([^>]*)>\n?(.*?)\n?(?:</channel>|\Z)", re.DOTALL)
ATTRIBUTE = re.compile(r'(?<![\w.-])([A-Za-z_][\w.-]*)="([^"]*)"')
TYPED_HEAD = re.compile(r"(?P<kind>\S+) from (?P<sender>\S+)")
WITHHELD = ("permission",)  # a permission request quotes the command it asks about
PERMISSION = re.compile(r"^(?:Do you want to (?:allow|proceed|run|make this edit)\b|(?:Tool use|Permission) request\b)", re.I)


def clean_text(text: str) -> str:
    return CONTROL.sub("", ANSI.sub("", text.replace("\r\n", "\n")))


def hub_message(text: str) -> str | None:
    """`sender · kind` and the body of a hub message, pushed or typed in; None for anything else."""
    text = clean_text(text).lstrip()
    if text.startswith("[cos hub]"):
        body = text[len("[cos hub]"):].lstrip()
        head = TYPED_HEAD.match(body)
        sender, kind = (head["sender"], head["kind"]) if head else ("", "")
    else:
        match = HUB_CHANNEL.match(text)
        if match is None:
            return None
        attrs = {key: html.unescape(value) for key, value in ATTRIBUTE.findall(match[1])}
        if attrs.get("source", "cos") != "cos":
            return None
        sender, kind, body = attrs.get("sender", ""), attrs.get("kind", ""), match[2]
    label = " · ".join(part for part in (sender, kind) if part) or "message"
    if kind in WITHHELD:
        return f"{label} (details withheld)"
    return f"{label}\n{body.strip()}"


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


def records(path: Path, *, codex_tail: bool = False) -> Iterator[dict]:
    """Yield a session record's rows.

    With codex_tail, a record over MAX_RECORD gives its header line, which binds it to its
    session, then the rows of its last MAX_RECORD / 2 bytes.
    """
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as src:
        st = os.fstat(src.fileno())
        if not stat.S_ISREG(st.st_mode) or (st.st_size > MAX_RECORD and not codex_tail):
            raise ValueError("not a regular session record of readable size")
        if st.st_size > MAX_RECORD:
            header = json.loads(src.readline(codex_record.HEADER_MAX))
            if not isinstance(header, dict):
                raise ValueError("not a Codex session header")
            yield header
            src.seek(st.st_size - MAX_RECORD // 2)
            src.readline(MAX_RECORD // 2)           # the rest of a row cut in half
        remaining = st.st_size - src.tell()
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


def pi_messages(rows: Iterator[dict], cwd: str, session: str, *, hub: bool = False) -> Iterator[dict]:
    """The branch of the last saved entry; with hub, the hub messages shown on it too."""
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
        elif hub and row.get("type") == "custom_message" and row.get("customType") == "cos-channel" \
                and row.get("display"):
            messages.append({"role": "user", "content": row.get("content"), "hub": True})
        leaf = row["parentId"]
    yield from reversed(messages)


def same_folder(a: object, b: object) -> bool:
    """One working folder, a symlink to it included: Claude Code records the real path."""
    return a == b or (isinstance(a, str) and isinstance(b, str) and os.path.realpath(a) == os.path.realpath(b))


def from_channel(origin: object) -> bool:
    """Claude Code's mark on what a channel (the hub's push) brought in."""
    return isinstance(origin, dict) and origin.get("kind") == "channel"


def hub_push(row: dict, session: str) -> dict | None:
    """A hub push: a meta user row of its own turn, or a queued command when it came in mid-turn."""
    queued, message = row.get("attachment"), row.get("message")
    if (isinstance(queued, dict) and queued.get("type") == "queued_command"
            and from_channel(queued.get("origin")) and row.get("sessionId") in (None, session)):
        return {"role": "user", "content": queued.get("prompt"), "hub": "queued"}
    if row.get("type") == "user" and from_channel(row.get("origin")) and isinstance(message, dict):
        return {**message, "role": "user", "hub": True}
    return None


def claude_messages(rows: Iterator[dict], cwd: str, session: str, *, hub: bool = False) -> Iterator[dict]:
    """Require an exact cwd on the main conversation, not on every row: it can change.

    With hub, a hub push is kept too, marked `hub`: a meta row of its own turn, or a queued command
    when it came in mid-turn.
    """
    bound = False
    for row in rows:
        role = row.get("type")
        if row.get("isSidechain") or role not in ("user", "assistant", "attachment"):
            continue
        if role != "attachment" and row.get("sessionId") != session:
            raise ValueError("not this Claude Code session")
        if role == "attachment" or row.get("isMeta"):
            pushed = hub_push(row, session) if hub else None
            if pushed is not None:
                yield pushed
            continue
        message = row.get("message")
        if not row.get("isCompactSummary") and isinstance(message, dict):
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


def hub_marked(messages: Iterator[dict]) -> Iterator[dict]:
    """Each hub message as the text render shows, labelled `Hub` (`Hub (mid-turn)` when queued)."""
    for message in messages:
        texts = [clean_text(text).lstrip() for text in text_blocks(message.get("content"))
                 ] if message.get("role") == "user" else []
        if message.get("hub") or any(text.startswith("[cos hub]") or re.match(r"<channel\b", text)
                                     for text in texts):
            shown = [{"type": "text", "text": text} for text in map(hub_message, texts) if text is not None]
            label = "Hub (mid-turn)" if message.get("hub") == "queued" else "Hub"
            yield {"role": "user", "label": label, "content": shown, "hub": message.get("hub") or True}
        else:
            yield message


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

    for message in hub_marked(messages):
        role, content = message.get("role"), message.get("content")
        if role == "user":
            texts = [clean_text(text).lstrip() for text in text_blocks(content)]
            # A hub push that came in mid-turn joins the turn it came into.
            if message.get("hub") != "queued" and any(INTERNAL.sub("", text).strip() for text in texts):
                turn += 1
        if role in ("user", "assistant"):
            # Walk blocks in order, so tools appear where the assistant called them.
            blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content
            for block in blocks if isinstance(blocks, list) else []:
                if not isinstance(block, dict):
                    continue
                kind, name, call = block.get("type"), block.get("name"), block.get("id")
                if kind == "text" and isinstance(block.get("text"), str):
                    add(message.get("label") or ("User" if role == "user" else "Assistant"), block["text"])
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
        rows = records(path, codex_tail=app == "codex")
        if app == "codex":
            with_rows = codex_record.messages(rows, cwd, session)
        else:
            with_rows = (pi_messages if app == "pi" else claude_messages)(rows, cwd, session, hub=True)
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
