"""The one ticket a Codex worker works on: read it with its comments, comment on it, move it.

A board's tool reads, writes and deletes any ticket, so a worker never gets it. The hub calls it instead,
for the ticket the worker was opened with. That name and the way to the board are kept in the worker's
Codex home, which the worker can't read or write.
"""

from __future__ import annotations

import html
import json
import re
import shlex
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import initiative
import launcher_servers
import mcp_ask

NAME = re.compile(r"[A-Z][A-Z0-9]{0,15}-[1-9][0-9]{0,6}")
KEPT, WAY = "ticket", "board.json"  # in the worker's Codex home: which ticket, and how to reach its board
STATES = {"in_progress": "In Progress", "in_review": "In Review", "needs_info": "Needs Info"}
COMMENTS, COMMENT_MAX = 50, 10_000
BLOCKS = {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "pre", "tr", "br", "ul", "ol", "table", "blockquote"}


class _Text(HTMLParser):
    """A ticket's HTML as plain text: what a reader sees, with where links lead."""

    def __init__(self) -> None:
        super().__init__()
        self.out: list[str] = []
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in BLOCKS and self.out[-1:] != ["- "]:
            self.out.append("\n")
        if tag == "li":
            self.out.append("- ")
        elif re.fullmatch("h[1-6]", tag):
            self.out.append("## ")
        elif tag == "a":
            self.links.append(dict(attrs).get("href") or "")
        elif tag in ("img", "image-component"):
            self.out.append("[image]")

    def handle_endtag(self, tag: str) -> None:
        if tag in BLOCKS:
            self.out.append("\n")
        elif tag == "a" and self.links and (link := self.links.pop()):
            self.out.append(f" ({link})")

    def handle_data(self, data: str) -> None:
        self.out.append(data)


def plain(text: str) -> str:
    """HTML as text, with no more than one empty line in a row."""
    parser = _Text()
    parser.feed(text)
    parser.close()
    return re.sub(r"\n[ \t]*(?:\n[ \t]*)+", "\n\n", "".join(parser.out)).strip()


def _markup(text: str) -> str:
    """A worker's text as a comment's HTML: it is only text, and an @[name] in it notifies nobody."""
    quiet = html.escape(text.strip()).replace("@", "@\u200b")
    return "".join(f"<p>{part.replace(chr(10), '<br>')}</p>" for part in re.split(r"\n\s*\n", quiet))


def way(ini: initiative.Initiative, env: Mapping[str, str]) -> dict[str, Any]:
    """The server that reaches this initiative's board: one its launcher loads and its [board] names."""
    if ini.board is None or not ini.launcher:
        raise ValueError(f"{ini.name} has no [board] in initiative.toml, or no launcher")
    found = launcher_servers.record(shlex.split(ini.launcher), ini.folder, {**env, **ini.env})
    for pattern in ini.board.tools:
        _, name, rest = [*pattern.split("__", 2), ""][:3]
        if name in found:
            way = {"server": found[name], "prefix": rest.rstrip("*"), "project": ini.board.project}
            return {**way, "folder": str(ini.folder), "env": ini.env}
    raise ValueError(
        f"no tool server that {ini.name}'s launcher loads ({', '.join(found) or 'none'}) is in [board] tools: "
        "add mcp__<server>__*"
    )


class Ticket:
    """The ticket of one worker, over an open connection to its board."""

    def __init__(self, tools: mcp_ask.Tools, prefix: str, project: str, name: str) -> None:
        self.tools, self.prefix, self.project = tools, prefix, project
        self.item = self._call("workitem", action="retrieve_by_identifier", workitem_identifier=name)
        if self.item.get("project_id") != project or self.item.get("identifier") != name:
            raise ValueError(f"{name} is not on this initiative's board")

    def _call(self, tool: str, **args: object) -> dict[str, Any]:
        said: dict[str, Any] = json.loads(self.tools.call(self.prefix + tool, args))
        return said

    def _own(self, tool: str, action: str, **args: object) -> dict[str, Any]:
        return self._call(tool, action=action, project_id=self.project, workitem_id=self.item["id"], **args)

    def title(self) -> str:
        """Its name and state in one line."""
        return f"{self.item['identifier']}: {self.item['name']} ({self.item['state']['name']})"

    def read(self) -> str:
        """The whole ticket, comments oldest first."""
        labels = ", ".join(label["name"] for label in self.item.get("labels") or []) or "none"
        rows = self._own("workitem_comment", "list", per_page=COMMENTS)
        said = [
            f"--- {row['actor']['display_name']}, {row['created_at'][:16]}\n{plain(row['comment_html'])}"
            for row in reversed(rows["data"])
        ]
        if rows.get("has_more"):
            said.insert(0, f"[older comments are left out: these are the last {COMMENTS}]")
        head = f"{self.title()}\nPriority: {self.item['priority']}. Labels: {labels}."
        return "\n\n".join([head, plain(self.item.get("description_html") or ""), "Comments:", *(said or ["none"])])

    def comment(self, text: str) -> None:
        """Add a comment."""
        if len(text) > COMMENT_MAX:
            raise ValueError(f"a comment has at most {COMMENT_MAX} characters")
        self._own("workitem_comment", "create", comment_html=_markup(text))

    def move(self, state: str) -> None:
        """Put it in one of the states a worker may choose."""
        if state not in STATES:
            raise ValueError(f"state is one of {', '.join(STATES)}")
        self._own("workitem", "update", state=STATES[state])


@contextmanager
def ticket(way: Mapping[str, Any], name: str, env: Mapping[str, str], clock: Callable[[], float]) -> Iterator[Ticket]:
    """The ticket, for as long as the block runs."""
    if not NAME.fullmatch(name):
        raise ValueError(f"{name!r} is not a ticket's name, like SHOP-12")
    place = mcp_ask.Place(Path(way["folder"]), {**env, **way["env"]}, clock)
    with mcp_ask.tools(way["server"], place) as tools:
        yield Ticket(tools, way["prefix"], way["project"], name)


def keep(home: Path, name: str, way: Mapping[str, Any]) -> None:
    """Write both down for the worker's own hub. The way may hold a key, so only the owner reads it."""
    (home / KEPT).write_text(name, encoding="utf-8")
    fresh = home / f"{WAY}.new"
    fresh.touch(mode=0o600)
    fresh.write_text(json.dumps(way), encoding="utf-8")
    fresh.replace(home / WAY)


def kept(home: Path) -> str:
    """The ticket of the worker with this Codex home; empty when it was opened without one."""
    path = home / KEPT
    return path.read_text(encoding="utf-8").strip() if path.is_file() else ""


def use(home: Path, env: Mapping[str, str], clock: Callable[[], float], comment: str, state: str) -> str:
    """What the worker's tool does: comment, then move, and read when neither is asked."""
    name, way = kept(home), json.loads((home / WAY).read_text(encoding="utf-8"))
    with ticket(way, name, env, clock) as own:
        if state and state not in STATES:
            raise ValueError(f"state is one of {', '.join(STATES)}")
        if comment.strip():
            own.comment(comment)
        try:
            if state:
                own.move(state)
        except ValueError as exc:
            if comment.strip():
                raise ValueError(
                    f"the comment is on {name}, but the move failed (don't comment again): {exc}"
                ) from None
            raise
        if not comment.strip() and not state:
            return own.read()
        done = [*(["commented"] if comment.strip() else []), *([f"moved to {STATES[state]}"] if state else [])]
        return f"{name}: {', '.join(done)}"
