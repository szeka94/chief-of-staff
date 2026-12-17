"""The deny rules of an initiative's policy file: add, take out, list. `policy.py deny` runs this."""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from pathlib import Path

import initiative
import policy

ROLES = ("agent", "initiative-manager", "ticket-agent")  # a specialist's come from its class


def listed(home: Path, name: str) -> dict[str, object]:
    """The initiative's own deny rules by role, and those every initiative has."""
    initiative.load(home, name)
    own, every = policy.own_rules(home, name), policy.own_rules(home)
    return {
        "deny": {role: own.get(role, {}).get("deny", []) for role in ROLES if role in own},
        "every initiative": {role: every.get(role, {}).get("deny", []) for role in ROLES if role in every},
    }


def change(
    home: Path, name: str, rules: Mapping[str, Sequence[str]], *, why: str, now: dt.datetime, remove: bool = False
) -> dict[str, object]:
    """Add these deny rules by role, or take them out; no grant opens what a deny rule refuses."""
    if not (rules and all(rules.values()) and why.strip()):
        raise ValueError("deny needs --role, --rule and --why (with none of them it lists the rules)")
    initiative.load(home, name)
    with policy.changing(home, name, now) as (data, entries):
        for role, wanted in rules.items():
            if role == "ticket-agent" and role not in data:
                raise ValueError("ticket agents follow the agent rules here: use --role agent")
            denied = data.setdefault(role, {}).setdefault("deny", [])
            for rule in wanted:
                if remove and rule not in denied:
                    raise ValueError(f"{role} has no deny rule {rule} of its own here (deny {name} lists them)")
                if remove:
                    denied.remove(rule)
                elif rule not in denied:
                    denied.append(rule)
                else:
                    continue
                entries.append(("undeny" if remove else "deny", "manager", f"{role} {rule}", why, ""))
    return listed(home, name)
