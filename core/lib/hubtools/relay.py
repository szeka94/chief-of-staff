"""Relay Claude Code permission prompts through Attention."""

from __future__ import annotations

import hmac
import json
import re
import shutil
import sys
import time
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import TextIO

import action_grants
import agent_read
import attention
import hub
import place
from herdr import Herdr, HerdrError
from hub import MANAGER

from .base import HubBase

PERMISSION_REQUEST = "notifications/claude/channel/permission_request"


_CODEX_COMMAND = "Would you like to run the following command?"
_CODEX_OPTIONS = re.compile(r"^[\u203a> ]*1\. Yes, proceed \(y\)")


def codex_command_preview(screen: str) -> str:
    """Extract the visible request, never interpret its text or infer a permission decision."""
    lines = agent_read.screen_text(screen).splitlines()
    start = next((i for i in range(len(lines) - 1, -1, -1) if lines[i].strip() == _CODEX_COMMAND), -1)
    if start < 0:
        return ""
    request = lines[start:]
    options = next((i for i, line in enumerate(request) if _CODEX_OPTIONS.match(line)), 0)
    if not options or not any(line.lstrip().startswith("$ ") for line in request[:options]):
        return ""
    # The footer distinguishes an open permission dialog from text that has only scrolled by.
    if not any("Press enter to confirm or esc to cancel" in line for line in request[options:]):
        return ""
    return "\n".join(line.rstrip() for line in request[:options]).strip()[:4000]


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
        raiser = self.raiser()
        id, _ = attention.raise_relay(attention.queue_dir(self.manager_home), params, raiser, self.pid)
        self.prompts[params["request_id"]] = {"id": id, "blocked": False, "clear": 0}
        return id

    def relay_pass(self) -> None:
        """Send the owner's verdicts; drop the items of prompts answered in the terminal, and, once,
        those of hubs that have ended."""
        self.waiting_pass()                 # every hub, on the channel or not
        if not self.channel:
            return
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
                    attention.withdraw(queue, p["id"], "Terminal prompt cleared. No verdict was observed.")

    # --- an agent stopped at a dialog that nothing relays -------------------------------------
    #
    # A question (AskUserQuestion) or a permission prompt no relay rule sends here shows only in the
    # agent's terminal, and the window has no Agents list any more to show it "blocked". So the
    # agent's own hub watches its Herdr status: blocked for WAIT seconds, with no relayed prompt or
    # pi permission request of its own open (they say it already), it raises one item, keyed by its
    # terminal: "<agent> is waiting on you in its terminal". Idle at its prompt is not blocked. The
    # item goes by itself once the agent isn't blocked for CLEAR_PASSES looks, or its session ends;
    # the owner's answer or drop closes it and tells nobody (attention.answer_waiting).

    WAIT = 60.0                 # s blocked before the item is raised
    LOOK = 5.0                  # s between two looks at its status
    SCREEN_LINES = 40           # of its screen, in the item
    clock = staticmethod(time.monotonic)

    def raiser(self) -> dict:
        """This session as the raiser of an item its hub raises for it."""
        me = self.me_or_role()
        return {"raised_by": me.id, "raised_by_desc": me.describe(), "role": me.role,
                "initiative": "" if me.role == MANAGER else me.initiative, "folder": str(Path.cwd()),
                "session": self.claude_session or "", "hub_home": str(self.inst.home),
                "opened_by": me.opened_by}

    def waiting_pass(self) -> None:
        """Raise, keep or take away this agent's waiting item, at most once every LOOK seconds."""
        w = self.waiting
        if not self.me:
            return
        queue = attention.queue_dir(self.manager_home)
        if not w["swept"]:
            w["swept"] = True
            self.sweep_waiting(queue)
        now = self.clock()
        if w["looked"] is not None and now - w["looked"] < self.LOOK:
            return
        w["looked"] = now
        if w["id"] and not attention.path_of(queue, w["id"]).is_file():
            w.update(id="", closed=True)         # the owner answered or dropped it: not again this spell
        status = self.my_status()
        if status == "blocked":
            w["clear"] = 0
            w["since"] = now if w["since"] is None else w["since"]
            if not w["closed"]:
                self._surface_waiting(queue, now)
        elif status:
            self.moved_on(queue)

    def _surface_waiting(self, queue: Path, now: float) -> None:
        w = self.waiting
        prompt = self._codex_prompt()
        if w["id"]:
            if prompt and prompt != w.get("preview") and not self.covered(queue):
                self.raise_waiting(queue, preview=prompt)
                w["preview"] = prompt
            return
        if (prompt or now - w["since"] >= self.WAIT) and not self.covered(queue):
            w["id"] = self.raise_waiting(queue, preview=prompt)
            w["preview"] = prompt

    def _codex_prompt(self) -> str:
        try:
            status = self.herdr.get(self.me).get("status") or {}
            if status.get("app") == "codex" and status.get("state") == "blocked":
                return codex_command_preview(self.herdr.read(self.me, 0))
        except (HerdrError, OSError):
            pass
        return ""

    def moved_on(self, queue: Path) -> None:
        """The agent isn't blocked: its item goes after CLEAR_PASSES looks in a row."""
        w = self.waiting
        w.update(since=None, closed=False)
        if w["id"]:
            w["clear"] += 1
            if w["clear"] >= self.CLEAR_PASSES:
                attention.withdraw(queue, w["id"], "Terminal prompt cleared. No verdict was observed.")
                w.update(id="", clear=0)

    def sweep_waiting(self, queue: Path) -> None:
        """Withdraw the waiting items of hubs that ended without doing it."""
        for i in attention.items(queue):
            pid = int((i.get("waiting") or {}).get("pid") or 0)
            if i.get("waiting") and pid != self.pid and not hub.pid_alive(pid):
                attention.withdraw(queue, i["id"], "Its session ended before it was answered.")

    def covered(self, queue: Path) -> bool:
        """Say whether Attention already shows that it waits: a prompt its hub relayed, or its pi request."""
        return bool(self.prompts) or any(
            i.get("raised_by") == self.me and (i.get("relay") or i.get("policy_request"))
            for i in attention.items(queue))

    def raise_waiting(self, queue: Path, *, preview: str = "") -> str:
        """Raise the agent's item: one per agent (its key is its terminal's), its screen in the body.

        Answering or dropping it closes it and tells nobody (attention.answer_waiting).
        """
        raiser = self.raiser()
        terminal = str(raiser["raised_by"])
        key = ("waiting-" + (re.sub(r"[^a-z0-9-]+", "-", terminal.lower()).strip("-") or "agent"))[:64]
        who = f"{raiser['raised_by_desc'] or 'an agent'} ({terminal})" if terminal else "an agent"
        stamp = attention.now_iso()
        title, about, shown = self._waiting_description(who, preview)
        item = {"key": key, "kind": "question", "title": title[:attention.TITLE_MAX], "about": about,
                "decide": "Discuss puts its terminal below this item: answer it there. This item goes by itself "
                          "once it is answered; dropping it changes nothing for the agent.",
                "recommendation": "", "options": [], "questions": [], "file": "",
                "status": attention.OPEN, "created": stamp, "updated": stamp,
                **{k: raiser[k] for k in attention.RAISER if raiser.get(k)},
                "waiting": {"pid": self.pid, "terminal": terminal}}
        ident = attention.item_id(attention.scope_of(raiser), key)
        body = f"What its terminal shows:\n\n````\n{shown.replace('````', '```')}\n````" if shown else ""
        attention.write(attention.path_of(queue, ident), item, body)
        return ident

    def _waiting_description(self, who: str, preview: str) -> tuple[str, str, str]:
        if preview:
            return f"Codex command approval · {who}", f"{who} is showing a native command approval.", preview
        try:
            screen = agent_read.screen_text(self.herdr.read(self.me, 0))
        except HerdrError:
            screen = ""
        shown = "\n".join([ln.rstrip() for ln in screen.splitlines() if ln.strip()][-self.SCREEN_LINES:])
        title = f"{who} is waiting on you in its terminal"
        about = f"{who} stopped at a question or permission prompt in its terminal. It has waited a minute."
        return title, about, shown

    def withdraw_waiting(self, why: str) -> None:
        """Take this agent's waiting item away: its session ends."""
        if self.waiting["id"]:
            attention.withdraw(attention.queue_dir(self.manager_home), self.waiting["id"], why)
            self.waiting["id"] = ""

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
        self.withdraw_waiting(why)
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
