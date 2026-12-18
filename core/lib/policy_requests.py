"""Granting and closing pi permission requests, from a hub that may be older than the policy file."""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import attention
import hub
import policy

_CLI = Path(__file__).resolve().parents[1] / "bin" / "policy.py"
_TIMEOUT = 30
_COVERED = "A rule in the policy allows this call now."


def grant_fresh(home: Path | None, root: Path, asked: dict[str, object]) -> list[str]:
    """Grant a recorded call (denial, request, scope, reviewer, by, why) in a process of its own, as the gate does.

    A hub runs for days. Its own copy of the policy code refuses a policy file with a field added since.
    """
    if home is None:
        raise ValueError("this session has no manager home to grant in")
    command = [sys.executable, str(_CLI), "--home", str(home), "--hub", str(root), "grant-recorded"]
    try:
        done = subprocess.run(
            command, input=json.dumps(asked), capture_output=True, text=True, timeout=_TIMEOUT, check=False
        )
    except subprocess.TimeoutExpired:
        raise ValueError("the policy didn't answer in time; nothing is known to be granted") from None
    if done.returncode:
        said = done.stderr.strip().splitlines() or ["the policy command failed"]
        raise ValueError(said[-1].removeprefix("policy.py: "))
    return [str(rule) for rule in json.loads(done.stdout)["rules"]]


def settle(home: Path, root: Path, name: str, *, now: datetime) -> list[str]:
    """Close an initiative's waiting requests whose call the policy now allows, and tell who asked."""
    closed = []
    with policy.request_lock(root) as folder:
        for path in sorted(folder.glob("r-*.json")):
            request = policy.record(root, "requests", path.stem)
            denial = policy.record(root, "denials", request["denial"]) if request else None
            if (
                not request
                or not denial
                or request["state"] != "pending"
                or (denial["home"], denial["initiative"]) != (str(home.resolve()), name)
                or policy.request_identity(denial) != request["identity"]
                or policy.owner_only(denial)
            ):
                continue
            if not policy.same_request_session(root, denial):
                policy.retire_request(home, root, request, denial, now)
                continue
            context = policy.denial_context(denial)
            who = denial["agent"]
            result = policy.check(
                home, name, denial["role"], denial["call"], **context, agent=who, session=denial["session"]
            )
            if result["decision"] != "allow":
                continue
            if request["reviewer_role"] == attention.OWNER:
                _close_item(home, name, request["id"], who, now)
            request.update(state="grant", decided_by="policy", decided=now.timestamp(), note=_COVERED)
            policy.save_record(root, "requests", request)
            policy.reply_to_request(hub.Spool(root), denial, request["id"], f"{_COVERED} Run it again.")
            closed.append(request["id"])
    return closed


def _close_item(home: Path, name: str, request: str, who: str, now: datetime) -> None:
    """Take the request off the owner's list: there is nothing left to decide."""
    queue = attention.queue_dir(home)
    item_id = attention.item_id(name, attention.POLICY_PREFIX + request)
    if not attention.path_of(queue, item_id).exists():
        return
    item, body = attention.load(queue, item_id)
    answer = {"choice": "", "answers": {}, "note": _COVERED}
    attention.close(queue, item, body, attention.DROPPED, answer, "replaced", who, now, decided_by="hub")
