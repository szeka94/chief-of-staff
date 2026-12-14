"""Register the opt-in stop and readiness tools."""

from __future__ import annotations

import sys
from functools import partial

import initiative
import winddown
from herdr import clean_env
from hub import INITIATIVE_MANAGER, MANAGER
from specialists import standing

from .base import COS_PATH, WORDS, HubBase, Refused, S, _schema, cos_cli
from .catalog import ToolSpec


def ready_to_stop(session: HubBase, note: str) -> str:
    """Acknowledge the active request addressed to this initiative manager's terminal."""
    name = session.inst.initiative
    if (
        session.role != INITIATIVE_MANAGER
        or session.inst.kind != "initiative"
        or not session.me
        or not initiative.NAME.fullmatch(name)
    ):
        raise Refused("only the initiative manager addressed by cos stop can acknowledge it")
    if not isinstance(note, str) or not note.strip():
        raise Refused("give a short note about where to pick up")
    try:
        winddown.acknowledge(
            session.spool.root / "winddown" / name,
            winddown.Ready(name, note.strip(), session.now(), session.me),
            session.clock,
        )
    except (OSError, ValueError) as exc:
        raise Refused(str(exc)) from None
    return "Ready to stop. End your turn now."


def _options(*, force: bool, now: bool, timeout: int | None) -> list[str]:
    flags = []
    if force:
        flags.append("--force")
    if now:
        flags.append("--now")
    if timeout is not None:
        flags.extend(["--timeout", str(winddown.positive_timeout(timeout))])
    return flags


def stop(
    session: HubBase,
    initiative_name: str,
    words: list[str] | None = None,
    *,
    force: bool = False,
    now: bool = False,
    timeout: int | None = None,
) -> str:
    """Dispatch the stop out of turn so the hub can keep delivering messages."""
    if session.role != MANAGER or not session.me or session.manager_home is None:
        raise Refused("a detached stop needs the portfolio manager's terminal for the report")
    if not initiative.NAME.fullmatch(initiative_name or ""):
        raise Refused(f"{initiative_name!r} is not an initiative name")
    try:
        selected = standing.load(session.manager_home, initiative_name)
        if selected.problems:
            raise Refused("; ".join(selected.problems))
        parts = list(words or [])
        selected.words(parts)
        cmd = [sys.executable, str(COS_PATH), "stop", initiative_name, *parts, "--report-to", session.me]
        cmd.extend(_options(force=force, now=now, timeout=timeout))
        env = clean_env({"MANAGER_HOME": str(session.manager_home)}, at=session.place)
        env.update(HC_SESSION=session.place.hc_session, COS_HUB_DIR=str(session.spool.root))
        spawn = session.spawn or cos_cli.detach
        spawn(cmd, env, session.spool.root / "winddown" / f"{initiative_name}.log")
    except (OSError, ValueError) as exc:
        raise Refused(str(exc)) from None
    return f"{initiative_name}: stop requested; the hub will send the result here."


def specs(session: HubBase) -> dict[str, ToolSpec]:
    """Expose wind-down only in homes that switched it on, and only to the right roles."""
    home = session.manager_home
    if home is None or not session.manages or not winddown.settings(home / "manager.toml").enabled:
        return {}
    if session.role == INITIATIVE_MANAGER:
        return {
            "ready_to_stop": {
                "name": "ready_to_stop",
                "description": "Acknowledge the active wind-down checklist sent to this terminal. "
                "Call it last, after committing your records, then end your turn.",
                "inputSchema": _schema({"note": S}, ["note"]),
                "handler": partial(ready_to_stop, session),
            }
        }

    def dispatch(
        initiative: str,
        words: list[str] | None = None,
        *,
        force: bool = False,
        now: bool = False,
        timeout: int | None = None,
    ) -> str:
        return stop(session, initiative, words, force=force, now=now, timeout=timeout)

    return {
        "stop": {
            "name": "stop",
            "description": "Stop the selected parts, last first. If their initiative manager is running, send "
            "the wind-down checklist and wait for readiness and quiet. Returns at once; the hub "
            "sends the result here. A timeout stops nothing. Use now to skip the checklist and cleanup.",
            "inputSchema": _schema(
                {
                    "initiative": S,
                    "words": WORDS,
                    "force": {"type": "boolean", "default": False},
                    "now": {"type": "boolean", "default": False},
                    "timeout": {"type": "integer", "minimum": 1},
                },
                ["initiative"],
            ),
            "handler": dispatch,
        }
    }
