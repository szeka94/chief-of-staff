"""Send, list and read hub messages."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List

import hub
import initiative as ini_lib
import instance
from hub import AGENT, INITIATIVE_MANAGER, MANAGER, TICKET_AGENT, Agent, Directory

from .base import S, HubBase, Refused, _schema, _specs
from .bus_tools import BusTools, bus_listener
from .catalog import ToolSpec


FOUND_WAIT = 30  # seconds an initiative manager just started has to show up in Herdr


class Messages(BusTools, HubBase):
    """Deliver and file messages between agents."""

    def _recipient(self, d: Directory, me: Agent, to: str) -> tuple[Agent | None, str]:
        names = set(hub.known(self.manager_home))
        if to == MANAGER:
            target, initiative = d.manager(), ""
        elif to in names:
            target, initiative = d.initiative_manager(to), to
        else:
            target = d.get(to)
            if target is None:
                raise Refused(f"no live agent {to!r} (list_agents shows whom you may message)")
            initiative = target.initiative if target.role == INITIATIVE_MANAGER else ""
        # not running: the rules still say whether it may be reached (and then it is filed, or started)
        why = hub.may_message(me, target or Agent(to, MANAGER if to == MANAGER else INITIATIVE_MANAGER, initiative))
        if why:
            raise Refused(f"{to}: {why}")
        if target is None and not (me.role == MANAGER or me.role == INITIATIVE_MANAGER and to == MANAGER):
            raise Refused(f"{to} isn't running")
        return target, initiative

    def send(self, to: str, body: str, kind: str = "", title: str = "") -> str:
        """Deliver a message to a permitted recipient, filing it where the mailbox rules apply."""
        body, kind, to = body.strip(), " ".join(kind.split()).lower(), to.strip()
        if not body:
            raise Refused("body is empty")
        d = self.directory()
        me = self.whoami(d)
        target, initiative = self._recipient(d, me, to)

        # Between the manager and an initiative manager, a mailbox kind is filed too; any other kind
        # (a question, an fyi) is only delivered.
        box = ("inbox" if me.role == MANAGER and initiative else
               "outbox" if me.role == INITIATIVE_MANAGER and (to == MANAGER or (target is not None and
                                                                               target.role == MANAGER)) else "")
        filed = bool(box) and kind in instance.ENTRY_KINDS[box]
        if target is None and not filed:
            kinds = " or ".join(instance.ENTRY_KINDS[box or "inbox"])
            raise Refused(f"{to} isn't running: only a {kinds} is filed for it"
                          + (" (and starts it)" if box == "inbox" else ""))
        record = self.file(initiative if box == "inbox" else me.initiative, box, kind, title, body) if filed else ""
        msg = hub.message(me, target.id if target else to, body, kind, title, record)
        self._shadow_send(d, me, target, initiative=initiative, msg=msg)
        if filed and kind in instance.QUEUED.get(box, ()):
            return (f"queued: {record}. A report is low priority: it doesn't wake the manager; its signal "
                    "watch brings it in with its next wake or briefing. Something that can't wait is an "
                    "escalation (or a decision for the owner).")

        if target is None:
            if me.role == INITIATIVE_MANAGER:
                return f"filed: {record}. The manager isn't running in Herdr; its signal watch picks it up."
            woke = self.wake(initiative)
            deadline = self.clock() + FOUND_WAIT        # Herdr sees the new agent a few seconds after it starts
            while (target := self.directory().initiative_manager(initiative)) is None and self.clock() < deadline:
                self.sleep(self.poll)
            if target is None:
                return f"filed: {record}. {woke}"
            self.spool.put(target.id, hub.message(me, target.id, body, kind, title, record))
            return f"filed: {record}. {woke}\nThe message goes to it as {target.id} as well."
        copy_note = ""
        if _copies_manager_message(me, target):
            copy_note = self._copy_to_initiative_manager(d, me, msg)
        return self._deliver(d, target, msg) + copy_note

    def _shadow_send(
        self, d: Directory, me: Agent, target: Agent | None, *, initiative: str, msg: dict[str, str],
    ) -> None:
        recipient = target or Agent(msg["to"], INITIATIVE_MANAGER if initiative else MANAGER, initiative)
        copy = d.initiative_manager(me.initiative) if _copies_manager_message(me, recipient) else None
        found = d.get(me.id)
        session = self.claude_session or self.registered_session or (found.session if found else "")
        self.dispatch.shadow.append(me, recipient, msg, copy=copy, session=session)

    def _copy_to_initiative_manager(self, d: Directory, me: Agent, msg: dict[str, str]) -> str:
        im = d.initiative_manager(me.initiative)
        if im is None:
            return f"\nNo copy: {me.initiative}'s initiative manager isn't running."
        body = f"Copy of what {me.id} sent the manager:\n\n{msg['body']}"
        self._deliver(d, im, hub.message(me, im.id, body, "fyi", msg["title"]))
        msg["reply_hint"] = (
            f"{me.initiative}'s initiative manager has a copy. Answer through it unless it is down."
        )
        return ""

    def _deliver(self, d: Directory, target: Agent, msg: dict[str, str]) -> str:
        record = msg["file"]
        path = self.spool.put(target.id, msg)
        where = f"{target.id} ({target.describe()}, {target.space} / {target.tab})"
        if target.listens and target.id != self.me:
            return f"sent to {where}: its hub pushes it in" + (f". Filed: {record}" if record else "")
        queue = sorted(p for p in path.parent.iterdir() if p.suffix == ".json" and not p.name.startswith("."))
        if queue[0] == path and queue[0].stat().st_mtime <= self.now():
            self.dispatch.type_out({target.id: [path]}, d)
        if path.exists():
            return (f"queued for {where}: it is waiting on a dialog or the owner's draft; it is typed in as "
                    "soon as it can take it" + (f". Filed: {record}" if record else ""))
        return f"typed into {where}" + (f". Filed: {record}" if record else "")

    def file(self, initiative: str, box: str, kind: str, title: str, body: str) -> str:
        """The mailbox record of a message between the manager and an initiative manager."""
        homes = instance.initiative_managers(self.manager_home)
        if initiative not in homes:
            if box == "inbox":
                return ""               # an initiative manager without a home here: the message is enough
            raise Refused(f"{initiative} has no home in initiatives/: nowhere to file the report")
        try:
            path = instance.write_entry(homes[initiative] / box, kind, initiative, title, body)
        except ValueError as exc:
            raise Refused(str(exc)) from None
        self.spool.mark(str(path))      # delivered by send, not again by the mailbox pass
        return str(path)

    def wake(self, initiative: str) -> str:
        ini = ini_lib.load(self.manager_home, initiative)
        if ini_lib.MANAGER not in ini.parts:
            return (f"{initiative}'s initiative manager isn't running and initiative.toml has no manager "
                    "part to start: it reads the message when it starts")
        out = self.cos(lambda c: c.run(initiative, [ini_lib.MANAGER]))
        return f"{initiative}'s initiative manager wasn't running: started it.\n{out}"

    def list_agents(self) -> str:
        """List reachable agents and their known conversation ids."""
        d = self.directory()
        me = self.whoami(d)
        agents = d.visible_to(me)
        if not agents:
            return "nobody you may message is running"
        groups: Dict[str, List[Agent]] = {}
        for a in agents:
            key = "manager" if a.role == MANAGER else a.initiative or "outside the initiatives"
            groups.setdefault(key, []).append(a)
        lines = [f"You are {me.id or '?'} ({me.describe()}). send to an id:"]
        for key in sorted(groups, key=lambda k: (k != "manager", k == "outside the initiatives", k)):
            lines.append(key)
            for a in sorted(groups[key], key=lambda a: (a.role != INITIATIVE_MANAGER, a.tab)):
                how = "pushed" if a.listens else "typed (has the hub's tools)" if a.hub else "typed"
                session = f" · session id: {a.session}" if a.session else ""
                lines.append(f"  {a.id}  {a.describe()} · {a.space} / {a.tab} · {a.status or '?'} · {how}{session}")
        return "\n".join(lines)

    def boxes(self) -> List[Path]:
        if self.inst.kind == "initiative":
            return [self.inst.home / "inbox"]
        return [folder / "outbox" for folder in instance.initiative_managers(self.manager_home).values()]

    def read_messages(self, limit: int = 5) -> str:
        boxes = self.boxes() if self.manages or bus_listener(self) is None else []
        files = sorted((p for box in boxes if box.is_dir() for p in box.iterdir()
                        if p.suffix == ".md" and not p.name.startswith(".")), key=lambda p: p.name, reverse=True)
        mailbox = [f"## {p}\n{p.read_text(encoding='utf-8').strip()}" for p in files[:limit]]
        queue = self.bus_read_messages()
        return "\n\n".join(queue + mailbox) or "no messages"


def _copies_manager_message(sender: Agent, recipient: Agent) -> bool:
    return recipient.role == MANAGER and sender.role in (AGENT, TICKET_AGENT) and bool(sender.initiative)


def specs(session: Messages) -> dict[str, ToolSpec]:
    """Describe the message tools available to this session."""
    record = {MANAGER: " To an initiative manager, kind task or ticket (with a title) is filed in its inbox "
                       "too, and starts it when it isn't running; any other kind (question, fyi, …) is only "
                       "delivered.",
              INITIATIVE_MANAGER: " To the manager, the kind is the priority. report (low): filed in your "
                                  "outbox and queued, never pushed: the manager's signal watch brings it in "
                                  "with its next wake or briefing, so send one whenever your state changes. "
                                  "escalation (high: stuck or failing) and decision (only the owner can decide: "
                                  "your recommendation in the body): filed and pushed in now, waking it. "
                                  "Each needs a title. Any other kind (question, fyi, …) is only "
                                  "delivered."}.get(session.role or "", "")
    if session.role in (AGENT, TICKET_AGENT):
        record = (" You can message the manager directly. If you belong to an initiative, its manager gets "
                  "an FYI copy when running. If it is down, the hub tells you that it skipped the copy.")
    out = [
        ("send", "Message another agent: the one way to reach one. It is pushed into its session, or typed "
            "into its terminal (after the owner's unfinished draft, never into a dialog), and wakes it, "
            "except a report to the manager (below). "
            "to: an id from list_agents, \"manager\", or an initiative's name for its initiative manager."
            + record,
            _schema({"to": S, "body": {**S, "description": "the message: what happened, the evidence, the ask"},
                     "kind": {**S, "description": "one word: task, ticket, report, escalation, decision, question, …"},
                     "title": {**S, "description": "one short line"}}, ["to", "body"]), session.send),
        ("list_agents", ("The agents you may message, by initiative: id, role, tab, status, and whether a "
            "message is pushed (it has the hub) or typed, with session ids when known. Agents only: "
            "the shells and servers in a space are not listed."), _schema({}, []), session.list_agents),
    ]
    listener = bus_listener(session)
    if session.manages or listener is not None:
        mailbox = "The newest mailbox entries sent to you, whole, newest first (the record of what send delivered)."
        description = mailbox
        props = {"limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 5}} if session.manages else {}
        if listener is not None:
            description = ("Take unread bus messages and signals, including quiet reports and briefing signals. "
                           "Also show your open events without resolving them.")
            if session.manages:
                description += " Also show the newest mailbox entries (limit applies to those alone)."
        out.append(("read_messages", description, _schema(props, []), session.read_messages))
    return _specs(out)
