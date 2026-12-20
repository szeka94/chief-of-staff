"""Portfolio-only changes to the next turn of a registered Codex initiative manager."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any
from uuid import UUID

import codex_runtime
import flat_toml
import hub
import initiative
from herdr import HerdrError

from .base import HubBase, Refused
from .catalog import ToolSpec

SLUG = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,99}")
EFFORT = re.compile(r"[a-z][a-z0-9_-]{0,31}")


@dataclass(frozen=True)
class Target:
    """The registered terminal and Codex thread that a request may change."""

    terminal: str
    tab: str
    session: str
    cwd: str
    pid: int
    endpoint: Path


@dataclass
class Change:
    """A model selection request with its most recent verified state."""

    target: Target
    model: str
    effort: str
    state: str = "pending"
    detail: str = ""

    def result(self) -> str:
        """Return the request state and exact target for the MCP caller."""
        return json.dumps(
            {
                "state": self.state,
                "terminal": self.target.terminal,
                "session": self.target.session,
                "model": self.model,
                "effort": self.effort,
                "detail": self.detail,
            }
        )


def _authorize(session: HubBase, directory: hub.Directory) -> None:
    caller = directory.get(session.me)
    if (
        session.role != hub.MANAGER
        or caller is None
        or caller.role != hub.MANAGER
        or caller.space != hub.MANAGER_SPACE
        or caller.tab != hub.MANAGER_TAB
        or caller.pid != session.pid
    ):
        raise Refused("only the registered portfolio manager can change Codex models")


def _target(session: HubBase, directory: hub.Directory, name: str) -> Target:
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", name):
        raise Refused("supply one initiative name")
    home = session.manager_home
    if home is None:
        raise Refused("the registered portfolio manager has no installation home")
    ini = initiative.load(home, name)
    part = ini.parts.get(initiative.MANAGER)
    managers = [
        agent
        for agent in directory.agents.values()
        if agent.role == hub.INITIATIVE_MANAGER and agent.initiative == name
    ]
    if len(managers) != 1 or part is None:
        raise Refused("the initiative has no unique running manager")
    agent = managers[0]
    if (
        agent.app != "codex"
        or agent.space != ini.space
        or agent.tab != part.tab
        or not agent.hub
        or not agent.cwd
        or str(part.folder.resolve()) != str(Path(agent.cwd).resolve())
        or not agent.tab_id
        or not hub.pid_alive(agent.pid)
    ):
        raise Refused("the running manager does not match the initiative's registered Codex slot")
    try:
        bound_id = str(UUID(agent.session))
    except ValueError:
        bound_id = ""
    if not bound_id or bound_id != agent.session:
        raise Refused("the running manager has no verified Codex conversation ID")
    policy = home / "manager.toml"
    settings = flat_toml.loads(policy.read_text(encoding="utf-8")) if policy.is_file() else {}
    configured = settings.get("codex_control") or {}
    endpoint = configured.get(name) if isinstance(configured, dict) else None
    if not isinstance(endpoint, str) or not Path(endpoint).is_absolute():
        raise Refused("the fleet has no control socket configured for this manager; use Codex /model in its terminal")
    return Target(agent.id, agent.tab_id, agent.session, str(Path(agent.cwd).resolve()), agent.pid, Path(endpoint))


def _read(client: codex_runtime.Client, target: Target) -> dict[str, Any]:
    thread = client.request("thread/read", {"threadId": target.session, "includeTurns": False}).get("thread")
    if (
        not isinstance(thread, dict)
        or thread.get("id") != target.session
        or thread.get("cwd") != target.cwd
        or thread.get("parentThreadId")
    ):
        raise codex_runtime.ControlError("Codex did not confirm the registered conversation and project")
    return thread


def _supported(client: codex_runtime.Client, model: str, effort: str) -> None:
    cursor = None
    for _ in range(10):
        page = client.request("model/list", {"cursor": cursor, "limit": 100})
        for entry in page.get("data", []):
            if entry.get("model") == model and not entry.get("hidden"):
                if any(option["reasoningEffort"] == effort for option in entry.get("supportedReasoningEfforts", [])):
                    return
                raise Refused("the target Codex account does not support that effort for the requested model")
        cursor = page.get("nextCursor")
        if not cursor:
            break
    raise Refused("the target Codex account did not advertise that model")


def _check_binding(session: HubBase, name: str, target: Target) -> None:
    directory = session.directory()
    _authorize(session, directory)
    if _target(session, directory, name) != target:
        raise Refused("the registered target changed before settings were applied")


def _idle(thread: dict[str, Any], change: Change) -> bool:
    state = (thread.get("status") or {}).get("type")
    if state == "active":
        change.detail = "waiting for the current turn to finish"
        return False
    if state != "idle":
        raise Refused("Codex did not report this conversation positively idle and loaded")
    return True


def _matches(thread: dict[str, Any], change: Change) -> bool:
    return (thread.get("model"), thread.get("reasoningEffort")) == (change.model, change.effort)


def _apply(client: codex_runtime.Client, session: HubBase, name: str, change: Change) -> None:
    thread = _read(client, change.target)
    if not _idle(thread, change):
        return
    if not _matches(thread, change):
        _supported(client, change.model, change.effort)
        _check_binding(session, name, change.target)
        if not _idle(_read(client, change.target), change):
            return
        change.state = "unconfirmed"
        client.request(
            "thread/settings/update",
            {
                "threadId": change.target.session,
                "model": change.model,
                "effort": change.effort,
            },
        )
        if not _matches(_read(client, change.target), change):
            raise codex_runtime.ControlError("Codex did not confirm the requested effective model and effort")
    change.state, change.detail = "applied", "Codex verified the effective settings for subsequent turns"


def _advance(session: HubBase, name: str, change: Change) -> None:
    try:
        _check_binding(session, name, change.target)
        with codex_runtime.connect(change.target.endpoint, clock=session.clock) as client:
            _apply(client, session, name, change)
    except (Refused, codex_runtime.ControlError) as exc:
        change.state = "refused" if change.state == "pending" else change.state
        change.detail = str(exc)
    except (OSError, ValueError, TypeError, KeyError, HerdrError):
        change.state = "refused" if change.state == "pending" else change.state
        change.detail = "the target control operation failed; inspect Codex before retrying"


def _changes(session: HubBase) -> dict[str, Change]:
    """This session's requests by initiative. HubBase keeps them untyped to avoid importing this module."""
    return session.codex_model_changes


def advance_pending(session: HubBase) -> None:
    """Retry active requests from this portfolio session without replaying settled changes."""
    if session.role != hub.MANAGER:
        return
    for name, change in _changes(session).items():
        if change.state == "pending":
            _advance(session, name, change)


def change_model(session: HubBase, initiative: str, model: str = "", effort: str = "") -> str:
    """Submit a next-turn change, or read the latest result when both selection fields are omitted."""
    directory = session.directory()
    _authorize(session, directory)
    changes = _changes(session)
    if not (model or effort):
        return changes[initiative].result() if initiative in changes else '{"state":"none"}'
    if not SLUG.fullmatch(model) or not EFFORT.fullmatch(effort):
        raise Refused("supply an exact model ID and an explicit reasoning effort")
    recent = changes.get(initiative)
    if recent and recent.state == "pending":
        raise Refused("a change for that manager is already pending; check its status")
    target = _target(session, directory, initiative)
    try:
        with codex_runtime.connect(target.endpoint, clock=session.clock) as client:
            _read(client, target)
            _supported(client, model, effort)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        if isinstance(exc, codex_runtime.ControlError):
            raise Refused(str(exc)) from None
        raise Refused("could not verify the target Codex catalog") from None
    change = changes[initiative] = Change(target, model, effort)
    _advance(session, initiative, change)
    return change.result()


def specs(session: HubBase) -> dict[str, ToolSpec]:
    """Expose the runtime model tool to the portfolio manager only."""
    if session.role != hub.MANAGER:
        return {}
    name = "set_codex_model"
    return {
        name: {
            "name": name,
            "handler": partial(change_model, session),
            "description": "Portfolio manager only. Update the exact registered Codex initiative manager "
            "at an idle turn boundary through its configured app-server. No restart. "
            "Omit model and effort to check the latest request.",
            "inputSchema": {
                "type": "object",
                "properties": {key: {"type": "string"} for key in ("initiative", "model", "effort")},
                "required": ["initiative"],
                "additionalProperties": False,
            },
        }
    }
