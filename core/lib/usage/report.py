"""Who spent what: usage in a window, by initiative and then by agent role, with what is expensive.

Costs are API-equivalent (usage/prices.py): what the same tokens would cost at the Claude API's
list prices, not what the owner pays on a subscription. Tokens whose model has no price are shown
and counted, with "price unknown"; they are left out of every cost and share, never estimated.

What is expensive, by these rules (RUNAWAY_*, SMALL_*):

    runaway      a session that cost more than RUNAWAY_USD, or more than RUNAWAY_TIMES the median
                 working session of its role: one of more than SMALL_CALLS API calls (a role with
                 at least RUNAWAY_PEERS of them), so that many short sessions, a check or a
                 restart, don't make every real one look expensive
    huge context a small task with a big prompt: at most SMALL_CALLS API calls, averaging at least
                 SMALL_PROMPT prompt tokens a call (input, cache reads and cache writes)
"""

from __future__ import annotations

import statistics
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from usage import places, prices, scan

TOP = 5
RUNAWAY_USD = 25.0
RUNAWAY_TIMES = 5.0
RUNAWAY_PEERS = 5
SMALL_CALLS = 20
SMALL_PROMPT = 100_000
RULES = (
    f"runaway: over ${RUNAWAY_USD:.0f}, or over {RUNAWAY_TIMES:.0f}x the median of its role's sessions "
    f"of over {SMALL_CALLS} API calls (roles with {RUNAWAY_PEERS}+ of them); huge context: at most "
    f"{SMALL_CALLS} API calls averaging {SMALL_PROMPT // 1000}k+ prompt tokens"
)
WINDOWS = ("today", "7d", "30d")
KINDS = ("input", "output", "write_5m", "write_1h", "write_unknown", "read")


def window_start(window: str, since: str, now: float) -> tuple[float, str]:
    """The window's first moment (epoch seconds) and how to say it. `since` is a date, local time."""
    if since:
        try:
            day = datetime.strptime(since, "%Y-%m-%d").astimezone()
        except ValueError:
            raise ValueError(f"since is a date like 2026-12-01, not {since!r}") from None
        return day.timestamp(), f"since {since}"
    local = datetime.fromtimestamp(now, timezone.utc).astimezone()
    if window == "today":
        return local.replace(hour=0, minute=0, second=0, microsecond=0).timestamp(), "today"
    days = {"7d": 7, "30d": 30}.get(window)
    if days is None:
        raise ValueError(f"window is today, 7d or 30d, not {window!r}")
    return (local - timedelta(days=days)).timestamp(), f"the last {days} days"


@dataclass
class Spend:
    """Tokens by kind and what they cost; `unpriced` counts tokens without a price."""

    tokens: dict[str, int] = field(default_factory=lambda: dict.fromkeys(KINDS, 0))
    usd: float = 0.0
    unpriced: int = 0
    calls: int = 0
    models: dict[str, int] = field(default_factory=dict)  # model -> tokens

    def add(self, model: str, t: prices.Tokens, usd: float | None, calls: int) -> None:
        """Count a bucket."""
        for kind in KINDS:
            self.tokens[kind] += int(getattr(t, kind))
        self.models[model] = self.models.get(model, 0) + t.total
        self.calls += calls
        if usd is None:
            self.unpriced += t.total
        else:
            self.usd += usd

    def merge(self, other: Spend) -> None:
        """Add another's counts."""
        for kind in KINDS:
            self.tokens[kind] += other.tokens[kind]
        for model, n in other.models.items():
            self.models[model] = self.models.get(model, 0) + n
        self.usd += other.usd
        self.unpriced += other.unpriced
        self.calls += other.calls

    @property
    def total(self) -> int:
        """Every token."""
        return sum(self.tokens.values())


@dataclass
class Session:
    """One conversation's usage in the window: its own, and its subagents' apart."""

    id: str
    harness: str
    place: places.Place
    folder: str = ""
    own: Spend = field(default_factory=Spend)
    subagents: Spend = field(default_factory=Spend)
    first: float = 0.0
    last: float = 0.0
    biggest_prompt: int = 0

    @property
    def usd(self) -> float:
        """Its cost with its subagents'."""
        return self.own.usd + self.subagents.usd

    def seen(self, first: float, last: float) -> None:
        """Widen its span."""
        self.first = min(self.first, first) if self.first else first
        self.last = max(self.last, last)

    def name(self) -> str:
        """How a person tells it apart: its tab, ticket or job, else its folder, and its id."""
        what = self.place.label or (f"folder {self.folder}" if self.folder else "")
        return f"{what} [{self.id[:8]}]" if what else f"[{self.id[:8]}]"


def _buckets(log: scan.Log, start_hour: int) -> Iterable[tuple[str, str, prices.Tokens, int, int]]:
    for key, b in log.buckets.items():
        hour, model, tier = key.split("|", 2)
        if int(hour) >= start_hour:
            yield model, tier, prices.Tokens(b[1], b[2], b[3], b[4], b[5], b[6]), b[0], b[7]


def sessions(logs: Iterable[scan.Log], start: float, where: Callable[[scan.Log], places.Place]) -> dict[str, Session]:
    """Each conversation's usage from `start` on, its subagents' counted under it."""
    start_hour = int(start // 3600)
    logs = list(logs)
    mains = {log.session: log for log in logs if not log.parent}
    found: dict[str, Session] = {}
    for log in logs:
        rows = list(_buckets(log, start_hour))
        if not rows:
            continue
        key = log.parent or log.session or log.path
        host = mains.get(log.parent, log) if log.parent else log
        s = found.get(key)
        if s is None:
            s = found[key] = Session(key, host.harness, where(host), _folder_name(host.cwd or log.cwd))
        spend = s.subagents if log.parent else s.own
        for model, tier, tokens, calls, biggest in rows:
            spend.add(model, tokens, prices.cost(model, tokens, tier), calls)
            s.biggest_prompt = max(s.biggest_prompt, biggest)
        s.seen(max(log.first, start), log.last)
    return found


def _folder_name(cwd: str) -> str:
    return cwd.rstrip("/").rsplit("/", 1)[-1] if cwd else ""


def background_sessions(rows: Iterable[tuple[str, str, str, Mapping[str, object]]], start: float) -> list[Session]:
    """Background jobs' recorded usage (Doctor's) as sessions of the role "background (<class>)"."""
    out = []
    for ini, cls, job, usage in rows:
        closed = scan.epoch(usage.get("closed_at"))
        models = usage.get("models")
        if closed < start or not isinstance(models, dict):
            continue
        where = places.Place(ini or places.PORTFOLIO, f"{places.BACKGROUND} ({cls})", job, "job")
        s = Session(job, scan.CLAUDE, where)
        for model, t in models.items():
            if isinstance(t, dict):
                tokens = prices.Tokens(*(_count(t.get(k)) for k in KINDS))
                s.own.add(str(model), tokens, prices.cost(str(model), tokens), _count(t.get("calls")) or 1)
        s.seen(closed, closed)
        out.append(s)
    return out


def _count(value: object) -> int:
    return value if isinstance(value, int) and value > 0 else 0


# --- the report ----------------------------------------------------------------------------------


@dataclass
class SessionRow:
    """A session as the report shows it; `usd_here` is its cost in the group it is listed under."""

    session: str
    harness: str
    initiative: str
    role: str
    label: str
    basis: str
    folder: str
    name: str
    usd: float
    usd_here: float
    subagents_usd: float
    unpriced_tokens: int
    tokens: int
    calls: int
    minutes: int
    biggest_prompt: int
    why: list[str] = field(default_factory=list)


@dataclass
class Group:
    """An initiative's or a role's spend, with its top sessions and, for an initiative, its roles."""

    name: str
    tokens: dict[str, int]
    usd: float
    share: float
    unpriced_tokens: int
    calls: int
    models: dict[str, int]
    sessions: int = 0
    top: list[SessionRow] = field(default_factory=list)
    roles: list[Group] = field(default_factory=list)


@dataclass
class Ticket:
    """A loop ticket's cost, all its sessions together."""

    initiative: str
    ticket: str
    usd: float
    sessions: int


@dataclass
class Report:
    """The whole answer: the CLI prints it (usage/text.py), the hub tool too, `--json` as data."""

    window: str
    start: float
    initiative: str
    total: Group
    sessions: int
    initiatives: list[Group]
    roles: list[Group]
    top: list[SessionRow]
    tickets: list[Ticket]
    ticket_average: dict[str, float]
    outliers: list[SessionRow]
    unattributed: int
    no_usage_logged: int
    rules: str = RULES
    note: str = prices.NOTE
    prices_source: str = prices.SOURCE
    prices_as_of: str = prices.AS_OF


def _row(s: Session, here: float | None = None, why: list[str] | None = None) -> SessionRow:
    return SessionRow(
        s.id,
        s.harness,
        s.place.initiative,
        s.place.role,
        s.place.label,
        s.place.basis,
        s.folder,
        s.name(),
        round(s.usd, 4),
        round(s.usd if here is None else here, 4),
        round(s.subagents.usd, 4),
        s.own.unpriced + s.subagents.unpriced,
        s.own.total + s.subagents.total,
        s.own.calls + s.subagents.calls,
        round((s.last - s.first) / 60),
        s.biggest_prompt,
        why or [],
    )


def _group(name: str, sp: Spend, total: float, members: int = 0) -> Group:
    models = dict(sorted(sp.models.items(), key=lambda kv: -kv[1]))
    return Group(
        name,
        dict(sp.tokens),
        round(sp.usd, 4),
        round(sp.usd / total, 4) if total else 0.0,
        sp.unpriced,
        sp.calls,
        models,
        members,
    )


def _role_group(role: str, members: list[Session], everyone: list[Session], total: float) -> Group:
    """One role of an initiative; subagents' spend is gathered from every session that had some."""
    sp = Spend()
    if role == places.SUBAGENT:
        members = [m for m in everyone if m.subagents.calls]
        for m in members:
            sp.merge(m.subagents)
        top = [_row(m, m.subagents.usd) for m in sorted(members, key=lambda m: -m.subagents.usd)[:TOP]]
    else:
        for m in members:
            sp.merge(m.own)
        top = [_row(m, m.own.usd) for m in sorted(members, key=lambda m: -m.own.usd)[:TOP]]
    group = _group(role, sp, total, len(members))
    group.top = top
    return group


def _initiatives(rows: list[Session], total: float) -> list[Group]:
    by_ini: dict[str, list[Session]] = {}
    for s in rows:
        by_ini.setdefault(s.place.initiative, []).append(s)
    out = []
    for ini, everyone in by_ini.items():
        roles = {s.place.role for s in everyone} | (
            {places.SUBAGENT} if any(s.subagents.calls for s in everyone) else set()
        )
        groups = [_role_group(r, [s for s in everyone if s.place.role == r], everyone, total) for r in roles]
        groups = sorted((g for g in groups if g.calls), key=lambda g: -g.usd)
        sp = Spend()
        for s in everyone:
            sp.merge(s.own)
            sp.merge(s.subagents)
        group = _group(ini, sp, total, len(everyone))
        group.roles = groups
        out.append(group)
    return sorted(out, key=lambda g: -g.usd)


def _roles(rows: list[Session], total: float) -> list[Group]:
    by_role: dict[str, Spend] = {}
    for s in rows:
        by_role.setdefault(s.place.role, Spend()).merge(s.own)
        if s.subagents.calls:
            by_role.setdefault(places.SUBAGENT, Spend()).merge(s.subagents)
    return sorted((_group(r, sp, total) for r, sp in by_role.items()), key=lambda g: -g.usd)


def _tickets(rows: list[Session]) -> tuple[list[Ticket], dict[str, float]]:
    found: dict[tuple[str, str], list[Session]] = {}
    for s in rows:
        if s.place.role == places.TICKET and s.place.label:
            found.setdefault((s.place.initiative, s.place.label), []).append(s)
    tickets = sorted(
        (Ticket(i, t, round(sum(x.usd for x in ss), 4), len(ss)) for (i, t), ss in found.items()), key=lambda t: -t.usd
    )
    average: dict[str, list[float]] = {}
    for t in tickets:
        average.setdefault(t.initiative, []).append(t.usd)
    return tickets, {i: round(sum(v) / len(v), 4) for i, v in average.items()}


def _outliers(rows: list[Session]) -> list[SessionRow]:
    """Sessions that break a rule of the module's docstring, the costliest first."""
    by_role: dict[str, list[float]] = {}
    for s in rows:
        if s.own.calls > SMALL_CALLS:
            by_role.setdefault(s.place.role, []).append(s.own.usd)
    medians = {r: statistics.median(v) for r, v in by_role.items() if len(v) >= RUNAWAY_PEERS}
    out = []
    for s in rows:
        why = []
        median = medians.get(s.place.role, 0.0)
        if s.usd > RUNAWAY_USD:
            why.append(f"runaway: ${s.usd:.2f} > ${RUNAWAY_USD:.0f}")
        elif median and s.own.usd > RUNAWAY_TIMES * median:
            why.append(f"runaway: {s.own.usd / median:.0f}x its role's median")
        calls = s.own.calls
        prompt = (s.own.total - s.own.tokens["output"]) / calls if calls else 0.0
        if 0 < calls <= SMALL_CALLS and prompt >= SMALL_PROMPT:
            why.append(f"huge context: {calls} calls, {prompt / 1000:.0f}k tokens a prompt")
        if why:
            out.append(_row(s, why=why))
    return sorted(out, key=lambda r: -r.usd)


def build(found: Iterable[Session], window: str, start: float, initiative: str = "", missing: int = 0) -> Report:
    """The report: totals, groups, top sessions, tickets and outliers (see the module's rules)."""
    rows = [s for s in found if not initiative or s.place.initiative == initiative]
    total = Spend()
    for s in rows:
        total.merge(s.own)
        total.merge(s.subagents)
    tickets, average = _tickets(rows)
    return Report(
        window=window,
        start=start,
        initiative=initiative,
        total=_group("total", total, total.usd, len(rows)),
        sessions=len(rows),
        initiatives=_initiatives(rows, total.usd),
        roles=_roles(rows, total.usd),
        top=[_row(s) for s in sorted(rows, key=lambda s: -s.usd)[:TOP]],
        tickets=tickets[: TOP * 2],
        ticket_average=average,
        outliers=_outliers(rows)[: TOP * 2],
        unattributed=sum(1 for s in rows if s.place.initiative == places.UNATTRIBUTED),
        no_usage_logged=missing,
    )
