"""Relay Claude Code permission prompts through Attention."""

from __future__ import annotations

import hmac
import json
import os
import shutil
import sys
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import TextIO

import action_grants
import attention
import hub
import place
from herdr import Herdr, HerdrError
from hub import MANAGER

from .base import HubBase

PERMISSION_REQUEST = "notifications/claude/channel/permission_request"


class Relay(HubBase):
    """Relay prompts and keep the corresponding Attention items in sync."""

    # --- Claude Code's permission prompts, relayed into Attention ------------------------------
    #
    # Claude Code sends a session's channel each permission request (notifications/claude/channel/
    # permission_request). The hub raises it as an item; the owner's click in the panel leaves a
    # verdict in the spool, which this hub, and only this one, sends back. Claude Code doesn't say
    # when the prompt was answered in the terminal instead, so the hub watches its terminal in
    # Herdr: blocked on the prompt, then not, means it was; the item goes. When the session ends,
    # its items go too. core/lib/attention.py has the rest ("Claude Code's permission prompts").

    CLEAR_PASSES = 2            # passes in a row not blocked, after it was: answered in the terminal

    def permission_request(self, params: dict) -> str:
        """Raise the item for one request that a relay rule matches; its id ("" for one that none
        matches: its prompt stays in the terminal only)."""
        if not attention.relay_match(self.relay, str(params.get("tool_name") or ""),
                                     str(params.get("input_preview") or "")):
            return ""
        me = self.me_or_role()
        raiser = {"raised_by": me.id, "raised_by_desc": me.describe(), "role": me.role,
                  "initiative": "" if me.role == MANAGER else me.initiative, "folder": os.getcwd(),
                  "session": os.environ.get("CLAUDE_CODE_SESSION_ID", ""), "hub_home": str(self.inst.home),
                  "opened_by": me.opened_by}
        id, _ = attention.raise_relay(attention.queue_dir(self.manager_home), params, raiser, self.pid)
        self.prompts[params["request_id"]] = {"id": id, "blocked": False, "clear": 0}
        return id

    def relay_pass(self) -> None:
        """Send the owner's verdicts; drop the items of prompts answered in the terminal, and, once,
        those of hubs that have ended."""
        queue = attention.queue_dir(self.manager_home)
        if not self.swept:
            self.swept = True
            for i in attention.items(queue):
                pid = int((i.get("relay") or {}).get("pid") or 0)
                if i.get("relay") and pid != self.pid and not hub.pid_alive(pid):
                    attention.withdraw(queue, i["id"], "Its session ended before it was answered.")
            for gone in (self.spool.root / attention.VERDICTS).glob("*"):    # verdicts nobody will send
                if gone.name.isdigit() and int(gone.name) != self.pid and not hub.pid_alive(int(gone.name)):
                    shutil.rmtree(gone, ignore_errors=True)
        folder = attention.verdict_dir(self.spool.root, self.pid)
        waiting = sorted(p for p in folder.glob("*.json") if not p.name.startswith(".")) if folder.is_dir() else []
        for path in waiting:
            claimed = self.spool.claim(path)
            if claimed is None:
                continue
            try:
                v = json.loads(claimed.read_text(encoding="utf-8"))
                rid, behavior = v["request_id"], v["behavior"]
                good = (rid in self.prompts and behavior in ("allow", "deny") and isinstance(v.get("mac"), str)
                        and hmac.compare_digest(v["mac"], attention.verdict_mac(
                            attention.read_token(self.place.herdr_home / attention.TOKEN), self.pid, rid, behavior)))
            except (OSError, ValueError, KeyError, TypeError):
                good = False
            claimed.unlink()
            if not good:
                print(f"cos-mcp: {path.name}: not a verdict this hub sent for; ignored", file=sys.stderr)
                continue
            self.prompts.pop(rid)
            self.verdict(rid, behavior)
        if not self.prompts:
            return
        status = self.my_status()
        for rid, p in list(self.prompts.items()):
            if not attention.path_of(queue, p["id"]).is_file():
                self.prompts.pop(rid)            # gone without a verdict for us (removed by hand)
            elif status == "blocked":
                p.update(blocked=True, clear=0)
            elif p["blocked"] and status:
                p["clear"] += 1
                if p["clear"] >= self.CLEAR_PASSES:
                    self.prompts.pop(rid)
                    attention.withdraw(queue, p["id"], "Answered in the agent's terminal.")

    def my_status(self) -> str:
        """This session's terminal's status in Herdr ("blocked": waiting on a prompt); "" unknown."""
        if not self.me or not self.herdr.available():
            return ""
        try:
            for space in self.herdr.snapshot().spaces:
                for tab in space.get("tabs", []):
                    for term in tab.get("terminals", []):
                        if term.get("terminal") == self.me:
                            return term.get("status") or ""
        except HerdrError:
            pass
        return ""

    def withdraw_all(self, why: str) -> None:
        queue = attention.queue_dir(self.manager_home)
        for rid, p in list(self.prompts.items()):
            attention.withdraw(queue, p["id"], why)
            self.prompts.pop(rid)


def verified_raiser(herdr: Herdr, home: Path, terminal: str, session: str, *,
                    pid: int | None = None) -> action_grants.Raiser | None:
    """Identify the live channel hub whose registered session matches this request."""
    if not terminal or not session:
        return None
    try:
        agent = hub.discover(herdr, home).get(terminal)
    except (HerdrError, OSError, ValueError):
        return None
    if agent is None or agent.app != "claude-code" or agent.session != session or not agent.listens:
        return None
    if pid is not None and agent.pid != pid:
        return None
    return action_grants.Raiser(agent.id, agent.session, agent.role, agent.initiative)


def grant_reply(payload: dict, at: place.Place, env: Mapping[str, str], *,
                herdr: Herdr, now: Callable[[], datetime]) -> dict:
    """Allow a verified native hook request once, or leave the existing relay untouched."""
    command = action_grants.hook_command(payload)
    session = payload.get("session_id")
    folder = action_grants.folder_for(at.hub_dir, at.home)
    if not command or not isinstance(session, str) or not folder.is_dir():
        return {}
    if not action_grants.enabled(at.home) or env.get("CLAUDE_CODE_SESSION_ID", session) != session:
        return {}
    try:
        if not attention.relay_match(attention.relay_rules(at.home), "Bash", json.dumps({"command": command})):
            return {}
        terminal = at.terminal(env.get("HC_TERMINAL_ID", ""), env)
        who = verified_raiser(herdr, at.home, terminal, session)
        token = attention.read_token(at.herdr_home / attention.TOKEN) if who else ""
    except (OSError, ValueError, AttributeError):
        return {}
    if who and action_grants.consume(folder, who, command, token=token, now=now()):
        return action_grants.allow_reply()
    return {}


def run_grant_hook(home: Path, env: Mapping[str, str], source: TextIO, *,
                   out: TextIO, user_home: Path, now: Callable[[], datetime]) -> int:
    """Write an allow to the native hook only when it can spend an exact grant."""
    try:
        payload = json.load(source)
        at = place.load(home, env=env, user_home=user_home)
    except (OSError, ValueError):
        return 0
    if isinstance(payload, dict):
        reply = grant_reply(payload, at, env, herdr=Herdr(at), now=now)
        if reply:
            out.write(json.dumps(reply) + "\n")
    return 0
