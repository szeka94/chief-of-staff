"""Expose the opted-in bus queue and claim tools to a hub session."""

from __future__ import annotations

import hashlib
import logging
import re
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from functools import partial
from importlib import import_module
from pathlib import Path
from threading import Event
from typing import Protocol, cast

import paths
from bus import bookmarks, claims, waiting
from bus.connector import Connector, ConnectorHooks, claim_lock, drain_attention, render_message
from bus.levels import BusSettings
from bus.listeners import MANAGER, OWNER, SessionIdentity, session_listener
from bus.log import Log
from specialists import registry

from .catalog import ToolSpec
from .specialist_role import Identity

_Record = Mapping[str, object]
_OUTCOMES = ("handled", "delegated", "passed")
_IM_ROLE = "initiative-manager"


class _Instance(Protocol):
    home: Path
    kind: str
    initiative: str
    signals: BusSettings | None


class _Session(Protocol):
    manager_home: Path | None
    session_home: str | None
    specialist: Identity | None
    role: str | None
    initiative: str
    opened_by: str
    channel: bool
    pid: int
    me: str
    poll: float
    now: Callable[[], float]
    notify: Callable[[str, dict[str, str]], None]

    @property
    def durable_messages(self) -> bool: ...

    @property
    def inst(self) -> _Instance: ...

    @property
    def herdr(self) -> object: ...

    @property
    def spool(self) -> object: ...


class _Resolver(_Session, Protocol):
    def resolve(self, event: str, outcome: str, note: str = "") -> str: ...


def _refused(text: str) -> Exception:
    return cast(Callable[[str], Exception], import_module("hubtools.base").Refused)(text)


def _manager_home(session: _Session) -> Path:
    if session.manager_home is None:
        raise _refused("there is no manager home for the signals bus")
    return session.manager_home


def _bus_dir(session: _Session) -> Path:
    return _manager_home(session) / ".signals" / "bus"


def bus_settings(session: _Session) -> BusSettings | None:
    """Return the install's settings only when it uses the bus engine."""
    settings = session.inst.signals
    return settings if settings is not None and settings.engine == "bus" else None


def listener_of(session: _Session) -> str | None:
    """Use the session identity, not a terminal id or a worker's manager home."""
    inst = session.inst
    own_role = MANAGER if inst.kind == "manager" else _IM_ROLE
    identity = session.specialist
    same_home = not session.session_home or Path(session.session_home).resolve() == inst.home.resolve()
    return session_listener(
        SessionIdentity(
            role=session.role,
            initiative=session.initiative if identity else inst.initiative,
            specialist_name=identity.name if identity else "",
            job=identity.job if identity else "",
            opened_by=session.opened_by,
            own_home=same_home and (identity is not None or session.role == own_role),
        ),
        known=set(registry.listeners(session.manager_home, user_home=paths.machine()[1]))
        if identity is not None and session.manager_home is not None and same_home and not session.opened_by
        else None,
    )


def bus_listener(session: _Session) -> str | None:
    """Find an eligible listener without probing identity in a classic session."""
    return listener_of(session) if bus_settings(session) is not None else None


def bus_instructions(session: _Session, *, mailbox: bool = True) -> str:
    """Tell an eligible session how the bus delivers work."""
    if bus_listener(session) is None:
        return ""
    delivery = (
        "The signals bus delivers through this hub. " if session.channel else "The signals bus queues your work. "
    )
    records = "waiting work and mailbox entries" if mailbox else "waiting work"
    return (
        f" {delivery}Use read_messages for {records}, and resolve for owned events. "
        "signals lists your sources' health and what waits without taking it; signals(flush) takes it. "
        "Do not start or re-arm signals.py --wait."
    )


def _attention_key(ident: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", ident.lower()).strip("-")[:47].rstrip("-") or "event"
    digest = hashlib.sha1(ident.encode(), usedforsecurity=False).hexdigest()[:8]
    return f"bus-{slug}-{digest}"


def _raiser(home: Path, event: _Record) -> dict[str, str]:
    ident = str(event["id"])
    facts = cast("Mapping[str, object]", event["facts"])
    scope = facts.get("initiative")
    initiative = scope if isinstance(scope, str) and scope in import_module("hub").known(home) else ""
    role = _IM_ROLE if initiative in import_module("instance").initiative_managers(home) else MANAGER
    return {"initiative": initiative, "role": role, "raised_by_desc": f"signals bus ({ident})", "source": ident}


def _attention_fields(delivery: _Record, event: _Record) -> dict[str, str]:
    ident, text, action = str(event["id"]), str(event["text"]), str(event["action"])
    notes = cast("list[str]", delivery["notes"])
    title = " ".join(f"{event['kind']}: {text}".split())[:120]
    body = [
        f"Event: {ident}",
        f"Source: {event['source']}",
        f"Level: {delivery['level']}",
        text,
        f"Action: {action}",
        *(f"- {note}" for note in notes),
    ]
    return {
        "key": _attention_key(ident),
        "kind": str(delivery.get("attention_kind", "decision")),
        "title": title,
        "about": text if text.strip() else str(event["kind"]),
        "decide": action.strip() or (notes[-1] if notes else "Decide what to do about this event."),
        "body": "\n\n".join(body),
    }


def _raise_bus_attention(session: _Session, delivery: _Record, event: _Record) -> None:
    home = _manager_home(session)
    att = import_module("attention")
    queue = att.queue_dir(home)
    # Attention's timestamps are naive local times, including when it computes an item's age.
    now = datetime.fromtimestamp(session.now(), timezone.utc).astimezone().replace(tzinfo=None)
    item, _ = att.raise_item(queue, _attention_fields(delivery, event), _raiser(home, event), now=now)
    import_module("dispatch").run(home, queue, item, session.herdr, session.spool)


def _resolution_text(
    session: _Session, resolution: _Record, records: list[dict[str, object]], log: Log, *, through: int
) -> str:
    event, outcome, note = resolution["event_id"], resolution["outcome"], resolution["note"]
    if outcome == "handled":
        return f"resolved {event} as handled: {note}"
    if outcome == "delegated":
        return f"marked {event} as delegated (you remain owner): {note}"
    next_owner = resolution["next_owner"]
    if next_owner != OWNER:
        return f"passed {event} to {next_owner}: {note}"
    home = _manager_home(session)
    record = next(row for row in reversed(records) if row["type"] == "event" and row["id"] == event)
    drain_attention(log, _bus_dir(session) / "bookmarks", partial(_raise_bus_attention, session), through=through)
    att = import_module("attention")
    item = att.item_id(att.scope_of(_raiser(home, record)), _attention_key(str(event)))
    return f"passed {event} to owner: raised Attention item {item}"


def _open_signals(records: list[dict[str, object]], listener: str, queue: waiting.Waiting) -> list[str]:
    shown = {row["event_id"] for row in queue.signals if row["role"] == "owner"}
    events = {row["id"]: row for row in records if row["type"] == "event"}
    lines = []
    for ident, claim in claims.state(records).items():
        if claim.owner == listener and ident not in shown:
            delivery = {
                "event_id": ident,
                "role": "owner",
                "level": claim.level,
                "notes": claim.notes,
                "unsure": claim.unsure,
                "dead_letter": claim.dead_letter,
            }
            lines.append(waiting.render_signal(delivery, events.get(ident)))
    return ["## Open events\n" + "\n".join(lines)] if lines else []


class BusTools:
    """Read unread work and act on the claims owned by this session."""

    def resolve(self: _Session, event: str, outcome: str, note: str = "") -> str:
        """Commit a resolution only if this listener is still the owner."""
        settings, listener = bus_settings(self), bus_listener(self)
        if settings is None or listener is None:
            raise _refused("this session has no signals bus listener")
        if not all(isinstance(value, str) for value in (event, outcome, note)):
            raise _refused("event, outcome and note must be strings")
        folder = _bus_dir(self)
        log = Log(folder / "log", self.now)
        with claim_lock(folder):
            records = log.read()
            action = claims.ResolveAction(listener, outcome, note, self.now())
            try:
                updates = claims.resolve(claims.state(records), event, action, settings=settings)
            except ValueError as exc:
                raise _refused(str(exc)) from None
            seq = log.append(updates[0])
            for entry in updates[1:]:
                seq = log.append(entry)
        return _resolution_text(self, updates[0], records, log, through=seq)

    def bus_read_messages(self: _Session) -> list[str]:
        """Take all unread bus messages and signals, keeping claims independent of cursors."""
        listener = bus_listener(self)
        if listener is None:
            return []
        folder = _bus_dir(self)
        log = Log(folder / "log", self.now)
        with claim_lock(folder):
            marks = folder / "bookmarks"
            settings = bus_settings(self)
            take = _take_signals if self.durable_messages else waiting.take
            queue = take(log, marks, listener, now=self.now(), settings=settings)
            records = log.read()
        return [
            *(render_message(row) for row in queue.messages if not self.durable_messages),
            *(waiting.render_signal(row, queue.events.get(str(row["event_id"]))) for row in queue.signals),
            *_open_signals(records, listener, queue),
        ]

    def start_bus_connector(
        self: _Session, stop: Event, typed: Callable[[str, dict[str, str]], None] | None = None,
        ready: Callable[[], bool] | None = None,
    ) -> None:
        """Run the session's connector in its own thread until the server stops it.

        `ready` says whether the session may take a signal batch yet (not during its startup turn).
        """
        connector = make_bus_connector(
            self, typed or self.notify, durable=self.durable_messages, typed=typed is not None, ready=ready
        )
        if connector is None:
            return
        try:
            while not stop.is_set():
                try:
                    connector.pass_once()
                except PromptBusyError:
                    pass  # The bookmark stays put until the prompt accepts the batch.
                except Exception:  # Leave a failed delivery for the next pass.
                    logging.getLogger(__name__).exception("cos-mcp: signals bus delivery")
                if stop.wait(self.poll):
                    break
        finally:
            connector.close()


class PromptBusyError(Exception):
    """The terminal cannot accept a batch yet."""


def make_bus_connector(
    session: _Session, push: Callable[[str, dict[str, str]], None], *, durable: bool, typed: bool = False,
    ready: Callable[[], bool] | None = None,
) -> Connector | None:
    """Build the same connector for a session regardless of its wire transport."""
    settings, listener = bus_settings(session), bus_listener(session)
    if settings is None or listener is None or not (session.channel or typed):
        return None
    mode = "typed" if typed else "channel"
    hooks = ConnectorHooks(push, partial(_raise_bus_attention, session), session.pid, session.me, mode)
    connector_type = _SignalsConnector if durable else _HubConnector
    connector = connector_type(_bus_dir(session), listener, clock=session.now, settings=settings, hooks=hooks)
    connector.ready = ready
    return connector


class _HubConnector(Connector):
    """Hold a signal batch while `ready` says no; the heartbeat, messages and Attention drain go on."""

    ready: Callable[[], bool] | None = None

    def _push_signals(self, view: waiting.Waiting, hooks: ConnectorHooks) -> None:
        if view.pushable_signals and self.ready is not None and not self.ready():
            return  # the bookmark stays put: the batch goes in on a later pass
        super()._push_signals(view, hooks)


class _SignalsConnector(_HubConnector):
    def _push_messages(self, _view: waiting.Waiting, _hooks: ConnectorHooks) -> None:
        return  # The spool is the sole delivery path for durable messages.

    def _push_signals(self, view: waiting.Waiting, hooks: ConnectorHooks) -> None:
        if not view.pushable_messages:
            super()._push_signals(view, hooks)


def _take_signals(log: Log, marks: Path, listener: str, *, now: float, settings: BusSettings | None) -> waiting.Waiting:
    bookmarks.ensure(marks, listener, log.tail_seq())
    with bookmarks.lock(marks, listener):
        view = waiting.waiting(log, marks, listener, now=now, settings=settings)
        bookmarks.advance(marks, listener, "signals", seq=view.signals_seq, clear_held=True)
        return view


def specs(session: _Resolver) -> dict[str, ToolSpec]:
    """Offer resolve only to sessions that can own bus events."""
    if bus_listener(session) is None:
        return {}
    return {
        "resolve": {
            "name": "resolve",
            "description": (
                "Resolve an owned signal event from the bus: handled (done), delegated (handed to a worker while "
                "you stay the owner), or passed (escalate to the next owner in the chain, or Attention at the end)."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "event": {
                        "type": "string",
                        "description": "Event id shown in the signal line (e.g. orders:ord_99).",
                    },
                    "outcome": {
                        "type": "string",
                        "enum": list(_OUTCOMES),
                        "description": "How you are resolving this owned event.",
                    },
                    "note": {
                        "type": "string",
                        "description": "One-line summary (required for handled and passed; optional for delegated).",
                    },
                },
                "required": ["event", "outcome"],
                "additionalProperties": False,
            },
            "handler": session.resolve,
        }
    }
