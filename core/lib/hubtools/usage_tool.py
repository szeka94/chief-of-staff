"""Register `usage`: who spent what, per initiative and agent role, and what is expensive."""

from __future__ import annotations

import json
from dataclasses import asdict
from functools import partial

import paths
from herdr import HerdrError
from hub import INITIATIVE_MANAGER
from usage import report, service, text

from .base import HubBase, Refused, S, _schema, _specs
from .catalog import ToolSpec

DESCRIPTION = (
    "Tokens and API-equivalent cost by initiative, then by agent role (manager, initiative manager, "
    "ticket worker, ad-hoc agent, specialist, subagent, background), from the agents' own logs: input, "
    "output, cache write and cache read tokens, the models, the cost and its share of the total, and "
    "the top sessions (tab, ticket or job, length). Then what is expensive: the biggest sessions, cost "
    "per ticket for loop workers, and outliers by the rule it states. The cost is what the tokens would "
    "cost at the Claude API's list prices, not a bill: the owner is on a subscription. A model without "
    'a price shows its tokens and "price unknown". The manager sees every initiative; an initiative '
    "manager its own."
)


def usage(session: HubBase, window: str = "7d", since: str = "", initiative: str = "", output: str = "text") -> str:
    """The report, scoped to what this session may see."""
    if session.role == INITIATIVE_MANAGER:
        own = session.inst.initiative
        if initiative and initiative != own:
            raise Refused(f"an initiative manager sees {own}'s usage only")
        initiative = own
    if session.manager_home is None:
        raise Refused("this session has no manager home")
    try:
        labeled = session.herdr.labeled() if session.herdr.available() else {}
    except HerdrError:
        labeled = {}
    try:
        data = service.collect(
            session.manager_home, paths.machine()[0], session.now(), service.Ask(window, since, initiative), labeled
        )
    except ValueError as exc:
        raise Refused(str(exc)) from None
    except OSError as exc:
        raise Refused(f"the usage index can't be read or written: {exc}") from None
    return json.dumps(asdict(data), ensure_ascii=False) if output == "json" else text.render(data)


def specs(session: HubBase) -> dict[str, ToolSpec]:
    """Offer `usage` to the manager and the initiative managers."""
    if not session.manages:
        return {}
    schema = _schema(
        {
            "window": {**S, "enum": list(report.WINDOWS), "default": "7d", "description": "today, 7d (default) or 30d"},
            "since": {**S, "description": "instead of window: from this date, local time (2026-12-01)"},
            "initiative": {**S, "description": "only this initiative's (an initiative manager: its own, always)"},
            "output": {**S, "enum": ["text", "json"], "default": "text", "description": "json: the numbers as data"},
        },
        [],
    )
    return _specs([("usage", DESCRIPTION, schema, partial(usage, session))])
