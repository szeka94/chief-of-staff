"""Classify the made-up shop events without sending any text to a model."""

from __future__ import annotations

import json
from pathlib import Path

from bus.event import Event
from bus.tree import Drop, Keep, Lookup, Model, ModelAnswer, Pick, Raise, Route, Rule, RuleInput


def decide(event: Event) -> ModelAnswer:
    """Use a local table in place of a model service."""
    path = Path(__file__).parents[2] / "feed/decisions.json"
    answers = json.loads(path.read_text(encoding="utf-8"))
    choice, score = answers.get(event.facts.get("topic"), ("", 0))
    return ModelAnswer(choice, score)


def initiative(rule: RuleInput) -> str:
    """Choose the initiative named by the source's facts."""
    return str(rule.facts.get("initiative", ""))


OWNERS = Route(("im.shop", "manager"))
SHOP = Pick(
    "shop_kind",
    lambda rule: rule.kind,
    {
        "order": OWNERS,
        "loop_waiting": OWNERS,
        "loop_back": OWNERS,
        "note": Keep(),
        "approval": Raise("decision"),
        "statement": Lookup("in_books", "in_books", {"yes": Drop("already in books"), "no": OWNERS}),
        "shop_mail": Model("mail_topic", decide, 0.85, {"stock": OWNERS}),
        "stock_notice": Route(("im.shop", "manager"), fyi=("im.blog",)),
    },
)
ROOT = Rule(
    "service_notice",
    lambda rule: rule.kind in {"scheduled_review", "source_down", "source_up", "source_unapproved"},
    Route(("manager",)),
    Pick("initiative", initiative, {"shop": SHOP, "blog": Route(("im.blog", "manager"))}),
)
