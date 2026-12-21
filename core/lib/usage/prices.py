"""API list prices per model, to show what a session would have cost on the Claude API.

The owner runs on a subscription, so these are an *API-equivalent*, never a bill. One table, dated
and sourced: update the rates, AS_OF and nothing else when Anthropic's pricing page changes. A
model not in it has its tokens shown and its cost "price unknown"; nothing is guessed from a
similar model.

Rates are USD per million tokens, from the "Model pricing" and "Fast mode pricing" tables of the
page in SOURCE. Cache reads are listed per model (their multiplier differs by model); 5-minute and
1-hour cache writes are 1.25x and 2x the base input rate, which the table states per model too.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

SOURCE = "https://platform.claude.com/docs/en/about-claude/pricing"
AS_OF = "2026-12-21"
LABEL = "API-equivalent"
NOTE = f"{LABEL} at list prices ({AS_OF}), not a bill: the owner's plan is a subscription"
LONG_PROMPT = 100_000  # Claude Haiku 5.5's higher tier starts above this many prompt tokens
US_GEO = 1.1  # inference_geo "us" on Claude 4.6 and later


@dataclass(frozen=True)
class Rate:
    """USD per million tokens of each kind."""

    input: float
    write_5m: float
    write_1h: float
    read: float
    output: float


@dataclass(frozen=True)
class Price:
    """A model's rates, with its fast-mode and long-prompt rates where it has them."""

    standard: Rate
    fast: Rate | None = None
    long: Rate | None = None  # above LONG_PROMPT prompt tokens
    geo: bool = True  # the US-inference multiplier applies (Claude 4.6 and later)


def _r(base: float, read: float, output: float) -> Rate:
    return Rate(base, base * 1.25, base * 2, read, output)


def _fast(base: float, read_multiplier: float, output: float) -> Rate:
    return Rate(base, base * 1.25, base * 2, base * read_multiplier, output)


TABLE: dict[str, Price] = {
    "claude-fable-5-2": Price(_r(8, 0.20, 40), fast=_fast(16, 0.025, 80)),
    "claude-mythos-5-2": Price(_r(8, 0.20, 40), fast=_fast(16, 0.025, 80)),
    "claude-fable-5-1": Price(_r(10, 0.25, 50)),
    "claude-mythos-5-1": Price(_r(10, 0.25, 50)),
    "claude-fable-5": Price(_r(10, 1, 50)),
    "claude-mythos-5": Price(_r(10, 1, 50)),
    "claude-opus-5-5": Price(_r(4, 0.20, 20), fast=_fast(8, 0.05, 40)),
    "claude-opus-5": Price(_r(5, 0.50, 25), fast=_fast(10, 0.1, 50)),
    "claude-opus-4-8": Price(_r(5, 0.50, 25)),
    "claude-opus-4-7": Price(_r(5, 0.50, 25)),
    "claude-opus-4-6": Price(_r(5, 0.50, 25)),
    "claude-opus-4-5": Price(_r(5, 0.50, 25), geo=False),
    "claude-opus-4-1": Price(_r(15, 1.50, 75), geo=False),
    "claude-opus-4": Price(_r(15, 1.50, 75), geo=False),
    "claude-sonnet-5-5": Price(_r(2, 0.10, 10)),
    "claude-sonnet-5": Price(_r(2, 0.20, 10)),
    "claude-sonnet-4-6": Price(_r(3, 0.30, 15)),
    "claude-sonnet-4-5": Price(_r(3, 0.30, 15), geo=False),
    "claude-sonnet-4": Price(_r(3, 0.30, 15), geo=False),
    "claude-haiku-5-5": Price(_r(0.10, 0.01, 0.50), long=_r(0.50, 0.05, 2.50)),
    "claude-haiku-4-5": Price(_r(1, 0.10, 5), geo=False),
}

_DATED = re.compile(r"-\d{8}$")


def lookup(model: str) -> Price | None:
    """The model's price: its id as the API names it, a dated snapshot (`-20250514`) as its model."""
    return TABLE.get(_DATED.sub("", model.strip()))


@dataclass(frozen=True)
class Tokens:
    """One bucket of usage. Cache writes whose duration the log doesn't say are `write_unknown`."""

    input: int = 0
    output: int = 0
    write_5m: int = 0
    write_1h: int = 0
    write_unknown: int = 0
    read: int = 0

    @property
    def total(self) -> int:
        """Every token, of every kind."""
        return self.input + self.output + self.write_5m + self.write_1h + self.write_unknown + self.read


def cost(model: str, tokens: Tokens, tier: str = "") -> float | None:
    """API-equivalent USD for these tokens, or None when any part has no price.

    `tier` holds the request's modifiers, comma-separated: "fast" (fast mode), "us" (US-only
    inference), "long" (a Claude Haiku 5.5 prompt over LONG_PROMPT tokens). A modifier the model
    has no rate for, or a cache write of unknown duration, makes the cost unknown: no estimate.
    """
    price = lookup(model)
    if price is None or tokens.write_unknown:
        return None
    flags = set(filter(None, tier.split(",")))
    rate = price.standard
    if "fast" in flags:
        if price.fast is None:
            return None
        rate = price.fast
    if "long" in flags:
        if price.long is None:
            return None
        rate = price.long
    usd = (
        tokens.input * rate.input
        + tokens.output * rate.output
        + tokens.write_5m * rate.write_5m
        + tokens.write_1h * rate.write_1h
        + tokens.read * rate.read
    ) / 1_000_000
    if "us" in flags:
        usd *= US_GEO if price.geo else 1.0
    return usd
