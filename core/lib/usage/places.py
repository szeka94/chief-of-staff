"""Whose a conversation was: its initiative, its agent's role, and what names it (tab, ticket, job).

Every answer comes from a record, and says which (`basis`); a conversation no record places is
"unattributed", never guessed. In order, the first that knows wins:

    hub          the session ledger every hub appends to (usage/ledger.py), or the live registry
    job          a specialist job's record (`job.json`: its session) -> specialist (class)
    agent record a closed agent's record (`.signals/bus/agents/<session>.json`)
    trace        the debug trace's identity of a session (`cos/trace/sessions/<session>.json`)
    launch       the transcript's own launch: `--agent manager` in the manager's home is the
                 manager; `--agent initiative-manager` in an initiative manager's home is it
    ticket       a folder of the initiative (below) named like a ticket whose prefix is in that
                 initiative's ticket-worker journal (`cai-17` when the journal holds CAI tickets):
                 the loop's run of that ticket, on its worktree -> ticket worker of that ticket
    folder       the hub's own rule for an agent without the hub (hub.Folders): the folder it ran
                 in is the initiative's `folder` or one of its `repos`, or a worktree of one. The
                 initiative is known; its role was not recorded ("unrecorded")

A subagent's conversation is its main conversation's, with the role "subagent".
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
from collections.abc import Callable, Iterable, Mapping
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import cast

PORTFOLIO = "(manager)"  # the manager's own work: no initiative
UNATTRIBUTED = "unattributed"

MANAGER, IM, TICKET, AGENT, SPECIALIST, SUBAGENT, BACKGROUND, UNRECORDED = (
    "manager",
    "initiative manager",
    "ticket worker",
    "ad-hoc agent",
    "specialist",
    "subagent",
    "background",
    "unrecorded",
)
ROLES = (MANAGER, IM, TICKET, AGENT, SPECIALIST, SUBAGENT, BACKGROUND, UNRECORDED)
_HUB_ROLES = {
    "manager": MANAGER,
    "initiative-manager": IM,
    "agent": AGENT,
    "ticket-agent": TICKET,
    "specialist": SPECIALIST,
}
_TICKET = re.compile(r"[A-Za-z][A-Za-z0-9]*-[0-9]+")


@dataclass(frozen=True)
class Place:
    """Whose a conversation was."""

    initiative: str  # an initiative, PORTFOLIO or UNATTRIBUTED
    role: str  # one of ROLES; a specialist's is "specialist (<class>)"
    label: str = ""  # its tab, ticket or job, as a person would name it
    basis: str = ""  # the record that says so


@dataclass
class Records:
    """What the hub and the framework recorded, read once per call."""

    home: Path
    ims: dict[str, Path]  # initiative -> its initiative manager's home
    folders: Callable[[str], str]  # a folder -> the initiative it belongs to, or ""
    ledger: dict[str, dict[str, str]]
    agents: dict[str, dict[str, object]]
    jobs: dict[str, tuple[str, str, str]]  # session -> (initiative, class, job)
    trace: dict[str, dict[str, str]]
    live: dict[str, dict[str, str]]  # session -> its terminal's cos labels
    tickets: dict[str, set[str]]  # initiative -> its journal's ticket ids, lower case


def _initiative(name: str) -> str:
    return name or PORTFOLIO


def _role(raw: str, labels: Mapping[str, str]) -> str:
    role = _HUB_ROLES.get(raw, UNRECORDED)
    if role == SPECIALIST and labels.get("specialist"):
        return f"{SPECIALIST} ({labels['specialist']})"
    return role


def _where(rec: Mapping[str, object]) -> str:
    space, tab = str(rec.get("space") or ""), str(rec.get("tab") or "")
    return f"{space} / {tab}" if space and tab else space or tab


def _ticket(cwd: str, initiative: str, records: Records) -> str:
    prefixes = {t.rsplit("-", 1)[0] for t in records.tickets.get(initiative, set())}
    for part in reversed(Path(cwd).parts):
        if _TICKET.fullmatch(part) and part.rsplit("-", 1)[0].lower() in prefixes:
            return part.upper()
    return ""


def _hub(session: str, cwd: str, records: Records) -> Place | None:
    """The ledger's record, else the live registry's labels.

    The hub records no initiative for an agent outside an initiative's own space: there, as in the
    hub's own directory, its folder says whose it is, and an agent in no initiative's folder is the
    manager's.
    """
    if rec := records.ledger.get(session):
        role, ini, where = rec.get("role", ""), rec.get("initiative", ""), _where(rec)
        found = _role(role, rec)
    elif labels := records.live.get(session):
        role, ini, where = labels.get("cos.role", ""), labels.get("cos.initiative", ""), ""
        found = _role(role, {"specialist": labels.get("cos.specialist", "")})
    else:
        return None
    if role == "manager":
        ini = ""
    elif not ini and cwd:
        ini = records.folders(cwd)
    return Place(_initiative(ini), found, where, "hub")


def _recorded(session: str, cwd: str, records: Records) -> Place | None:
    """What a record of this session says: the hub's, a job's, a closed agent's, the trace's."""
    if (found := _hub(session, cwd, records)) is not None:
        return found
    if job := records.jobs.get(session):
        ini, cls, name = job
        return Place(_initiative(ini), f"{SPECIALIST} ({cls})", name, "job")
    if rec := records.agents.get(session):
        role = _role(str(rec.get("role") or ""), {})
        return Place(_initiative(str(rec.get("initiative") or "")), role, _where(rec), "agent record")
    who = records.trace.get(session)
    return _from_trace(who) if who else None


def _launched(cwd: str, agent: str, records: Records) -> Place | None:
    """A manager's or an initiative manager's launch (`--agent`) in its own home."""
    real = os.path.realpath(cwd) if cwd else ""
    if real and agent == "manager" and real == os.path.realpath(records.home):
        return Place(PORTFOLIO, MANAGER, "", "launch")
    if real and agent == "initiative-manager":
        for name, folder in records.ims.items():
            if real == os.path.realpath(folder):
                return Place(name, IM, "", "launch")
    return None


def place(session: str, cwd: str, agent: str, records: Records) -> Place:
    """Where a main conversation belongs, by the first record that knows (the module's order)."""
    found = _recorded(session, cwd, records) or _launched(cwd, agent, records)
    if found is not None:
        return found
    ini = records.folders(cwd) if cwd else ""
    if not ini:
        return Place(UNATTRIBUTED, UNRECORDED, "", "")
    ticket = _ticket(cwd, ini, records)
    return Place(ini, TICKET, ticket, "ticket") if ticket else Place(ini, UNRECORDED, "", "folder")


def _from_trace(who: Mapping[str, str]) -> Place | None:
    name = who.get("who", "")
    where = who.get("where", "")
    if name == "manager":
        return Place(PORTFOLIO, MANAGER, where, "trace")
    kind, _, ini = name.partition(":")
    if not ini or ini == "?":
        return None
    role = {"im": IM, "agent": AGENT, "ticket-agent": TICKET}.get(kind)
    return Place(ini, role, where, "trace") if role else None


# --- reading the records -------------------------------------------------------------------------


def _json_files(folder: Path, pattern: str) -> Iterable[tuple[Path, dict[str, object]]]:
    if not folder.is_dir():
        return
    for path in folder.glob(pattern):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            yield path, data


def agent_records(home: Path) -> dict[str, dict[str, object]]:
    """The closed agents' records, by session."""
    return {
        str(d.get("session")): d
        for _, d in _json_files(home / ".signals" / "bus" / "agents", "*.json")
        if d.get("session")
    }


def job_records(home: Path) -> dict[str, tuple[str, str, str]]:
    """Each specialist job's session -> (initiative, class, job), from its job.json."""
    found: dict[str, tuple[str, str, str]] = {}
    roots = [("", home / "owner" / "specialists")]
    roots += [(p.name, p / "specialists") for p in sorted((home / "initiatives").glob("*")) if p.is_dir()]
    for ini, root in roots:
        for path, data in _json_files(root, "*/jobs/*/job.json"):
            session = data.get("session")
            conversation = data.get("conversation")
            if not session and isinstance(conversation, dict):
                session = conversation.get("session")
            if isinstance(session, str) and session:
                found[session] = (str(data.get("initiative") or ini), path.parents[2].name, path.parent.name)
    return found


def background_usage(home: Path) -> Iterable[tuple[str, str, str, dict[str, object]]]:
    """Each background job's recorded usage: (initiative, class, job, usage), from its job.json.

    A background run (Doctor's) keeps no transcript (`--no-session-persistence`); its runner keeps
    the token counts Claude Code reported, numbers only.
    """
    roots = [("", home / "owner" / "specialists")]
    roots += [(p.name, p / "specialists") for p in sorted((home / "initiatives").glob("*")) if p.is_dir()]
    for ini, root in roots:
        for path, data in _json_files(root, "*/jobs/*/job.json"):
            if data.get("execution") == "background" and isinstance(data.get("usage"), dict):
                usage = cast("dict[str, object]", data["usage"])
                yield ini, path.parents[2].name, path.parent.name, {**usage, "closed_at": data.get("closed_at")}


def trace_identities(folder: Path) -> dict[str, dict[str, str]]:
    """The debug trace's identity of each session it saw, when the trace is on."""
    return {p.stem: {k: str(v) for k, v in d.items()} for p, d in _json_files(folder, "*.json")}


def ticket_ids(state: Path, initiatives: Iterable[str]) -> dict[str, set[str]]:
    """Each initiative's tickets in its ticket-worker journal (core/bin/ticket_worker.py), lower case."""
    found: dict[str, set[str]] = {}
    for name in initiatives:
        path = state / "cos-ticket-workers" / name / "tickets.db"
        if not path.is_file():
            continue
        try:
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
                found[name] = {str(r[0]).lower() for r in db.execute("SELECT ticket FROM tickets")}
        except sqlite3.Error:
            continue
    return found


def live_sessions(labeled: Mapping[str, Mapping[str, str]]) -> dict[str, dict[str, str]]:
    """The registry's terminals, by the session their label names."""
    return {lab["cos.session"]: dict(lab) for lab in labeled.values() if lab.get("cos.session")}
