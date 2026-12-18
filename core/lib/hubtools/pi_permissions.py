"""Record and route pi permission requests."""

from __future__ import annotations

import datetime as dt
import json
import sys
import uuid
from pathlib import Path
from typing import Optional

import attention
import hub
import instance
import policy
import policy_requests
from hub import INITIATIVE_MANAGER, MANAGER, Agent, Directory

from .base import S, HubBase, Refused, _schema, _specs
from .catalog import ToolSpec


PERMISSION_SCOPES = {"type": "string", "enum": list(policy.SCOPES)}
PERMISSION_VERDICTS = ("grant", "done", "deny", "escalate")
RETURN_WAIT = 60  # seconds a request waits for a reviewer whose session ended: a restart takes a few


def capable_reviewer(agent: Agent | None) -> Agent | None:
    """Use only the capability advertised by the live, registered hub."""
    return agent if agent is not None and agent.can_review_permissions else None


class PiPermissions(HubBase):
    """Move pi permission requests through their reviewers."""

    def permission_caller(self, d: Directory) -> Agent:
        """Require this hub's live registry entry, not a role inferred from the tab's name."""
        me = d.get(self.me)
        labels = self.herdr.labeled().get(self.me, {})
        if (me is None or labels.get("cos") != "1" or labels.get("cos.pid") != str(self.pid) or
                labels.get("cos.role") != me.role or me.role != self.role):
            raise Refused("permission tools need this session's registered hub role")
        return me

    def offer_permission(self, pending: dict, denial: dict, target: Optional[Agent]) -> None:
        if target is None:
            return
        call = json.dumps(denial["call"], ensure_ascii=False)
        body = (f"{pending['id']}: {denial['agent']} ({denial['initiative']}, {denial['role']}) asks for "
                f"{pending['scope']} permission.\n\nCall: `{call}`\nWhy: {pending['why']}\n\n"
                f"Answer with decide_permission and request {pending['id']}.")
        if policy.owner_only(denial):
            body += " Only the owner may allow this call; do not grant it."
        msg = hub.message(Agent("hub", "hub"), target.id, body, "permission", f"Review {pending['id']}")
        self.spool.put(target.id, {**msg, "permission_review": True, "permission_request": pending["id"]})

    def request_permission(self, denial: str, why: str, scope: str) -> str:
        if not self.bridge_session:
            raise Refused("request_permission is for pi. Claude Code has permission prompts.")
        if not isinstance(why, str) or not why.strip() or scope not in policy.SCOPES:
            raise Refused("give a reason and a scope: once, task or always")
        d = self.directory()
        me = self.permission_caller(d)
        root = self.spool.root
        blocked = policy.record(root, "denials", denial)
        session = hub.read_session(root, me.id)
        if (not blocked or not session or me.role not in policy.ROLES or not me.initiative or
                (blocked["home"], blocked["initiative"], blocked["role"], blocked["agent"], blocked["session"]) !=
                (str(self.manager_home.resolve()), me.initiative, me.role, me.id, session)):
            raise Refused("no recorded denial from this pi session")
        if blocked["reason"] == policy.PANEL_SECRET:
            raise Refused(policy.PANEL_SECRET)
        identity = policy.request_identity(blocked)
        with policy.request_lock(root) as folder:
            for path in folder.glob("r-*.json"):
                waiting = policy.record(root, "requests", path.stem)
                if waiting and waiting["identity"] == identity and waiting["state"] == "pending":
                    return self.permission_waiting(waiting, "already waits")
            target = (d.initiative_manager(me.initiative)
                      if me.role != INITIATIVE_MANAGER and not policy.owner_only(blocked) else None)
            pending = dict(id=f"r-{uuid.uuid4().hex}", denial=denial, identity=identity, why=why.strip(),
                           scope=scope, state="pending", when=self.now())
            target = capable_reviewer(target) or capable_reviewer(d.manager())
            self.route_permission(pending, blocked, target)
        return self.permission_waiting(pending)

    @staticmethod
    def permission_waiting(pending: dict, verb: str = "waits") -> str:
        who = ("the owner in Attention" if pending["reviewer_role"] == attention.OWNER else
               f"{pending['reviewer_role']} {pending['reviewer']}")
        return f"{pending['id']} {verb} with {who}. Carry on; the answer comes as a message."

    def route_permission(self, pending: dict, blocked: dict, target: Optional[Agent], note: str = "") -> None:
        """Move a request while holding the shared lock; start a fresh wait at this level."""
        now = self.now()
        if target is None:
            action, effect = policy.describe_call(blocked["call"], tuple(blocked["servers"]))
            attention.raise_policy(attention.queue_dir(self.manager_home), pending, blocked, action, effect,
                                   note, dt.datetime.fromtimestamp(now))
        pending.pop("gone_since", None)
        pending.update(reviewer=target.id if target else "", reviewer_since=now,
                       reviewer_role=target.role if target else attention.OWNER)
        policy.save_record(self.spool.root, "requests", pending)
        self.offer_permission(pending, blocked, target)

    def permission_pass(self) -> None:
        """Any hub in the home can move unanswered requests, even when both reviewers are down."""
        root = self.spool.root
        paths = [p for p in (root / "requests").glob("r-*.json") if p.stem not in self.finished_reviews]
        if not paths:
            return
        home = self.manager_home
        if home is None:
            return
        d = None
        with policy.request_lock(root):
            for path in paths:
                try:
                    pending = policy.record(root, "requests", path.stem)
                    if not pending:
                        continue
                    if (pending["state"] != "pending" or pending["identity"][0] != str(home.resolve()) or
                            pending["reviewer_role"] not in (INITIATIVE_MANAGER, MANAGER, attention.OWNER)):
                        self.finished_reviews.add(path.stem)
                        continue
                    blocked = policy.record(root, "denials", pending["denial"])
                    if not blocked or policy.request_identity(blocked) != pending["identity"]:
                        continue
                    if d is None:
                        minutes = instance.load(home).pi.get("escalate_after", 10)
                        if type(minutes) is not int or minutes <= 0:
                            raise Refused("manager.toml [pi] escalate_after must be a positive number of minutes")
                        d = self.directory()
                    self._review_pending(d, pending, blocked, wait=60 * minutes, home=home)
                except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
                    print(f"cos-mcp: permission request {path.stem}: {exc}", file=sys.stderr)

    def _review_pending(self, d: Directory, pending: dict, blocked: dict, *, wait: float, home: Path) -> None:
        root = self.spool.root
        if d.get(blocked["agent"]) is None or not policy.same_request_session(root, blocked):
            policy.retire_request(home, root, pending, blocked, dt.datetime.fromtimestamp(self.now(), dt.timezone.utc))
            self.finished_reviews.add(pending["id"])
            return
        if pending["reviewer_role"] == attention.OWNER:
            return
        role = pending["reviewer_role"]
        reviewer = d.get(pending["reviewer"])
        skip_im = role == INITIATIVE_MANAGER and policy.owner_only(blocked)
        if (reviewer is not None and reviewer.role == role and
                (role != INITIATIVE_MANAGER or reviewer.initiative == blocked["initiative"]) and
                not skip_im and reviewer.can_review_permissions and
                self.now() - pending.get("reviewer_since", pending["when"]) < wait):
            return
        if reviewer is None and not skip_im and pending["reviewer"]:
            replacement = d.initiative_manager(blocked["initiative"]) if role == INITIATIVE_MANAGER else d.manager()
            target = capable_reviewer(replacement)
            if target is not None:
                self.route_permission(pending, blocked, target)
                return
            if not self.waited_for_return(pending):
                return
        target = capable_reviewer(d.manager()) if role == INITIATIVE_MANAGER or not pending["reviewer"] else None
        self.route_permission(pending, blocked, target)

    def waited_for_return(self, pending: dict) -> bool:
        """Whether a reviewer that is gone had its time to restart; its absence is timed in the record."""
        if "gone_since" not in pending:
            pending["gone_since"] = self.now()
            policy.save_record(self.spool.root, "requests", pending)
        return self.now() - pending["gone_since"] >= RETURN_WAIT

    def decide_permission(self, request: str, verdict: str, note: str, scope: str) -> str:
        d = self.directory()
        return self.answer_permission(d, self.permission_caller(d), request, verdict=verdict, note=note, scope=scope)

    def answer_permission(self, d: Directory, me: Agent, request: str, *, verdict: str, note: str, scope: str) -> str:
        """Carry out a reviewer's answer; the caller has made sure who `me` is."""
        if (verdict not in PERMISSION_VERDICTS or scope not in policy.SCOPES or not isinstance(note, str) or
                (verdict in ("deny", "done") and not note.strip())):
            raise Refused("give a verdict and scope (and a note for done or deny)")
        if me.role not in (MANAGER, INITIATIVE_MANAGER):
            raise Refused("only the registered reviewer may decide a request")
        home, root = self.manager_home, self.spool.root
        if home is None:
            raise Refused("this session has no manager home to review requests in")
        with policy.request_lock(root):
            pending = policy.record(root, "requests", request)
            if not pending or pending["state"] != "pending":
                raise Refused("no pending request with that id")
            blocked = policy.record(root, "denials", pending["denial"])
            if (not blocked or policy.request_identity(blocked) != pending["identity"] or
                    blocked["home"] != str(home.resolve()) or
                    me.role != pending["reviewer_role"] or pending["reviewer"] not in ("", me.id) or
                    me.id == blocked["agent"] or
                    (me.role == INITIATIVE_MANAGER and
                     (me.initiative != blocked["initiative"] or self.inst.initiative != me.initiative))):
                raise Refused("this request is waiting on another reviewer")
            if d.get(blocked["agent"]) is None or not policy.same_request_session(root, blocked):
                policy.retire_request(home, root, pending, blocked,
                                      dt.datetime.fromtimestamp(self.now(), dt.timezone.utc))
                return f"{request} expired: {policy.SESSION_ENDED}"
            if verdict == "escalate":
                target = capable_reviewer(d.manager()) if me.role == INITIATIVE_MANAGER else None
                self.route_permission(pending, blocked, target, note if me.role == MANAGER else "")
                return self.permission_waiting(pending, "now waits")
            if verdict == "grant":
                rules = policy_requests.grant_fresh(self.manager_home, root, {
                    "denial": blocked, "request": request, "scope": scope, "reviewer": me.role, "by": me.id,
                    "why": note.strip() or pending["why"]})
                duration = {"once": "for this exact call once", "task": "until this session ends",
                            "always": "for the role in this initiative"}[scope]
                body = f"Granted: `{'`, `'.join(rules)}`, {duration}: run it again."
                if note.strip():
                    body += f"\n\n{note.strip()}"
            else:
                body = ("Done for you: " if verdict == "done" else "No: ") + note.strip()
            pending.update(state=verdict, decided_by=me.id, decided=self.now(), note=note.strip(), scope=scope)
            policy.save_record(root, "requests", pending)
            policy.reply_to_request(self.spool, blocked, request, body)
        return f"{request}: {body}"


def specs(session: PiPermissions) -> dict[str, ToolSpec]:
    """Describe the available pi permission tools."""
    out = []
    if session.bridge_session:
        out += [
            ("request_permission", "Ask for a blocked pi tool call using its denial id. "
                "Once: this exact call once. Task: this rule for this session. Always: this rule for "
                "the role in this initiative. Carry on; the answer comes as a permission message.",
                _schema({"denial": S, "why": S, "scope": PERMISSION_SCOPES}, ["denial", "why", "scope"]),
                session.request_permission),
        ]
    if session.manages:
        out += [
            ("decide_permission", "Answer a permission request waiting on you. Grant the "
                "recorded call at the chosen scope, do it yourself (done; note gives the result), "
                "deny it (note explains why and what to do instead), or escalate it one level. "
                "The manager escalates to the owner: use note for a plain sentence without the raw call.",
                _schema({"request": S, "verdict": {**S, "enum": list(PERMISSION_VERDICTS)}, "note": S,
                         "scope": PERMISSION_SCOPES}, ["request", "verdict", "note", "scope"]),
                session.decide_permission),
        ]
    return _specs(out)
