"""The usage report as a person reads it: in the shell (`cos usage`) and from the hub's `usage` tool."""

from __future__ import annotations

from usage import prices
from usage.report import TOP, Group, Report, SessionRow

MODELS_SHOWN = 3
HOUR = 60  # minutes
CENT = 0.01


def n(value: int) -> str:
    """A token count, short: 950, 12k, 3.4M, 1.2B."""
    for size, unit in ((1e9, "B"), (1e6, "M"), (1e3, "k")):
        if value >= size:
            return f"{value / size:.1f}{unit}" if value < size * 100 else f"{value / size:.0f}{unit}"
    return str(value)


def money(g: Group) -> str:
    """Its cost and share, and its unpriced tokens."""
    text = f"${g.usd:,.2f} ({g.share:.0%})"
    if g.unpriced_tokens:
        text += f" + {n(g.unpriced_tokens)} tokens price unknown"
    return text


def tokens(g: Group) -> str:
    """Its tokens: input · output · cache write · cache read."""
    t = g.tokens
    write = t["write_5m"] + t["write_1h"] + t["write_unknown"]
    return f"in {n(t['input'])} · out {n(t['output'])} · cache write {n(write)} · cache read {n(t['read'])}"


def models(g: Group) -> str:
    """Its models, the most used first."""
    names = [m.removeprefix("claude-") for m in g.models]
    return ", ".join(names[:MODELS_SHOWN]) + (f" +{len(names) - MODELS_SHOWN}" if len(names) > MODELS_SHOWN else "")


def session(s: SessionRow, *, listed: bool = False) -> str:
    """A session: its name, its cost (listed under a group: its cost there), its length."""
    minutes = s.minutes
    span = f"{minutes // HOUR}h{minutes % HOUR:02d}m" if minutes >= HOUR else f"{minutes}m"
    usd = s.usd_here if listed else s.usd
    extra = f", subagents ${s.subagents_usd:,.2f}" if s.subagents_usd >= CENT and not listed else ""
    cost = f"${usd:,.2f}" + (f" + {n(s.unpriced_tokens)} unpriced" if s.unpriced_tokens else "")
    return f"{s.name} {cost} ({span}, {s.calls} calls{extra})"


def _head(r: Report) -> list[str]:
    scope = f" · {r.initiative}" if r.initiative else ""
    lines = [
        f"Usage, {r.window}{scope}: ${r.total.usd:,.2f} {prices.LABEL} over {r.sessions} sessions, "
        f"{n(r.total.calls)} API calls",
        f"  {n(sum(r.total.tokens.values()))} tokens: {tokens(r.total)}",
        f"  {r.note}; rates: {r.prices_source}",
    ]
    if r.total.unpriced_tokens:
        lines.append(
            f"  price unknown: {n(r.total.unpriced_tokens)} tokens (models without a price, or cache "
            "writes of unlogged duration), left out of every $ and %"
        )
    return lines


def _groups(r: Report, detail: int) -> list[str]:
    lines = []
    for g in r.initiatives:
        lines += ["", f"{g.name}  {money(g)}  · {models(g)}"]
        for role in g.roles:
            lines.append(f"  {role.name:<22} {money(role)} · {role.sessions} sessions · {models(role)}")
            lines.append(f"  {'':<22} {tokens(role)}")
            lines += [f"    {session(s, listed=True)}" for s in role.top[:detail]]
    return lines


def _expensive(r: Report) -> list[str]:
    lines = ["", "By role, every initiative:"]
    lines += [f"  {g.name:<22} {money(g)}" for g in r.roles]
    lines += ["", "Most expensive sessions:"]
    lines += [f"  {s.initiative} · {s.role} · {session(s)}" for s in r.top]
    if r.tickets:
        each = ", ".join(f"{i} ${v:,.2f} on average" for i, v in r.ticket_average.items())
        lines += ["", f"Cost per ticket (loop workers): {each}"]
        lines += [f"  {t.initiative} {t.ticket} ${t.usd:,.2f} ({t.sessions} sessions)" for t in r.tickets[:TOP]]
    lines += ["", f"Outliers ({r.rules}):"]
    lines += [f"  {o.initiative} · {o.role} · {session(o)}: {'; '.join(o.why)}" for o in r.outliers] or ["  none"]
    if r.unattributed:
        lines += ["", f'{r.unattributed} sessions no record places are under "unattributed".']
    if r.no_usage_logged:
        lines += [f"{r.no_usage_logged} pi or codex sessions closed in the window logged no usage: unknown."]
    return lines


def render(r: Report, detail: int = 3) -> str:
    """The report as text; `detail` is how many top sessions each role lists."""
    return "\n".join(_head(r) + _groups(r, detail) + _expensive(r))
