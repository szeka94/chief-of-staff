"""Turn one session's messages into the chat's events, oldest first.

What the owner and the agent said, the agent's tool steps and their results, hub messages in and
out, and the blocks it showed with `show`. The detail is the owner's to see: "full" only with the
panel's token. In "clean" detail nothing is shown that `agent_read.render` withholds: no tool
arguments (so `send` and `show` calls are plain steps), no hub messages, no tool output.

Claude Code's messages ({role: user | assistant}) and pi's ({role: user | assistant | toolResult})
go through the same `message`; transcript.py gives pi's hub messages and compactions the two roles
of their own below.
"""

from __future__ import annotations

import html
import json
import re
from collections.abc import Callable

import agent_read
from chat import blocks as chat_blocks

Event = dict[str, object]
HUB_ROLE, COMPACTED = "cos-channel", "compaction"  # pi entries that transcript.py hands over as messages
TEXT_MAX, SUMMARY_MAX, BODY_MAX = 20000, 200, 8000
SUMMARY_KEYS = ("command", "file_path", "path", "pattern", "url", "query", "description")
# The hub's tools as each harness names them: Claude Code mcp__<server>__<tool>, pi-mcp-adapter's
# direct tools <server>_<tool> (core/harness/pi/bin/claude gives the cos server directTools).
HUB_TOOLS = {
    "claude-code": {"mcp__cos__send": "send", "mcp__cos__show": "show"},
    "pi": {"cos_send": "send", "cos_show": "show"},
}
CHANNEL = re.compile(r"<channel\b([^>]*)>\n?(.*?)\n?(?:</channel>|\Z)", re.DOTALL)
ATTRIBUTE = re.compile(r'([A-Za-z_][\w.-]*)="([^"]*)"')
HEAD = re.compile(r"(?P<kind>\S+) from (?P<sender>\S+)(?: \(.*?\))?(?:: (?P<title>.*))?")
ANSWER_HINT = re.compile(r"\n\nAnswer, if it needs one: [^\n]*\Z")
COMPACTION = "The conversation was compacted: what came before is summarised for the agent."


def is_hub(text: str) -> bool:
    """A hub message: pushed in on a channel, or typed in (agent_read.render's test)."""
    text = agent_read.clean_text(text).lstrip()
    return text.startswith("[cos hub]") or re.match(r"<channel\b", text) is not None


def one_line(value: object, limit: int) -> str:
    """A short field: control characters out, whitespace folded, cut with an ellipsis."""
    text = " ".join(agent_read.clean_text(value).split()) if isinstance(value, str) else ""
    return text if len(text) <= limit else text[: limit - 1] + "…"


def prose(text: str) -> str:
    """Said text without the harness's internal tags, cut at TEXT_MAX."""
    text = agent_read.clean_text(agent_read.INTERNAL.sub("", text)).strip()
    return text if len(text) <= TEXT_MAX else text[: TEXT_MAX - 1] + "…"


def summary(args: object) -> str:
    """One line on what a tool call does: its command or path when it has one, else its arguments."""
    if not isinstance(args, dict):
        return ""
    found = next((args[k] for k in SUMMARY_KEYS if isinstance(args.get(k), str) and args[k].strip()), None)
    return one_line(found if found is not None else json.dumps(args, ensure_ascii=False, default=str), SUMMARY_MAX)


def hub_message(text: str) -> dict[str, str] | None:
    """{from, kind, title, body} of a hub message as hub.render wrote it; None for another channel."""
    text = agent_read.clean_text(text).lstrip()
    sender = kind = ""
    if text.startswith("[cos hub]"):
        content = text.removeprefix("[cos hub]").lstrip()
    else:
        match = CHANNEL.match(text)
        if match is None:
            return None
        attrs = {k: html.unescape(v) for k, v in ATTRIBUTE.findall(match[1])}
        if attrs.get("source") != "cos":
            return None
        sender, kind, content = attrs.get("sender", ""), attrs.get("kind", ""), match[2]
    head, _, body = content.partition("\n\n")
    parsed = HEAD.fullmatch(head.strip())
    if parsed is None or (kind and parsed["kind"] != kind):
        head, body = "", content  # no head line (the signal watch's lines): all body
    else:
        sender, kind = sender or parsed["sender"], parsed["kind"]
    return {
        "from": one_line(sender, 80),
        "kind": one_line(kind or "message", 40),
        "title": one_line(parsed["title"] if head and parsed else "", 120),
        "body": ANSWER_HINT.sub("", body.strip())[:BODY_MAX],
    }


class Timeline:
    """The events of one read. `begin` names the record entry the next events come from."""

    def __init__(self, app: str, *, full: bool, check_item: Callable[[str], None]) -> None:
        self.full, self.check_item = full, check_item
        self.hub_tools = HUB_TOOLS.get(app, {})
        self.events: list[Event] = []
        self._key, self._at, self._n = "", "", 0

    def begin(self, key: str, at: str) -> None:
        """Events after this come from the entry `key` (stable within the session), made at `at`."""
        self._key, self._at, self._n = key, at, 0

    def add(self, event: str, /, **fields: object) -> None:
        """One event; its id is the entry's key and its place in the entry."""
        self.events.append({"id": f"{self._key}:{self._n}", "at": self._at, "type": event, **fields})
        self._n += 1

    def message(self, message: dict[str, object]) -> None:
        """Every event one message holds, in its order."""
        role, content = message.get("role"), message.get("content")
        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content
        if role == COMPACTED:
            self.add("notice", text=COMPACTION)
        elif not isinstance(blocks, list):
            return
        elif role == "user":
            self._user([b for b in blocks if isinstance(b, dict)])
        elif role == "assistant":
            self._assistant([b for b in blocks if isinstance(b, dict)])
        elif role == "toolResult":
            self.result(message.get("toolCallId"), error=message.get("isError") is True, content=content)
        elif role == HUB_ROLE:
            self.hub(list(agent_read.text_blocks(blocks)))

    def hub(self, texts: list[str]) -> None:
        """Hub messages that came into the session: only in full detail, as render never shows them."""
        for text in texts if self.full else []:
            found = hub_message(text)
            if found is not None:
                self.add("hub_in", **found)

    def _user(self, blocks: list[dict[str, object]]) -> None:
        texts = [str(b["text"]) for b in blocks if b.get("type") == "text" and isinstance(b.get("text"), str)]
        if any(is_hub(t) for t in texts):
            self.hub([t for t in texts if is_hub(t)])
            return  # like render: nothing else of such a message
        for block in blocks:
            if block.get("type") == "text" and isinstance(block.get("text"), str):
                text = prose(str(block["text"]))
                if text:
                    self.add("owner", text=text)
            elif block.get("type") == "tool_result":
                self.result(block.get("tool_use_id"), error=block.get("is_error") is True, content=block.get("content"))

    def _assistant(self, blocks: list[dict[str, object]]) -> None:
        for block in blocks:
            kind = block.get("type")
            if kind == "text" and isinstance(block.get("text"), str):
                text = prose(str(block["text"]))
                if text:
                    self.add("assistant", text=text)
            elif kind in ("tool_use", "toolCall"):
                self.call(block)

    def call(self, block: dict[str, object]) -> None:
        """A tool call: a hub row for `send`, blocks for a valid `show` (full detail), else a step."""
        name = block.get("name")
        name = name if isinstance(name, str) and agent_read.TOOL_NAME.fullmatch(name) else "tool"
        call = one_line(block.get("id"), 200)
        args = block.get("input", block.get("arguments"))
        hub = self.hub_tools.get(name) if self.full and isinstance(args, dict) else None
        if hub == "send" and isinstance(args, dict):
            self.add(
                "hub_out",
                call=call,
                to=one_line(args.get("to"), 80),
                kind=one_line(args.get("kind"), 40).lower() or "message",
                title=one_line(args.get("title"), 120),
            )
            return
        if hub == "show" and isinstance(args, dict):
            try:
                shown = chat_blocks.validate(
                    args.get("blocks"), check_file=chat_blocks.existing_file, check_item=self.check_item
                )
            except ValueError:
                pass  # an invalid call (refused by the hub then, or now): a step
            else:
                self.add("blocks", call=call, blocks=shown)
                return
        self.add("step", call=call, tool=name, summary=summary(args) if self.full else "")

    def result(self, call: object, *, error: bool, content: object) -> None:
        """How a call ended; a denial says why as agent_read.denial does, and no output is copied."""
        why = agent_read.denial(content) if error else ""
        status = "denied" if why else "error" if error else "ok"
        self.add("step_result", call=one_line(call, 200), status=status, why=why)
