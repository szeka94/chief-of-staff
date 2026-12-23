"""Turn one session's messages into the chat's events, oldest first.

What the owner and the agent said, the agent's tool steps and their results, hub messages in and
out, and the blocks it showed with `show`. It is the owner's to see: `read` builds it only for the
window's read token (chat/owner.py). No tool output is copied, as `agent_read.render` copies none.

Claude Code's messages ({role: user | assistant}) and pi's ({role: user | assistant | toolResult})
go through the same `message`; transcript.py gives pi's hub messages and compactions the two roles
of their own below.
"""

from __future__ import annotations

import html
import json
import re
import textwrap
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
ATTRIBUTE = re.compile(r'(?<![\w.-])([A-Za-z_][\w.-]*)="([^"]*)"')
HEAD = re.compile(r"(?P<kind>\S+) from (?P<sender>\S+)(?: \(.*?\))?(?:: (?P<title>.*))?")
ANSWER_HINT = re.compile(r"\n\nAnswer, if it needs one: [^\n]*\Z")
# Claude Code's own messages between sessions of one team (its SendMessage and Agent tools), not the
# hub's: they come in as a user row of these, and go out as those two tools' calls.
TEAMMATE = re.compile(r"<teammate-message\b([^>]*)>\n?(.*?)\n?</teammate-message>", re.DOTALL)
TEAMMATE_INTRO = "Another Claude session sent a message:"
TEAM_TOOLS = {"claude-code": {"SendMessage": "send", "Agent": "start", "Task": "start"}}
COMPACTION = "The conversation was compacted: what came before is summarised for the agent."
# Where Claude Code says a user row came from (its `origin.kind`): only "human" is someone at the
# terminal. A task-notification, a channel push or a peer's message is the harness's, whatever its
# text says. Rows from before Claude Code recorded an origin have none.
HUMAN = "human"
PEER_TAGS = ("<agent-message", "<cross-session-message")
PEER = re.compile(r"<(agent-message|cross-session-message)\b([^>]*)>\n?(.*?)\n?(?:</\1>|\Z)", re.DOTALL)
HANDBACK, REPORT_FOLLOWS = "[Subagent hand-back]", "The report follows:\n"
# The harness's own lines, recognised only by their whole shape: a row that merely contains one
# stays the owner's.
TASK = re.compile(r"<task-notification>(.*?)</task-notification>", re.DOTALL)
TASK_FIELD = re.compile(r"<(task-id|task-type|status|summary|output-file)>(.*?)</\1>", re.DOTALL)
COMMAND_ENDED = re.compile(
    r'Background command "(.*)" (?:completed \(exit code (-?\d+)\)|failed with exit code (-?\d+))', re.DOTALL
)
AGENT_ENDED = re.compile(r'Agent "(.*)" finished', re.DOTALL)
TERMINAL = re.compile(r"<hc>(t\d{1,9}) exited \(([^()\n]{1,60})\)\.?(?: Read: hc read t\d{1,9})?</hc>")
INTERRUPTED = re.compile(r"\[Request interrupted by user( for tool use)?\]")
# A slash command run in the terminal (/clear, /model, a skill): Claude Code records it as a user row
# of these tags alone, which is no one's words.
COMMAND_TAG = re.compile(r"<(command-name|command-message|command-args)>(.*?)</\1>", re.DOTALL)
CLEARED = "Conversation cleared"
NAME_MAX, NOTICE_MAX = 80, 160


def is_hub(text: str) -> bool:
    """A hub message: pushed in on a channel, or typed in (agent_read.render's test)."""
    text = agent_read.clean_text(text).lstrip()
    return text.startswith("[cos hub]") or re.match(r"<channel\b", text) is not None


def is_team(text: str) -> bool:
    """A message from another session of Claude Code's team: never the owner's words."""
    text = agent_read.clean_text(text).lstrip()
    return text.startswith((TEAMMATE_INTRO, "<teammate-message", *PEER_TAGS))


def team_messages(text: str, origin: dict[str, object] | None = None) -> list[dict[str, object]]:
    """{from, kind, title, body, fold?} of each teammate or peer message in a row, in hub_in's shape.

    A session that went idle reports it as JSON ({"type": "idle_notification", "result"}): a
    "finished" row whose result is folded, since it mostly repeats what the session last sent.
    """
    found = peer_messages(text, origin)
    for match in TEAMMATE.finditer(agent_read.clean_text(text)):
        attrs = {k: html.unescape(v) for k, v in ATTRIBUTE.findall(match[1])}
        sender, body = attrs.get("teammate_id", ""), match[2].strip()
        title, kind, fold = attrs.get("summary", ""), "message", False
        try:
            data = json.loads(body) if body.startswith("{") else None
        except ValueError:
            data = None
        if isinstance(data, dict) and isinstance(data.get("type"), str):
            kind = "finished" if data["type"] == "idle_notification" else data["type"].replace("_", " ")
            sender = sender or str(data.get("from") or "")
            result = data.get("result") or data.get("reason") or data.get("content") or ""
            body = result if isinstance(result, str) else ""
            title, fold = (body.strip().partition("\n")[0] or kind), bool(body)
        elif not title:
            title, _, body = body.partition("\n")
        found.append(
            {
                "from": one_line(sender, 80),
                "kind": one_line(kind, 40),
                "title": one_line(title, 120),
                "body": body.strip()[:BODY_MAX],
                **({"fold": True} if fold else {}),
            }
        )
    return found


def peer_messages(text: str, origin: dict[str, object] | None) -> list[dict[str, object]]:
    """A subagent's report (<agent-message>) or another session's message (<cross-session-message>).

    A report comes inside the harness's frame, indented: only the report is kept, and it is folded
    to its first line. Its sender is the session's name where the row gives one, else its id.
    """
    found: list[dict[str, object]] = []
    name = origin.get("name") if origin else None
    for match in PEER.finditer(agent_read.clean_text(text)):
        attrs = {k: html.unescape(v) for k, v in ATTRIBUTE.findall(match[2])}
        sender = attrs.get("from-name") or (name if isinstance(name, str) else "") or attrs.get("from", "")
        body, report = match[3], HANDBACK in match[3]
        if report:
            body = body.partition(REPORT_FOLLOWS)[2] or body
        body = textwrap.dedent(body).strip()
        title, _, rest = body.partition("\n")
        found.append(
            {
                "from": one_line(sender, 80),
                "kind": "report" if report else "message",
                "title": one_line(title, 120),
                "body": (body if report else rest.strip())[:BODY_MAX],
                **({"fold": True} if report and rest.strip() else {}),
            }
        )
    return found


def harness_notice(text: str, origin: str | None) -> dict[str, str] | None:
    """{kind, text, detail?} of a line the harness wrote as the user's; None for the owner's words.

    Under an origin other than "human" every row is the harness's. Without one (older records), only
    a whole notification or interruption is. Under "human", only a Herdr terminal's exit, which Herdr
    types in.
    """
    bare = agent_read.clean_text(agent_read.INTERNAL.sub("", text)).strip()
    terminal = TERMINAL.fullmatch(bare)
    if terminal:
        return {"kind": "terminal", "text": f"Terminal {terminal[1]} exited ({terminal[2]})"}
    if origin == HUMAN:
        return None
    interrupted = INTERRUPTED.fullmatch(bare)
    if interrupted:
        return {"kind": "interrupt", "text": "Interrupted" + (" during a tool call" if interrupted[1] else "")}
    task = TASK.fullmatch(bare)
    if task:
        return task_notice(task[1])
    if origin is None or not bare:
        return None
    return {"kind": "harness", "text": one_line(bare, NOTICE_MAX)}


def command_notice(text: str) -> dict[str, str] | None:
    """{kind: "command", text, command} of a slash command's row; None for anything else.

    `command` is its name ("/model"): the window settles the message it sent with it.
    """
    bare = agent_read.clean_text(text).strip()
    tags = {name: value.strip() for name, value in COMMAND_TAG.findall(bare)}
    if COMMAND_TAG.sub("", bare).strip() or not tags.get("command-name"):
        return None
    name = one_line("/" + tags["command-name"].lstrip("/"), NAME_MAX)
    args = one_line(tags.get("command-args", ""), NOTICE_MAX)
    said = CLEARED if name == "/clear" else f"Ran {name}" + (f" {args}" if args else "")
    return {"kind": "command", "text": one_line(said, NOTICE_MAX), "command": name}


def task_notice(inner: str) -> dict[str, str]:
    """A background command, agent, monitor or workflow that finished or stopped.

    What it was and how it ended, with its status, id and output file folded under it. Its output
    is never copied.
    """
    fields: dict[str, str] = {}
    for key, value in TASK_FIELD.findall(inner):
        fields.setdefault(key, " ".join(html.unescape(value).split()))
    summary, status = fields.get("summary", ""), fields.get("status", "")
    command, agent = COMMAND_ENDED.fullmatch(summary), AGENT_ENDED.fullmatch(summary)
    if command:
        ended, code = ("finished", command[2]) if command[2] is not None else ("failed", command[3])
        text = f"Background command {ended}: {one_line(command[1], NAME_MAX)} (exit {code})"
    elif agent:
        text = f"Agent finished: {one_line(agent[1], NAME_MAX)}"
    else:
        text = one_line(summary, NOTICE_MAX) or f"A background task {one_line(status, 40) or 'ended'}"
    detail = [
        f"{label}: {one_line(fields[key], 300)}"
        for key, label in (
            ("summary", "Summary"),
            ("status", "Status"),
            ("task-id", "Task"),
            ("task-type", "Task"),
            ("output-file", "Output file"),
        )
        if fields.get(key)
    ]
    return {"kind": "task", "text": text, **({"detail": "\n".join(detail)} if detail else {})}


def origin_kind(origin: dict[str, object] | None) -> str | None:
    """The kind of a row's origin ("human", "task-notification", "peer", ...), if it says."""
    kind = origin.get("kind") if origin else None
    return kind if isinstance(kind, str) else None


def one_line(value: object, limit: int) -> str:
    """A short field: control characters out, whitespace folded, cut with an ellipsis."""
    text = " ".join(agent_read.clean_text(value).split()) if isinstance(value, str) else ""
    return text if len(text) <= limit else text[: limit - 1] + "…"


def body_text(value: object) -> str:
    """A message's body: control characters out, line breaks kept, cut at BODY_MAX."""
    return agent_read.clean_text(value).strip()[:BODY_MAX] if isinstance(value, str) else ""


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

    def __init__(self, app: str, *, check_item: Callable[[str], None]) -> None:
        self.check_item = check_item
        self.hub_tools = HUB_TOOLS.get(app, {})
        self.team_tools = TEAM_TOOLS.get(app, {})
        self.events: list[Event] = []
        self._key, self._at, self._n = "", "", 0

    def begin(self, key: str, at: str) -> None:
        """Events after this come from the entry `key` (stable within the session), made at `at`."""
        self._key, self._at, self._n = key, at, 0

    def add(self, event: str, /, **fields: object) -> None:
        """One event; its id is the entry's key and its place in the entry."""
        self.events.append({"id": f"{self._key}:{self._n}", "at": self._at, "type": event, **fields})
        self._n += 1

    def message(self, message: dict[str, object], origin: dict[str, object] | None = None) -> None:
        """Every event one message holds, in its order.

        `origin` is where Claude Code says a user row came from (its row's `origin`), when it says.
        """
        role, content = message.get("role"), message.get("content")
        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content
        if role == COMPACTED:
            self.add("notice", text=COMPACTION)
        elif not isinstance(blocks, list):
            return
        elif role == "user":
            self._user([b for b in blocks if isinstance(b, dict)], origin)
        elif role == "assistant":
            self._assistant([b for b in blocks if isinstance(b, dict)])
        elif role == "toolResult":
            self.result(message.get("toolCallId"), error=message.get("isError") is True, content=content)
        elif role == HUB_ROLE:
            self.hub(list(agent_read.text_blocks(blocks)))

    def hub(self, texts: list[str]) -> None:
        """Hub messages that came into the session."""
        for text in texts:
            found = hub_message(text)
            if found is not None:
                self.add("hub_in", **found)

    def _user(self, blocks: list[dict[str, object]], origin: dict[str, object] | None) -> None:
        kind = origin_kind(origin)
        texts = [str(b["text"]) for b in blocks if b.get("type") == "text" and isinstance(b.get("text"), str)]
        if any(is_hub(t) for t in texts):
            self.hub([t for t in texts if is_hub(t)])
            return  # like render: nothing else of such a message
        if kind != HUMAN and any(is_team(t) for t in texts):
            for text in texts:
                for found in team_messages(text, origin):
                    self.add("hub_in", via="team", **found)
            return
        harness = kind not in (None, HUMAN)  # never the owner's, whatever it says
        # A pasted image is a block of its own beside "[Image #1]" in the text: the first owner event
        # of the message says how many came with it.
        images = 0 if harness else sum(1 for b in blocks if b.get("type") == "image")
        for block in blocks:
            if block.get("type") == "text" and isinstance(block.get("text"), str):
                images = self._said(str(block["text"]), kind, images)
            elif block.get("type") == "tool_result":
                self.result(block.get("tool_use_id"), error=block.get("is_error") is True, content=block.get("content"))
        if images:
            self.add("owner", text="", images=images)

    def _said(self, raw: str, kind: str | None, images: int) -> int:
        """One text of a user row: a slash command, a harness notice, or the owner's words.

        Returns the images left.
        """
        notice = (command_notice(raw) if kind in (None, HUMAN) else None) or harness_notice(raw, kind)
        if notice:
            self.add("notice", **notice)
            return images
        text = prose(raw) if kind in (None, HUMAN) else ""
        if not text:
            return images
        self.add("owner", text=text, **({"images": images} if images else {}))
        return 0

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
        """A tool call: a hub row for `send`, blocks for a valid `show`, else a step."""
        name = block.get("name")
        name = name if isinstance(name, str) and agent_read.TOOL_NAME.fullmatch(name) else "tool"
        call = one_line(block.get("id"), 200)
        args = block.get("input", block.get("arguments"))
        hub = self.hub_tools.get(name) if isinstance(args, dict) else None
        team = self.team_tools.get(name) if isinstance(args, dict) else None
        if team and isinstance(args, dict):
            self.team_call(call, team, args)
            return
        if hub == "send" and isinstance(args, dict):
            self.add(
                "hub_out",
                call=call,
                to=one_line(args.get("to"), 80),
                kind=one_line(args.get("kind"), 40).lower() or "message",
                title=one_line(args.get("title"), 120),
                body=body_text(args.get("body")),
            )
            return
        if hub == "show" and isinstance(args, dict):
            try:
                shown = chat_blocks.validate(
                    args.get("blocks"), check_file=chat_blocks.existing_file, check_item=self.check_item
                )
            except (ValueError, TypeError, OverflowError):
                pass  # any call that doesn't check out (refused by the hub then, or now): a step
            else:
                self.add("blocks", call=call, blocks=shown)
                return
        self.add("step", call=call, tool=name, summary=summary(args))

    def team_call(self, call: str, team: str, args: dict[str, object]) -> None:
        """A message to another session of the team, or a session started: a hub_out row of its own kind.

        Its body is what was sent, as team_messages gives an incoming one: the message under its
        summary, or under its first line when it has none; a session's brief when one is started.
        """
        if team == "start":
            to = args.get("name") or args.get("subagent_type") or "an agent"
            self.add(
                "hub_out",
                call=call,
                via="team",
                to=one_line(to, 80),
                kind="started",
                title=one_line(args.get("description"), 120),
                body=body_text(args.get("prompt")),
            )
            return
        message, body = args.get("message"), ""
        if isinstance(message, dict):
            title = str(message.get("type") or "").replace("_", " ")
        elif isinstance(message, str) and not args.get("summary"):
            title, _, body = message.strip().partition("\n")
        else:
            title, body = str(args.get("summary") or ""), str(message or "")
        self.add(
            "hub_out",
            call=call,
            via="team",
            to=one_line(args.get("to"), 80),
            kind="message",
            title=one_line(title, 120),
            body=body_text(body),
        )

    def result(self, call: object, *, error: bool, content: object) -> None:
        """How a call ended; a denial says why as agent_read.denial does, and no output is copied."""
        why = agent_read.denial(content) if error else ""
        status = "denied" if why else "error" if error else "ok"
        self.add("step_result", call=one_line(call, 200), status=status, why=why)
