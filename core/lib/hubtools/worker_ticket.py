"""Register `ticket`: a Codex worker's one ticket, on a board it can't reach itself."""

from __future__ import annotations

from functools import partial
from pathlib import Path

import hub
import own_ticket
import paths

from .base import HubBase, _schema, _specs
from .catalog import ToolSpec
from .worker_repo import guard, log

HOME = "COS_WORKER_HOME"  # set by codex_worker.py for the hub of a worker opened with a ticket
SAYS = (
    "Your own ticket, the only one you can reach. With nothing given: all of it, with its comments. comment adds "
    "one (plain text). state moves it: in_progress when you start, in_review when its pull request is open, "
    "needs_info when you can't go on (say in a comment what is missing). Both can go in one call."
)


def ticket(h: HubBase, comment: str = "", state: str = "") -> str:
    """Read the worker's ticket, or comment on it and move it."""
    env = paths.machine()[0]
    try:
        return own_ticket.use(Path(env[HOME]), env, h.clock, h.me, comment=comment, state=state)
    except own_ticket.BoardError as exc:
        log(h, "ticket", f"the board said: {exc.said}")  # for the initiative manager: it may hold a key
        raise


def specs(session: HubBase) -> dict[str, ToolSpec]:
    """Offer it to a worker that was opened with a ticket."""
    if session.role != hub.AGENT or not paths.machine()[0].get(HOME):
        return {}
    fields: dict[str, dict[str, object]] = {
        "comment": {"type": "string"},
        "state": {"type": "string", "enum": list(own_ticket.STATES)},
    }
    return _specs([("ticket", SAYS, _schema(dict(fields), []), partial(guard, session, "ticket", ticket))])
