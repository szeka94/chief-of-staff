"""Collect private work updates without sending another owner notification."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from functools import partial

import hub
import worklog

from .base import HubBase, Refused, S, _schema, _specs
from .catalog import ToolSpec


def _run(h: HubBase, kind: str, **fields: str) -> str:
    unknown = fields.keys() - {"state", "summary", "next_step", "id", "initiative"}
    if unknown:
        raise Refused("unknown work field")
    state, summary, next_step, key, initiative = (
        fields.get(name, "") for name in ("state", "summary", "next_step", "id", "initiative")
    )
    if not all(isinstance(s, str) for s in (state, summary, next_step, key, initiative)):
        raise Refused("work fields must be text")
    if not h.manager_home or not h.me:
        raise Refused("use a connected session")
    directory = h.directory()
    me = h.whoami(directory)
    live = directory.get(me.id)
    if live is None or live.role != me.role or live.initiative != me.initiative or live.pid != h.pid:
        raise Refused("the live session does not match this role")
    if h.role != hub.MANAGER and initiative and initiative != me.initiative:
        raise Refused("only your own initiative")
    scope = initiative or me.initiative
    try:
        if not state:
            if not h.manages or summary or next_step:
                raise Refused("give a state and summary to report work")
            where = None if h.role == hub.MANAGER and not initiative else scope
            return json.dumps(worklog.recent(h.manager_home, kind, where, key), ensure_ascii=False)
        return worklog.record(
            h.manager_home,
            worklog.Update(
                kind=kind,
                key=key,
                initiative=scope,
                reporter=me.id,
                session=live.session or h.registered_session or f"hub-{h.pid}-{me.id}",
                manager=h.manages,
                state=state,
                summary=summary.strip(),
                next_step=next_step.strip(),
                at=datetime.fromtimestamp(h.now(), timezone.utc).isoformat(timespec="seconds"),
            ),
        )
    except (OSError, sqlite3.Error, ValueError) as exc:
        raise Refused(str(exc)) from None


def specs(session: HubBase) -> dict[str, ToolSpec]:
    """Expose private reporting only to sessions with a terminal identity."""
    if not session.me or session.specialist is not None:
        return {}
    descriptions = {
        "progress": "Record a milestone. For a wait name the responsible party and wake condition in next_step.",
    }
    return _specs(
        (
            kind,
            text
            + " Reuse the returned id on updates. Managers can omit state to list recent jobs or one id's history.",
            _schema(
                {
                    "state": {**S, "enum": list(worklog.STATES[kind])},
                    "summary": S,
                    "next_step": S,
                    "id": S,
                    "initiative": S,
                },
                [] if session.manages else ["state", "summary"],
            ),
            partial(_run, session, kind),
        )
        for kind, text in descriptions.items()
    )
