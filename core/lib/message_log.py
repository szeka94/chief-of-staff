"""Mirror accepted hub messages into an opted-in manager home's bus log."""

from __future__ import annotations

import sys
import zlib
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Protocol
from uuid import uuid4

from bus import listeners
from bus.log import Log


class Identity(Protocol):
    """The stable addressing fields of a hub agent."""

    id: str
    role: str
    initiative: str
    session: str


def listener(agent: Identity | None) -> str | None:
    """Resolve a stable address without substituting a terminal for a session."""
    if agent is None:
        return None
    if agent.role == "manager":
        return listeners.MANAGER
    if agent.role == "initiative-manager":
        return listeners.im(agent.initiative)
    return listeners.agent(agent.session) if listeners.is_valid(f"agent.{agent.session}") else None


def sender_fields(agent: Identity | None, address: str, session: str) -> dict[str, str]:
    """Keep the sender's durable identity and its address at send time."""
    if agent is None:
        return {"id": address, "role": "hub", "initiative": "", "session": ""}
    return {
        "id": agent.id or address,
        "role": agent.role,
        "initiative": agent.initiative,
        "session": session or agent.session,
    }


class ShadowLog:
    """Write without affecting the spool, mailboxes, or their delivery decisions."""

    def __init__(self, home: Path, clock: Callable[[], float]) -> None:
        self._bus = home / ".signals" / "bus"
        self._clock = clock

    @contextmanager
    def _writing(self) -> Iterator[Log | None]:
        try:
            self._bus.stat()
        except FileNotFoundError:
            yield None
            return
        except OSError as exc:
            _report(exc)
            yield None
            return
        try:
            yield Log(self._bus / "log", self._clock)
        except (OSError, ValueError, KeyError, TypeError, OverflowError, EOFError, zlib.error) as exc:
            _report(exc)

    def append(
        self,
        sender: Identity | None,
        receiver: Identity | None,
        msg: Mapping[str, str],
        *,
        copy: Identity | None = None,
        session: str = "",
    ) -> None:
        """Record a send or bounce; a worker without a session has no listener yet."""
        with self._writing() as log:
            if log is not None:
                cc = listener(copy)
                _append(log, sender_fields(sender, msg["from"], session), listener(receiver), msg, cc=cc)

    def mailbox(
        self, path: Path, meta: Mapping[str, str], sender: Identity | None, receiver: Identity | None
    ) -> None:
        """Record a hand-written entry that stays quiet or has no live receiver."""
        with self._writing() as log:
            if log is None:
                return
            inbox = path.parent.name == "inbox"
            initiative = path.parent.parent.name
            address = "manager" if inbox else "initiative-manager"
            origin = sender_fields(sender, address, "")
            if sender is None:
                origin.update(role=address, initiative="" if inbox else initiative)
            to = (
                listener(receiver)
                if receiver is not None
                else listeners.im(initiative)
                if inbox
                else listeners.MANAGER
            )
            body = path.read_text(encoding="utf-8").split("---", 2)[-1].strip()
            _append(log, origin, to, {"kind": meta["kind"], "title": meta["title"], "body": body, "file": str(path)})


def _append(
    log: Log, sender: Mapping[str, str], to: str | None, msg: Mapping[str, str], *, cc: str | None = None
) -> None:
    log.append(message_entry(sender, to, msg, cc=(cc,) if cc else ()))


def message_entry(
    sender: Mapping[str, str],
    to: str | None,
    msg: Mapping[str, str],
    *,
    cc: tuple[str, ...] = (),
) -> dict[str, object]:
    """Build a shared log record for a shadow or durable message."""
    return {
        "type": "message",
        "id": f"msg-{uuid4().hex}",
        "from": sender,
        "to": to,
        "cc": list(cc),
        "kind": msg["kind"],
        "title": msg["title"],
        "body": msg["body"],
        "file": msg.get("file", ""),
        "re": "",
    }


def _report(exc: Exception) -> None:
    # The child uses stdout for MCP; the runtime error must not become a tool reply.
    with suppress(OSError, ValueError):
        sys.stderr.write(f"hub: could not append to the bus message log ({type(exc).__name__})\n")
