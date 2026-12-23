"""Send, list and read hub messages."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Dict, List

import agent_record
import hub
import initiative as ini_lib
import instance
import kept_messages
from bus import listeners
from hub import AGENT, INITIATIVE_MANAGER, MANAGER, TICKET_AGENT, Agent, Directory
from message_log import document_fields, listener, message_entry, reply_line, sender_fields
from message_queue import MessageQueue, addresses

from . import mailbox_view
from .base import HubBase, Refused, S, _schema, _specs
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
            if self.dispatch.queue is not None:
                target = target or _worker_recipient(self.manager_home, d, to)
            if target is None:
                raise Refused(f"no live agent {to!r} (list_agents shows whom you may message)")
            initiative = target.initiative if target.role == INITIATIVE_MANAGER else ""
        # not running: the rules still say whether it may be reached (and then it is filed, or started)
        why = hub.may_message(me, target or Agent(to, MANAGER if to == MANAGER else INITIATIVE_MANAGER, initiative))
        if why:
            raise Refused(f"{to}: {why}")
        if self.dispatch.queue is None and target is None and not (
            me.role == MANAGER or (me.role == INITIATIVE_MANAGER and to == MANAGER)
        ):
            raise Refused(f"{to} isn't running")
        return target, initiative

    def send(
        self, to: str, body: str, kind: str = "", title: str = "", *, file: str = "", re: str = "",
    ) -> str:
        """Deliver a message to a permitted recipient, filing it where the mailbox rules apply."""
        body, kind, to = body.strip(), " ".join(kind.split()).lower(), to.strip()
        if not body:
            raise Refused("body is empty")
        d = self.directory()
        me = self.whoami(d)
        try:
            body = body.replace("\r\n", "\n")
            hub.refuse_keys(title + body)
            body = hub.worker_words(me, kind, body)
        except ValueError as exc:
            raise Refused(str(exc)) from None
        target, initiative = self._recipient(d, me, to)

        documents = self._documents(me, target, initiative, kind, file=file, re=re) if file or re else {}
        if documents and kind == "task":
            sender = Agent(me.id, me.role, me.initiative, session=self._session_id(d))
            if listener(sender) is None:
                raise Refused("a document task needs a sender with a stable session id")
        if self.dispatch.queue is not None:
            return self._queue_send(d, me, target, address=(to, initiative), content=(body, kind, title),
                                    documents=documents)
        return self._mailbox_send(d, me, target, address=(to, initiative), content=(body, kind, title))

    def _documents(
        self, me: Agent, target: Agent | None, initiative: str, kind: str, *, file: str, re: str,
    ) -> dict[str, str]:
        home = self.manager_home
        if home is None or not self.durable_messages:
            raise Refused('file and re need [hub] messages = "both"')
        if target is not None and listener(target) is None:
            raise Refused("a document message needs a recipient with a stable session id")
        scope = initiative or (target.initiative if target else "") or me.initiative
        try:
            return document_fields(home, scope, kind, file=file, re=re)
        except ValueError as exc:
            raise Refused(str(exc)) from None

    def _mailbox_send(
        self, d: Directory, me: Agent, target: Agent | None, *,
        address: tuple[str, str], content: tuple[str, str, str],
    ) -> str:
        to, initiative = address
        body, kind, title = content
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

    def _queue_send(
        self, d: Directory, me: Agent, target: Agent | None, *,
        address: tuple[str, str], content: tuple[str, str, str], documents: dict[str, str],
    ) -> str:
        queue = self.dispatch.queue
        if queue is None:
            raise Refused("durable messages are not enabled")
        to, initiative = address
        body, kind, title = content
        recipient = target or Agent(to, INITIATIVE_MANAGER if initiative else MANAGER, initiative)
        endpoint = listener(recipient)
        if endpoint is None:
            if kind == "report":
                raise Refused("a quiet report needs a recipient with a stable session id")
            return self._mailbox_send(d, me, target, address=address, content=content)
        box = _mailbox(me, recipient) if self.dispatch.message_mode != "log" else ""
        filed = kind in instance.ENTRY_KINDS.get(box, ())
        record = (
            self.file(initiative or me.initiative, box, kind, title, _mailbox_body(body, documents)) if filed else ""
        )
        msg = _queue_content(content, documents, record)
        copy = (listeners.im(me.initiative),) if _copies_manager_message(me, recipient) else ()
        origin = sender_fields(me, me.id or me.role, self._session_id(d))
        queue.append(message_entry(origin, endpoint, msg, cc=copy), mailbox=bool(record))
        if record:
            self.spool.mark(record)
        result = f"queued for {to}" + (f". Filed: {record}" if record else "")
        if kind == "report":
            return result + ". A report stays quiet; read_messages shows it."
        if target is None and box == "inbox" and filed:
            return result + f". {self.wake(initiative)}"
        try:
            self._stage(queue, d, (endpoint, *copy))
        except OSError:
            return result + ". The runtime spool will retry delivery."
        return result + ". Recipient receipt unconfirmed."

    def _stage(self, queue: MessageQueue, directory: Directory, endpoints: tuple[str, ...]) -> None:
        live = addresses(directory.agents.values())
        selected = {live[address] for address in endpoints if address in live}
        if selected:
            queue.handoff(live, self.spool, only=endpoints)
            waiting = self.spool.waiting(self.now())
            self.dispatch.type_out({to: files for to, files in waiting.items() if to in selected}, directory)

    def _session_id(self, directory: Directory | None = None) -> str:
        found = directory.get(self.me) if directory else None
        return self.claude_session or self.registered_session or (found.session if found else "")

    def message_listener(self) -> str | None:
        """Identify this session without inspecting Herdr when listing its tools."""
        if self.dispatch.queue is None or self.role is None:
            return None
        initiative = self.inst.initiative if self.role == INITIATIVE_MANAGER else self.initiative
        return listener(Agent(self.me, self.role, initiative, session=self._session_id()))

    def messages_waiting_to_push(self) -> bool:
        """Check whether the session still owes startup delivery before starting signals."""
        queue, address = self.dispatch.queue, self.message_listener()
        return queue is not None and address is not None and any(
            row["kind"] != "report" for row in queue.unread(address)
        )

    def _shadow_send(
        self, d: Directory, me: Agent, target: Agent | None, *, initiative: str, msg: dict[str, str],
    ) -> None:
        recipient = target or Agent(msg["to"], INITIATIVE_MANAGER if initiative else MANAGER, initiative)
        copy = d.initiative_manager(me.initiative) if _copies_manager_message(me, recipient) else None
        session = self._session_id(d)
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
        address = listener(target)
        if not record and address and self.manager_home and target.role in (MANAGER, INITIATIVE_MANAGER):
            msg = kept_messages.keep(self.manager_home, address, msg, self.spool.clock)
        path = self.spool.put(target.id, msg)
        where = f"{target.id} ({target.describe()}, {target.space} / {target.tab})"
        box = self.spool.files(path.parent)
        typed = box and box[0] == path and self.dispatch.type_out({target.id: [path]}, d)
        result = "typed into" if typed else "queued for"
        return f"{result} {where}. Recipient receipt unconfirmed." + (f" Filed: {record}" if record else "")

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
        if not self.durable_messages:
            self.spool.mark(str(path))  # delivered by send, not again by the mailbox pass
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
                how = "pushed" if self.dispatch.listens(a) else "typed (has the hub's tools)" if a.hub else "typed"
                session = f" · session id: {a.session}" if a.session else ""
                lines.append(f"  {a.id}  {a.describe()} · {a.space} / {a.tab} · {a.status or '?'} · {how}{session}")
        return "\n".join(lines)

    def boxes(self) -> List[Path]:
        if self.dispatch.message_mode == "log":
            return []
        if self.inst.kind == "initiative":
            return [self.inst.home / "inbox"]
        return [folder / "outbox" for folder in instance.initiative_managers(self.manager_home).values()]

    def read_messages(self, limit: int = 5, *, whole: bool = False) -> str:
        """Take waiting work and still show the newest mailbox entries."""
        queue = self.dispatch.queue
        address = self.message_listener()
        boxes = self.boxes() if self.manages or (queue is None and bus_listener(self) is None) else []
        mailbox = mailbox_view.render(boxes, limit=limit, now=self.now(), whole=whole)
        messages = queue.take(address, self.spool) if queue is not None and address is not None else []
        signals = self.bus_read_messages()
        return "\n\n".join(self._undelivered(limit) + messages + signals + mailbox) or "no messages"

    def _undelivered(self, limit: int) -> list[str]:
        """What was sent to this manager and never reached its session; what is shown counts as read from now on."""
        address = listener(Agent(self.me, self.role or "", self.inst.initiative)) if self.manages else None
        if address is None or self.manager_home is None:
            return []
        found = kept_messages.waiting(self.manager_home, address)
        out = [f"Not a message, left where it is: {path}" for path in found.broken[:limit]]
        for path, msg in list(found.messages.items())[:limit]:
            text = hub.render(msg, typed=False, receiver_has_hub=True)
            out.append(f"Sent {msg['sent']}, not delivered until now:\n\n{text}")
            kept_messages.take(path)
        if rest := Counter(msg["from"] for msg in list(found.messages.values())[limit:]):
            more = ", ".join(f"{count} from {sender}" for sender, count in rest.most_common())
            out.append(f"More that was not delivered: {more}. Call read_messages again for the next {limit}.")
        return out


def _mailbox_body(body: str, documents: dict[str, str]) -> str:
    file = ["", f"(record: {documents['file']})"] if documents.get("file") else []
    return "\n".join([body, *file, *reply_line(documents)])


def _queue_content(content: tuple[str, str, str], documents: dict[str, str], record: str) -> dict[str, str]:
    body, kind, title = content
    msg = {"kind": kind or "message", "title": " ".join(title.split()), "body": body, "file": record}
    if documents:
        msg.update(documents, mailbox=record)
    return msg


def _mailbox(sender: Agent, recipient: Agent) -> str:
    if sender.role == MANAGER and recipient.role == INITIATIVE_MANAGER:
        return "inbox"
    if sender.role == INITIATIVE_MANAGER and recipient.role == MANAGER:
        return "outbox"
    return ""


def _worker_recipient(home: Path | None, directory: Directory, session: str) -> Agent | None:
    live = next((a for a in directory.agents.values() if a.session and a.session == session), None)
    if live is not None:
        return live
    if home is None or not agent_record.valid_session(session):
        return None
    try:
        closed = agent_record.load(home, session)
    except ValueError:
        return None
    return Agent(session, closed["role"], closed["initiative"], opened_by=closed["opened_by"], session=session)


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
    durable = session.durable_messages
    exception = "except a report to the manager (below). "
    if durable:
        exception = "except a report, which stays quiet. "
        record = (" In this home, messages to a known offline recipient wait for its session. Use a worker's "
                  "session id if it is down. Mailbox kinds are still filed; task and ticket can start an "
                  "initiative manager. A worker's initiative manager gets its own FYI copy.")
    if session.dispatch.message_mode == "log":
        record = (" In log mode no mailbox files are written. Messages to a known offline recipient wait; "
                  "use a worker's session id if it is down. For tasks and reports use file to point at a brief "
                  "or report, and re to link a report back to its brief. A worker's initiative manager gets "
                  "its own FYI copy.")
    out = [
        ("send", "Message another agent. A queued receipt means delivery is pending. The hub tries a ready "
            "session channel or the terminal when it can accept input (after the owner's draft, never into a dialog), "
            + exception + "to: an id from list_agents, \"manager\", or an initiative's name for its initiative manager."
            + record,
            _send_schema(durable=durable), session.send),
        ("list_agents", ("The agents you may message, by initiative: id, role, tab, status, and channel or typed "
            "delivery, with session ids when known. Agents only: "
            "the shells and servers in a space are not listed."), _schema({}, []), session.list_agents),
    ]
    if read := _read_spec(session, durable=durable):
        out.append(read)
    return _specs(out)


def _send_schema(*, durable: bool) -> dict[str, object]:
    props = {
        "to": S,
        "body": {**S, "description": "the message: what happened, the evidence, the ask"},
        "kind": {**S, "description": "one word: task, ticket, report, escalation, decision, question, …"},
        "title": {**S, "description": "one short line"},
    }
    if durable:
        props.update({
            "file": {**S, "description": "existing document in the initiative's briefs/ or reports/, or the "
                                         "manager's reports/; for a task use briefs/. Absolute or relative to the "
                                         "manager home. Summarize it in body; do not copy the document."},
            "re": {**S, "description": "for a report, the initiative brief it answers (same path as the task's file)"},
        })
    return _schema(props, ["to", "body"])


def _read_spec(session: Messages, *, durable: bool) -> tuple[str, str, dict[str, object], Callable[..., str]] | None:
    bus = bus_listener(session) is not None
    if not (session.manages or bus or durable):
        return None
    mailbox = ("The mailbox entries sent to you, newest first: new work whole, earlier entries and quiet reports as "
               "a line with the file to read.")
    description = mailbox
    props: dict[str, dict] = {}
    if session.manages:
        props = {"limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 5},
                 "whole": {"type": "boolean", "description": "show the newest `limit` mailbox entries in full"}}
    if durable:
        description = "Take messages after your bookmark, including quiet reports."
        if bus:
            description += " Also take waiting signals and show open events without resolving them."
    elif bus:
        description = ("Take unread bus messages and signals, including quiet reports and briefing signals. "
                       "Also show your open events without resolving them.")
    if session.dispatch.message_mode == "log":
        props = {}
    elif (bus or durable) and session.manages:
        description += (" Also show the newest mailbox entries: new work whole, the rest a line each "
                        "(limit applies to those alone).")
    return "read_messages", description, _schema(props, []), session.read_messages
