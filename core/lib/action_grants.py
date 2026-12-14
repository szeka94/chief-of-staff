"""Store and spend one owner approval for an exact Bash command."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import shlex
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from fcntl import LOCK_EX, flock
from importlib import import_module
from pathlib import Path
from typing import Any, NamedTuple, Protocol
from unicodedata import category

DEFAULT_MINUTES = 30
MAX_MINUTES = 24 * 60
FOLDER = "action-grants"
NO_GRANT = "No grant: this answer does not allow a command to run."


class Raiser(NamedTuple):
    """A verified terminal and conversation, scoped to one role and initiative."""

    terminal: str
    session: str
    role: str
    initiative: str


def enabled(home: Path) -> bool:
    """Read the explicit opt-in; a missing or unreadable setting never enables grants."""
    try:
        section = import_module("flat_toml").loads((home / "manager.toml").read_text(encoding="utf-8")).get("attention")
    except (OSError, ValueError):
        return False
    return isinstance(section, dict) and section.get("action_grants") is True


def command_text(value: object) -> str:
    """Return a displayable command unchanged, or empty when it cannot be shown faithfully."""
    if not isinstance(value, str) or not value.strip():
        return ""
    if any(c not in "\n\t" and category(c) in {"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"} for c in value):
        return ""
    return value


def checked_action(fields: dict[str, Any], options: list[str]) -> dict[str, Any]:
    """Check the action and choice without folding or trimming the command."""
    action = fields.get("action")
    if not isinstance(action, dict) or set(action) != {"command"} or not command_text(action["command"]):
        raise ValueError('action must be {"command": "<exact Bash command>"}')
    approves = fields.get("approves")
    if not isinstance(approves, str) or approves not in options:
        raise ValueError("approves must name one of the options")
    minutes = fields.get("grant_minutes", DEFAULT_MINUTES)
    if type(minutes) is not int or not 1 <= minutes <= MAX_MINUTES:
        raise ValueError(f"grant_minutes must be an integer from 1 to {MAX_MINUTES}")
    return {"action": {"command": action["command"]}, "approves": approves, "grant_minutes": minutes}


def hook_settings(entry: Path, home: Path) -> dict[str, Any]:
    """Describe a Claude-only Bash hook without changing any Claude settings file."""
    command = shlex.join(["python3", str(entry), "action-grants-hook", str(home)])
    hook = {"type": "command", "command": command, "timeout": 5}
    return {"hooks": {"PermissionRequest": [{"matcher": "Bash", "hooks": [hook]}]}}


def hook_command(payload: dict[str, Any]) -> str:
    """Use only the native hook input, never the channel's display preview."""
    if payload.get("hook_event_name") != "PermissionRequest" or payload.get("tool_name") != "Bash":
        return ""
    raw = payload.get("tool_input")
    if not isinstance(raw, dict) or raw.get("dangerouslyDisableSandbox", False) is not False:
        return ""
    return command_text(raw.get("command"))


def allow_reply() -> dict[str, Any]:
    """Answer the native hook with a one-call allow and no permission rule update."""
    return {"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": {"behavior": "allow"}}}


def folder_for(root: Path, home: Path) -> Path:
    """Separate homes even when their older relay uses a shared primary spool."""
    digest = hashlib.sha256(str(home.resolve()).encode()).hexdigest()
    return root / FOLDER / digest


@contextmanager
def locked(folder: Path) -> Iterator[None]:
    """Serialize item updates, grant issuance, and permission decisions across processes."""
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (folder / ".lock").open("ab") as lock:
        flock(lock, LOCK_EX)
        yield


def _path(folder: Path, item_id: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_-]+\.[a-z0-9-]+", item_id):
        raise ValueError("invalid grant item id")
    return folder / f"{item_id}.json"


def _mac(token: str, record: dict[str, Any]) -> str:
    wire = json.dumps(record, sort_keys=True, separators=(",", ":"))
    return hmac.new(token.encode(), wire.encode(), hashlib.sha256).hexdigest()


def _retired(path: Path, mac: str, state: str) -> Path:
    return path.with_name(f".{path.stem}.{mac}.{state}")


def revoke(folder: Path, item_id: str) -> None:
    """Void an older grant when the item key is raised again, under the lock."""
    path = _path(folder, item_id)
    try:
        mac = json.loads(path.read_text(encoding="utf-8"))["mac"]
    except FileNotFoundError:
        return
    except (ValueError, TypeError, KeyError):
        mac = ""
    if isinstance(mac, str) and re.fullmatch(r"[0-9a-f]{64}", mac):
        path.rename(_retired(path, mac, "revoked"))
    else:
        path.unlink(missing_ok=True)


def issue(folder: Path, item: dict[str, Any], token: str, now: datetime) -> str:
    """Write the permission under the lock, with the authenticated panel token."""
    expires = now + timedelta(minutes=item["grant_minutes"])
    record = {
        "scope": folder.name,
        "item": item["id"],
        "revision": item["action_revision"],
        "command": item["action"]["command"],
        "raiser": [item["raised_by"], item["session"], item["role"], item.get("initiative", "")],
        "expires": expires.timestamp(),
    }
    target = _path(folder, item["id"])
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        path = Path(tmp) / target.name
        path.write_text(json.dumps({"grant": record, "mac": _mac(token, record)}), encoding="utf-8")
        path.replace(target)
    return f"Granted: run exactly the command below once, before {expires:%H:%M %Z}.\n\n{record['command']}"


def _matches(record: dict[str, Any], who: Raiser, command: str, now: datetime) -> bool:
    raiser = Raiser(*record["raiser"])
    same_manager = who.role == "initiative-manager" and bool(who.initiative) and who.initiative == raiser.initiative
    return now.timestamp() < record["expires"] and command == record["command"] and (who == raiser or same_manager)


def _take(path: Path, who: Raiser, command: str, *, token: str, now: datetime) -> bool:
    try:
        signed = json.loads(path.read_text(encoding="utf-8"))
        record = signed["grant"]
        mac = _mac(token, record)
        if not hmac.compare_digest(signed["mac"], mac):
            return False
        if record["scope"] != path.parent.name or record["item"] != path.stem:
            return False
        if not _matches(record, who, command, now):
            return False
        # Keep the signed record as the audit of a spend, outside the active glob.
        used = _retired(path, mac, "used")
        if used.exists() or _retired(path, mac, "revoked").exists():
            return False
        path.rename(used)
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        return False
    return True


def consume(folder: Path, who: Raiser, command: str, *, token: str, now: datetime) -> bool:
    """Atomically record one spend; absent, invalid, or unusable grants do not allow."""
    if not folder.is_dir() or not token or not who.terminal or not who.session or not command:
        return False
    try:
        with locked(folder):
            return any(_take(path, who, command, token=token, now=now) for path in sorted(folder.glob("*.json")))
    except OSError:
        return False


class PanelAnswer(NamedTuple):
    """The exact version displayed by the panel and its authentication."""

    revision: str
    token: str
    panel: bool


class AnswerWriter(Protocol):
    """Save and deliver the checked answer with the result of the grant attempt."""

    def __call__(self, *, grant_result: str) -> str:
        """Record whether this answer grants the action."""
        ...


class AnswerChecks(NamedTuple):
    """Callbacks to confirm the choice and authenticate the panel token."""

    approves: Callable[[dict[str, Any]], bool]
    authenticate: Callable[[], bool]


def revision(item: dict[str, Any]) -> str:
    """Fingerprint what the owner saw, as well as the stored item and raiser identity."""
    if not item.get("action_revision"):
        return ""
    fields = (
        "id",
        "action_revision",
        "action",
        "approves",
        "grant_minutes",
        "options",
        "raised_by",
        "session",
        "role",
        "initiative",
    )
    wire = json.dumps([item.get(key) for key in fields], sort_keys=True)
    return hashlib.sha256(wire.encode()).hexdigest()


def record_answer(
    folder: Path,
    auth: PanelAnswer,
    *,
    load_item: Callable[[], dict[str, Any]],
    save: AnswerWriter,
    checks: AnswerChecks,
    now: datetime,
) -> str:
    """Check the shown action and record the grant and answer under the same lock."""
    with locked(folder):
        item = load_item()
        if auth.revision and auth.revision != revision(item):
            raise ValueError("the action changed: review the current command before answering")
        issued = auth.panel and bool(auth.revision) and checks.approves(item) and checks.authenticate()
        text = NO_GRANT
        if issued:
            text = issue(folder, item, auth.token.strip(), now)
        saved = False
        try:
            result = save(grant_result=text)
            saved = True
        finally:
            if issued and not saved:
                revoke(folder, item["id"])
        return f"{result}\n\n{text}"
