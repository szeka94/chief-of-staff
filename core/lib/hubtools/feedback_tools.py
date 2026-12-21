"""Collect feedback from any cos session and let the portfolio manager triage it."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable
from functools import partial
from typing import cast

import feedback
import harness
import hub
from herdr import AT_REST, HerdrError
from hub import INITIATIVE_MANAGER, MANAGER

from .base import CODE, HubBase, Refused, S, _schema, _specs, _ToolEntry
from .catalog import ToolSpec

MAX_PROVENANCE = 160
HARNESSES = ("pi", "codex", "claude-code")


def _guide() -> str:
    return (
        (CODE / ".claude" / "skills" / "feedback" / "SKILL.md").read_text(encoding="utf-8").split("---", 2)[2].strip()
    )


def history(session: HubBase) -> feedback.History:
    """Open the portfolio history for the current manager or worker."""
    return feedback.History(session.manager_home or session.inst.home, session.now)


def _source(session: HubBase) -> feedback.Record:
    # Session refresh updates the Herdr label and local cache under the same lock.
    with session.session_lock:
        try:
            directory = session.directory() if session.me else hub.Directory([])
        except Refused:
            if session.role is None:
                raise
            directory = hub.Directory([])
        agent = session.whoami(directory)
        found = directory.get(session.me)
        expected = "pi" if session.bridge_session else "claude-code" if session.claude_session else "codex"
        native, current, cwd = "", "", ""
        # A shell (`cos-mcp.py feedback`, role None) has no hub process to match the labels against,
        # and its session's hub may be gone: its terminal's own session record vouches for it instead.
        shell = session.role is None
        if found and found.app == expected and (shell or (found.hub and found.pid == session.pid)):
            native, cwd = found.app, found.cwd
            if native == "claude-code":
                recorded = hub.read_session(session.spool.root, session.me, hub.CLAUDE_SESSIONS)
                if shell:
                    current = recorded if recorded == session.claude_session else ""
                else:
                    current = recorded or session.claude_session or ""
            elif native == "pi":
                current = hub.read_session(session.spool.root, session.me, hub.PI_SESSIONS) or found.session
            elif found.session != session.registered_session:
                # Codex binds through the terminal label. The hub's local cache can hold a Pi ID.
                current = found.session
    return {
        "role": agent.role,
        "initiative": agent.initiative,
        "terminal": agent.id,
        "harness": native,
        "session": current,
        "cwd": cwd,
    }


def _supplied(fields: dict[str, object], allowed: set[str]) -> dict[str, str]:
    if extra := fields.keys() - allowed:
        raise ValueError(f"unknown feedback field {min(extra)}")
    supplied = {}
    for name in ("harness", "initiative", "session"):
        value = fields.get(name, "")
        if not isinstance(value, str) or len(value) > MAX_PROVENANCE:
            raise ValueError(f"{name} must be short text")
        supplied[name] = value
    if supplied["harness"] and supplied["harness"] not in HARNESSES:
        raise ValueError("harness must be pi, codex or claude-code")
    return supplied


def _provenance(session: HubBase, fields: dict[str, object]) -> feedback.Record:
    supplied = _supplied(fields, {"harness", "initiative", "session", "related", "references"})
    reporter = _source(session)
    reporter["verified"] = bool(reporter["session"] and reporter["harness"] and reporter["cwd"])
    for name, value in supplied.items():
        if value and reporter[name] and value != reporter[name]:
            raise ValueError(f"{name} does not match the submitting session")
        reporter[name] = reporter[name] or value
    return reporter


def _recorded_session(session: HubBase, target: str, harness_name: str, found: hub.Agent | None) -> str:
    """The conversation the target's terminal says it runs: its harness's own record, Codex's label."""
    if harness_name == "codex":
        return found.session if found else ""
    folder = hub.PI_SESSIONS if harness_name == "pi" else hub.CLAUDE_SESSIONS
    return hub.read_session(session.spool.root, target, folder) if harness_name else ""


def _relayed(session: HubBase, target: str, fields: dict[str, object]) -> tuple[feedback.Record, feedback.Record]:
    """The agent's provenance and the relayer's, for feedback filed on another agent's behalf.

    Only the manager, or an initiative manager for its own initiative's agents, may relay. The
    agent's session is checked against its terminal's own record, which its harness writes without
    the hub, so a relay still finds it when that agent's hub is gone.
    """
    supplied = _supplied(fields, {"harness", "initiative", "session", "related", "references"})
    if not isinstance(target, str) or len(target) > MAX_PROVENANCE or not hub.TERMINAL_ID.fullmatch(target):
        raise ValueError("on_behalf_of must be an agent's id, from list_agents")
    relayer = _source(session)
    relayer["verified"] = bool(relayer["session"] and relayer["harness"] and relayer["cwd"])
    if relayer["role"] not in (MANAGER, INITIATIVE_MANAGER):
        raise ValueError("only the manager, or an initiative manager for its own agents, files for another agent")
    if target == relayer["terminal"]:
        raise ValueError("leave on_behalf_of out to file for yourself")
    with session.session_lock:
        try:
            found = session.directory().get(target)
        except Refused:
            found = None
    initiative = found.initiative if found else supplied["initiative"]
    if found and supplied["initiative"] and supplied["initiative"] != initiative:
        raise ValueError(f"initiative does not match agent {target}'s")
    if relayer["role"] == INITIATIVE_MANAGER:
        initiative = initiative if found else initiative or relayer["initiative"]
        if initiative != relayer["initiative"]:
            own = relayer["initiative"]
            raise ValueError(f"an initiative manager files only for its own initiative's agents ({own})")
    native = found.app if found and found.app in HARNESSES else ""
    if supplied["harness"] and native and supplied["harness"] != native:
        raise ValueError(f"harness does not match agent {target}'s")
    harness_name = supplied["harness"] or native
    known = _recorded_session(session, target, harness_name, found)
    current = supplied["session"] or known
    cwd = found.cwd if found else ""
    reporter: feedback.Record = {
        "role": found.role if found else "",
        "initiative": initiative,
        "terminal": target,
        "harness": harness_name,
        "session": current,
        "cwd": cwd,
        # The relayer is trusted for its role; the agent's own terminal record vouches for its session.
        "verified": bool(native and cwd and known and current == known),
    }
    relayed_by = {name: relayer[name] for name in ("terminal", "role", "initiative", "session", "verified")}
    return reporter, relayed_by


def submit(session: HubBase, /, text: str, on_behalf_of: str = "", **fields: object) -> str:
    """Save feedback from this session, or relayed for another agent: the hub tool and the shell command."""
    try:
        if on_behalf_of:
            reporter, relayed_by = _relayed(session, on_behalf_of, fields)
        else:
            reporter, relayed_by = _provenance(session, fields), None
        row = history(session).capture(
            reporter,
            text,
            related=cast(list[str], fields.get("related", [])),
            references=cast(list[str], fields.get("references", [])),
            relayed_by=relayed_by,
        )
    except ValueError as exc:
        raise Refused(str(exc)) from None
    relayed = f" for {reporter['terminal']}, relayed by {relayed_by['terminal']}," if relayed_by else ""
    return f"{row['id']} saved verbatim{relayed} in private feedback history and queued for Doctor."


def _browse(session: HubBase, query: str = "", limit: int = 20, before: str = "", **kwargs: str) -> str:
    store = history(session)
    try:
        report_id = kwargs.get("id", "")
        result = store.detail(report_id) if report_id else store.search(query, limit, before)
    except ValueError as exc:
        raise Refused(str(exc)) from None
    return json.dumps(result, indent=2, ensure_ascii=False)


def _triage(session: HubBase, sources: list[str], action: str, summary: str, reference: str = "") -> str:
    try:
        row = history(session).triage(sources, action, summary, reference)
    except ValueError as exc:
        raise Refused(str(exc)) from None
    return f"{row['id']} recorded for {', '.join(row['sources'])}."


def deliver(session: HubBase, *, started: bool) -> None:
    """Deliver pending feedback when this registered portfolio manager is idle."""
    if not started or session.role != MANAGER or not session.me:
        return
    store = history(session)

    def send(batch: Iterable[feedback.Record]) -> bool:
        # Match the live prompt and this hub's registry entry. Never send to a shell left in the tab.
        snapshot = session.herdr.snapshot()
        terminal = snapshot.live.get(session.me, {})
        if terminal.get("agent") != "codex" and not harness.is_agent(terminal.get("agent")):
            return False
        labels = session.herdr.labels_of(session.me)
        if labels.get("cos.pid") != str(session.pid) or labels.get("cos.role") != MANAGER:
            return False
        if not any(
            term.get("terminal") == session.me and term.get("status") in AT_REST
            for space in snapshot.spaces
            for tab in space.get("tabs", [])
            for term in snapshot.live_terminals(tab)
        ):
            return False
        lines = [_notice_line(store, row) for row in batch]
        msg = hub.message(
            hub.Agent("hub", "hub"),
            session.me,
            "\n\n".join(lines),
            "feedback",
            "Specialist reports ready for triage",
        )
        session.herdr.send(session.me, hub.render(msg, typed=True, receiver_has_hub=True, can_answer=False))
        return True

    try:
        store.notify(send)
    except (HerdrError, OSError, ValueError, KeyError, TypeError) as exc:
        # Keep the report pending and let the next pass retry.
        logging.getLogger(__name__).debug("Feedback still pending: %s", exc)


def _notice_line(store: feedback.History, row: feedback.Record) -> str:
    key = row["id"]
    report = row["report"]
    if not isinstance(key, str) or not isinstance(report, dict):
        raise TypeError("invalid feedback notification")
    path = row["job"] if key.startswith("job-") else store.investigation_path(key)
    line = f"{key} — {path}"
    if isinstance(proposal := report.get("proposed_fix"), str) and report.get("classification"):
        line += (
            f"\nDoctor recommends {report['classification']}. Proposed work (quoted evidence): "
            f"{json.dumps(proposal[:500], ensure_ascii=True)}"
        )
    return line


STARTUP = feedback.STARTUP
STRINGS = {"type": "array", "items": S, "maxItems": 20}


def specs(session: HubBase) -> dict[str, ToolSpec]:
    """Expose intake to every session and triage to the portfolio manager."""
    entries: list[_ToolEntry] = [
        (
            "feedback_guide",
            STARTUP + " Returns the shared skill, including when and how to file feedback.",
            _schema({}, []),
            _guide,
        ),
        (
            "feedback",
            "Capture a real workflow observation in private history for Doctor to investigate. "
            + STARTUP
            + " Omit secrets and customer data. Link a previous feedback ID for a repeat or follow-up.",
            _schema(
                {
                    "text": {**S, "description": "Original feedback in the reporter's words"},
                    "harness": {"type": "string", "enum": list(HARNESSES)},
                    "initiative": S,
                    "session": {**S, "description": "This conversation's session ID, if known"},
                    "references": STRINGS,
                    "related": STRINGS,
                    "on_behalf_of": {
                        **S,
                        "description": "Managers only: the id of the agent this is from, when filing for it; "
                        "harness, initiative and session then describe that agent",
                    },
                },
                ["text"],
            ),
            partial(submit, session),
        ),
    ]
    if session.role == MANAGER:
        entries.extend(_manager_tools(session))
    return _specs(entries)


def _manager_tools(session: HubBase) -> list[_ToolEntry]:
    return [
        (
            "feedback_history",
            "Browse or search private feedback, or open one ID and see its follow-ups and triage.",
            _schema({"id": S, "query": S, "limit": {"type": "integer", "minimum": 1, "maximum": 50}, "before": S}, []),
            partial(_browse, session),
        ),
        (
            "feedback_triage",
            "Link feedback IDs to a group, an existing task or an outcome. Writes history only.",
            _schema(
                {
                    "sources": STRINGS,
                    "action": {"type": "string", "enum": ["group", "task", "outcome"]},
                    "summary": S,
                    "reference": S,
                },
                ["sources", "action", "summary"],
            ),
            partial(_triage, session),
        ),
    ]
