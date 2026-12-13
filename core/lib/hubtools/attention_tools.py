"""Manage the owner's Attention items through the hub."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import List, Optional

import attention
import dispatch
import hub
from herdr import HerdrError
from hub import INITIATIVE_MANAGER, MANAGER, Agent, Directory

from .base import S, HubBase, Refused, _ToolEntry, _schema, _specs
from .catalog import ToolSpec


class AttentionTools(HubBase):
    """Raise, answer and list items in Attention."""

    def me_or_role(self) -> Agent:
        """Who is asking, from Herdr when it can tell, else from how the session started."""
        try:
            return self.whoami(self.directory())
        except Refused:
            if self.role is None:
                raise
            return Agent(self.me, self.role, self.inst.initiative if self.inst.kind == "initiative"
                         else self.initiative, opened_by=self.opened_by)

    def raise_item(self, **fields) -> str:
        me = self.me_or_role()
        raiser ={"raised_by": me.id, "raised_by_desc": me.describe(), "role": me.role,
                  "initiative": "" if me.role == MANAGER else me.initiative, "folder": os.getcwd(),
                  "session": os.environ.get("CLAUDE_CODE_SESSION_ID", ""), "hub_home": str(self.inst.home),
                  "opened_by": me.opened_by}
        queue = attention.queue_dir(self.manager_home)
        try:
            id, new = attention.raise_item(queue, fields, raiser)
        except ValueError as exc:
            raise Refused(str(exc)) from None
        routed, said = dispatch.run(self.manager_home, queue, id, self.herdr, self.spool)
        if routed == dispatch.DECIDED:
            return f"{'raised' if new else 'updated'} {id}, and {said}"
        back = ("comes back to you through the hub" if me.role in (MANAGER, INITIATIVE_MANAGER) else
                "comes back to you through your initiative manager (the manager, outside the initiatives), "
                "which relays it" + ("" if me.id else ": this session has no Herdr id, so it may brief "
                                     "another agent instead"))
        return (f"{'raised' if new else 'updated'} {id}: it is in the owner's Attention list. Their answer "
                + back + (f"\n\n{said}" if said else ""))

    def answer(self, id: str, choice: str = "", answers: Optional[dict] = None, note: str = "",
               drop: bool = False) -> str:
        me = self.me_or_role()
        queue = attention.queue_dir(self.manager_home)
        try:
            item, _ = attention.load(queue, id)
        except (ValueError, UnicodeDecodeError) as exc:
            raise Refused(str(exc)) from None
        why = attention.may_see(me.role, me.initiative, me.id, item)
        if why:
            raise Refused(why)
        payload = {"choice": choice, "answers": answers or {}, "note": note}
        try:
            return attention.respond(self.manager_home, queue, id, payload, drop, f"chat, recorded by {me.id or me.role}",
                                     self.herdr, self.spool, recorder=me.id)
        except ValueError as exc:
            raise Refused(str(exc)) from None

    def take_pending(self) -> int:
        """The answers kept for this manager while it wasn't running (attention.take_pending), put in
        its own mailbox: the next pass pushes them into the session. A manager's session only. The
        manager also takes those kept for an initiative manager that isn't running (the first of the
        two to start gets it); one whose initiative manager runs is left to it, and not looked at
        again (the attention_pending source is the backstop)."""
        if not self.me or self.role not in (MANAGER, INITIATIVE_MANAGER):
            return 0
        initiative = self.inst.initiative if self.role == INITIATIVE_MANAGER else ""
        queue = attention.queue_dir(self.manager_home)
        waiting = [p for p in attention.pending(queue) if not p.get("error")]
        mine = any(p["for"] == self.role and (p.get("initiative") or "") == initiative for p in waiting)
        theirs = [p for p in waiting if self.role == MANAGER and p["for"] == attention.IM_ROLE
                  and p["name"] not in self.left]
        self.left &= {p["name"] for p in waiting}
        if not mine and not theirs:
            return 0                            # the usual case: one listing, nothing more
        try:
            d: Optional[Directory] = hub.discover(self.herdr, self.manager_home) if self.herdr.available() else None
        except (HerdrError, OSError, ValueError):
            d = None
        absent = set()
        if d is not None:                       # Herdr can't tell: leave them, look again next pass
            for p in theirs:
                if d.initiative_manager(p.get("initiative") or "") is None:
                    absent.add(p.get("initiative") or "")
                else:
                    self.left.add(p["name"])    # its initiative manager runs: its own hub takes it
        if not mine and not absent:
            return 0
        return len(attention.take_pending(self.manager_home, self.role, initiative, self.me, self.spool, d,
                                          absent=absent))

    def attention(self, state: str = "open", initiative: str = "", limit: int = 20, id: str = "") -> str:
        me = self.me_or_role()
        queue = attention.queue_dir(self.manager_home)
        if id:
            try:
                item, _ = attention.find(queue, id)
            except (ValueError, UnicodeDecodeError) as exc:
                raise Refused(str(exc)) from None
            why = attention.may_see(me.role, me.initiative, me.id, item)
            if why:
                raise Refused(why)
            return f"{item['id']} ({item.get('status', '?')}): {item['path']}\n\n" + \
                Path(item["path"]).read_text(encoding="utf-8").strip()
        if state not in ("open", "answered", "all"):
            raise Refused(f"state is open, answered or all, not {state!r}")
        if me.role == INITIATIVE_MANAGER and initiative and initiative != me.initiative:
            raise Refused(f"an initiative manager sees {me.initiative}'s items only")
        try:
            found = ((attention.items(queue) if state != "answered" else [])
                     + (attention.closed_items(queue) if state != "open" else []))
        except OSError as exc:
            raise Refused(f"the Attention list can't be read: {exc}") from None
        found = [i for i in found if not attention.may_see(me.role, me.initiative, me.id, i)
                 and (not initiative or i.get("initiative") == initiative)]
        found.sort(key=attention.last_change, reverse=True)
        whose = (f"of {initiative}" if initiative else "in every initiative" if me.role == MANAGER
                 else f"of {me.initiative}" if me.role == INITIATIVE_MANAGER else "you raised")
        what = {"open": "open", "answered": "answered or dropped", "all": "open, answered or dropped"}[state]
        if not found:
            return f"no {what} items {whose}"
        limit = max(1, min(int(limit or 20), 100))
        lines = [f"{len(found)} {what} item{'s' if len(found) != 1 else ''} {whose}"
                 + (f", the newest {limit}:" if len(found) > limit else ":")]
        for i in found[:limit]:
            lines += [""] + self.attention_lines(i)
        return "\n".join(lines)

    @staticmethod
    def attention_lines(i: dict) -> List[str]:
        """One item of the `attention` tool's list: its line, its title, and an answered one's answer."""
        if i.get("error"):
            return [f"{i['id']} · UNREADABLE: {i['error']}"]
        where = i.get("initiative") or ("manager" if i.get("role") == MANAGER else "-")
        raised = f"raised by {i.get('raised_by') or '-'}"
        if i.get("raised_by_desc"):
            raised += f" ({i['raised_by_desc']})"
        status = i.get("status", "?")
        if status == attention.OPEN:
            head = [status, raised, f"{attention.ago(i.get('updated') or i.get('created', ''))} ago"]
        else:
            by = i.get("decided_by") or attention.OWNER          # closed before decided_by: the owner's
            when = attention.ago(i.get("answered", ""))
            head = [f"{status} by {by} ({i.get('answered_via', '?')}) {when} ago", raised]
        out = [" · ".join([i["id"], i.get("kind", "?"), where] + head), f"  {i.get('title', '')}"]
        answer = i.get("answer")
        if status != attention.OPEN and isinstance(answer, dict):
            try:
                words = attention.answer_text(i, answer, status)
            except (KeyError, TypeError):
                words = json.dumps(answer, ensure_ascii=False)
            out.append("  " + " · ".join(words.splitlines()))
        return out


def _raise_spec(session: AttentionTools) -> _ToolEntry:
    return ("raise", "Put something that needs the owner in their Attention list in Herdr: a review, an "
        "approval, a merge, an error, a question. They see it with the others, read it beside the "
        "list, and answer with buttons, or open this conversation to talk it over. "
        + {MANAGER: "The answer comes back to you through the hub (kind answer, or dropped, from owner). ",
           INITIATIVE_MANAGER: "The answer comes back to you through the hub (kind answer, or dropped, "
                               "from owner). "}.get(session.role or "",
                                                    "The answer comes back to you through your initiative "
                                                    "manager (the manager, outside the initiatives), which "
                                                    "relays it with send. ")
        + "The same key again updates the item. Use it, not send, when the owner has to choose or read "
        "something.",
        _schema({"key": {**S, "description": "stable id: a-z, 0-9, -; the same key updates the item"},
                 "title": {**S, "description": "one line, at most 120 characters"},
                 "kind": {**S, "enum": list(attention.KINDS)},
                 "about": {**S, "description": "what it is about, a few sentences"},
                 "decide": {**S, "description": "what the owner has to decide"},
                 "recommendation": {**S, "description": "what you recommend, and why"},
                 "options": {"type": "array", "items": S, "maxItems": attention.MAX_OPTIONS,
                             "description": "the answers to the decision, shown as buttons"},
                 "questions": {"type": "array", "maxItems": attention.MAX_QUESTIONS, "items": {
                     "type": "object", "required": ["id", "text"], "additionalProperties": False,
                     "properties": {"id": S, "text": S, "options": {"type": "array", "items": S},
                                    "free": {"type": "boolean", "description": "a typed answer is allowed"}}},
                     "description": "more questions, one row of buttons each"},
                 "file": {**S, "description": "an absolute path to the file it is about (shown below it)"},
                 "body": {**S, "description": "Markdown: the details, the evidence"}},
                ["key", "title", "kind", "about", "decide"]), session.raise_item)


def specs(session: AttentionTools) -> dict[str, ToolSpec]:
    """Describe the Attention tools available to this session."""
    return _specs([
        _raise_spec(session),
        ("answer", "Record the owner's answer to an Attention item when they gave it in chat, not in "
            "the panel: the same checks, it leaves the list, and it goes to the item's initiative manager "
            "(the manager, for an item of no initiative), naming the agent that raised it, to relay; not "
            "back to you when you are that manager (then relay it yourself: the attention-answer skill). "
            "The manager: any item; an initiative manager: its initiative's; an agent: the ones it raised.",
            _schema({"id": {**S, "description": "the item's id, like shop.pricing-page (raise returns it)"},
                     "choice": {**S, "description": "one of its options"},
                     "answers": {"type": "object", "additionalProperties": S,
                                 "description": "question id -> answer"},
                     "note": S, "drop": {"type": "boolean", "default": False,
                                         "description": "the owner doesn't want to act on it"}},
                    ["id"]), session.answer),
        ("attention", "The owner's Attention list as you may see it: the manager every item, an initiative "
            "manager its initiative's, any other agent the items it raised. Each: id, kind, initiative, "
            "title, who raised it, age, state; an answered or dropped one also the answer (choice, "
            "answers, note) and who decided (the owner, or what the decision dispatcher names). With "
            "id: that one item in full.",
            _schema({"state": {**S, "enum": ["open", "answered", "all"], "default": "open",
                               "description": "open (default); answered (answered or dropped: the history); all"},
                     "initiative": {**S, "description": "only this initiative's (within what you may see)"},
                     "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
                     "id": {**S, "description": "one item in full: an open item's id, or an answered one's "
                                                "(as this lists it, or the id it had while open)"}},
                    []), session.attention),
    ])
