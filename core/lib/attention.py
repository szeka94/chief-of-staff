"""Attention: the things that need the owner, one Markdown file each, in the manager's home.

An agent raises an item through the hub (`raise`, core/bin/cos-mcp.py); the owner sees the list in
Herdr (the attention mod, core/herdr/attention/), opens one, and answers it there, or in chat (the
hub's `answer`). Either way the answer goes through `respond()` here: the same checks, written into
the item, the item moved to closed/, and the answer sent through the hub to the item's initiative
manager (the manager, for an item of no initiative), naming the agent that raised it: that manager
relays it (the attention-answer skill). When the initiative manager isn't running and the manager
is, the answer goes to the manager now, which acts on it or starts that initiative manager with it.
When neither runs, the answer waits in pending/ and the first of the two to start takes it
(`take_pending`). Only the panel's click (with its token) is the owner's: the CLI without it
records a shell's answer. docs/design/attention.md has the design. Every item raised or updated
passes the decision dispatcher (core/lib/dispatch.py) before it is left for the owner; one it
decides is answered through `respond()` too, with who decided.

    <home>/attention/<scope>.<key>.md           an open item
    <home>/attention/closed/<id>-<time>.md      answered or dropped: kept
    <home>/attention/pending/<n>-<closed>.json  an answer waiting for its manager to start

An item file is front matter, one `name: <JSON>` line per field (so it is YAML too), then the
agent's Markdown body. `scope` is the raiser's initiative, `manager`, or `other`.

Python 3.9+, standard library only.
"""

from __future__ import annotations

import datetime
import hashlib
import hmac
import importlib.util
import io
import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import typing
import uuid
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import action_grants
import claude_worker
import harness
import initiative as ini_lib
import instance
import manager_chip
import sidebar
from herdr import Herdr, HerdrError
from shell_split import SEPARATOR

if typing.TYPE_CHECKING:
    from hub import Spool

KINDS = ("review", "approve", "merge", "error", "question", "decision")
KEY = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
QID = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}")
TITLE_MAX = 120
MAX_OPTIONS = 8
MAX_QUESTIONS = 10
FOLDER = "attention"
CLOSED = "closed"
PENDING = "pending"                     # answers waiting for their manager's session to start
OPEN, ANSWERED, DROPPED = "open", "answered", "dropped"
OWNER = "owner"                         # the sender of an answer, in the hub
SHELL = "a shell (attention.py)"        # who decided an answer the CLI gave without the panel's token
CLI = "cli"                             # its answered_via
FIELDS = ("key", "title", "kind", "status", "initiative", "raised_by", "raised_by_desc", "role",
          "folder", "session", "hub_home", "opened_by", "created", "updated", "about", "decide",
          "recommendation", "options", "questions", "file", "source", "answered", "answer",
          "answered_via", "decided_by", "recorded_by", "sent_to", "delivered", "assistant", "assistant_session",
          "assistant_brief", "relay", "replaces", "policy_request", "action", "approves", "grant_minutes",
          "action_revision", "grant_result", "waiting")
RAISER = ("initiative", "raised_by", "raised_by_desc", "role", "folder", "session", "hub_home", "opened_by",
          "source")
ASSISTANT = ("assistant", "assistant_session", "assistant_brief")    # Discuss's, when nobody else could talk
CLOSED_NAME = re.compile(r"(.+)-\d{8}-\d{6}(?:-\d+)?")     # closed/<id>-<time>[-n].md
PREVIEW_BYTES = 256 * 1024              # the panel shows at most this much of an item's file
LOG_LINES = 200                         # a log: its last lines
LOG_MARK = re.compile(r"error|exception|traceback|fail|fatal|panic|critical|warn", re.I)
CODE = {".py": "python", ".js": "javascript", ".mjs": "javascript", ".ts": "typescript",
        ".tsx": "tsx", ".jsx": "javascript", ".rs": "rust", ".go": "go", ".rb": "ruby",
        ".sh": "bash", ".bash": "bash", ".zsh": "bash", ".json": "json", ".toml": "toml",
        ".yaml": "yaml", ".yml": "yaml", ".css": "css", ".sql": "sql", ".c": "c", ".h": "c",
        ".cpp": "cpp", ".java": "java", ".kt": "kotlin", ".swift": "swift", ".php": "php"}


def queue_dir(home: Optional[Path] = None) -> Path:
    return (home or instance.default_home()) / FOLDER


# --- the panel and the CLI agree ---------------------------------------------------------------------
#
# The mod (core/herdr/attention/main.js) runs in Herdr from memory, the CLI from the home it is linked
# to: after a pull without a reload, or a link moved without one, the two can be from different
# releases. PROTOCOL says which; the mod has its own copy and compares them (`attention.py version`).
# Raise both together whenever one side needs something new of the other. 1 was the first release,
# which had no `version` command; 4 added the panel's token (`--panel-token`).

PROTOCOL = 6
HEALTH = ".health.json"                  # in the queue: what the panel last saw (written by the mod)
MOD_PROTOCOL = re.compile(r"^const PROTOCOL = (\d+);", re.M)
MOD_FOLDER = Path("core/herdr/attention")
MOD_POINTER = "cos-home"


def check_home(home: Path) -> None:
    """Raise ValueError unless `home` is a manager's home: a checkout to work on has no manager.toml,
    and an empty attention/ there would read as "nothing needs you"."""
    if not (home / "manager.toml").is_file():
        raise ValueError(f"{home} is not a manager's home (no manager.toml), so its list is not the owner's: "
                         "run core/bin/attention.py install-mod in the manager's home, which links the panel there")
    if instance.load(home).kind != "manager":
        raise ValueError(f"{home} is an initiative manager's home; the list is in the manager's home")


def health_path(home: Path) -> Path:
    return queue_dir(home) / HEALTH


def read_health(home: Path) -> Optional[dict]:
    """What the panel last wrote, {state, reason, since, mod, cli}; None when it never has. A file
    that isn't such JSON is itself a fault: state "unknown", saying so."""
    path = health_path(home)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        return {"state": "unknown", "reason": f"{path} can't be read: {exc}", "since": ""}
    if not isinstance(data, dict) or data.get("state") not in ("ok", "unknown"):
        return {"state": "unknown", "reason": f"{path} is not the panel's health file", "since": ""}
    return data


def herdr_home() -> Path:
    return Path(os.environ.get("HERDR_APP_HOME") or Path.home() / ".config" / "herdr-app")


def mod_protocol(folder: Path) -> Optional[int]:
    """The PROTOCOL the mod in `folder` expects; None when it has none (the first release) or no main.js."""
    try:
        m = MOD_PROTOCOL.search((folder / "main.js").read_text(encoding="utf-8"))
    except OSError:
        return None
    return int(m.group(1)) if m else None


def _mod_pointer_problem(path: Path, home: Path) -> str:
    try:
        value = path.read_text(encoding="utf-8").removesuffix("\n")
    except FileNotFoundError:
        return ""  # the panel reads the link instead
    except (OSError, ValueError) as exc:
        return f"{path} can't be read: {exc}"
    if not value.startswith("/") or "\n" in value or "\0" in value:
        return f"{path} must name one absolute home path"
    if Path(value) == home or Path(value).resolve() == home.resolve():  # one may be a link to the other
        return ""
    return f"{path} points to {value}, not this home ({home})"


def mod_link(home: Path, herdr: Path) -> dict:
    """Inspect the one-hop mod link and optional home pointer without following core links."""
    link = herdr / "mods" / "attention"
    target = Path(os.path.normpath(link.parent / link.readlink())) if link.is_symlink() else link
    exists = link.is_dir()
    link_ours = exists and target == home / MOD_FOLDER
    problem = _mod_pointer_problem(herdr / MOD_POINTER, home)
    return {"link": str(link), "installed": link.is_symlink() or link.exists(), "target": str(target),
            "exists": exists, "ours": link_ours and not problem, "link_ours": link_ours, "pointer_problem": problem}


def _write_mod_pointer(path: Path, home: Path) -> None:
    if not re.fullmatch(r"/[^\r\n\0]*", str(home)):
        raise ValueError("the Attention mod's home must be one absolute path")
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        tmp = Path(folder) / path.name
        tmp.write_text(f"{home}\n", encoding="utf-8")
        tmp.replace(path)


def install_mod(home: Path, target: Path) -> str:
    """Write the panel's home and link its mod without replacing unrelated entries."""
    herdr = target.parent.parent
    mod = home / MOD_FOLDER
    if not herdr.is_dir():
        return f"no Herdr home at {herdr}: nothing to do"
    current = target.readlink() if target.is_symlink() else None
    if current is not None and not current.as_posix().endswith(str(MOD_FOLDER)):
        raise SystemExit(f"attention: {target} links to {current}, not an attention mod; left it alone")
    if current is None and target.exists():
        raise SystemExit(f"attention: {target} is a folder of its own; left it alone")
    _write_mod_pointer(herdr / MOD_POINTER, home)
    if current != mod:
        target.unlink(missing_ok=True)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.symlink_to(mod)
    os.utime(target, follow_symlinks=False)  # reload after the pointer is ready
    make_token(token_path(herdr))
    chip = manager_chip.link(home, target.parent)        # the manager chip (top bar and sidebar), beside it
    side = sidebar.link(home, target.parent)             # the sidebar's Initiatives list
    done = f"{target} -> {mod} already; reloaded" if current == mod else f"linked {target} -> {mod}; reloaded"
    return f"{done}; {chip}; {side}"


def now_iso(now: Optional[datetime.datetime] = None) -> str:
    return (now or datetime.datetime.now()).isoformat(timespec="seconds")


# --- the file ---------------------------------------------------------------------------------------

def dumps(item: dict, body: str) -> str:
    lines = ["---"] + [f"{k}: {json.dumps(item[k], ensure_ascii=False)}" for k in FIELDS if k in item]
    return "\n".join(lines + ["---", body.strip(), ""])


def loads(text: str) -> Tuple[dict, str]:
    """An item file's fields and body; raises ValueError saying what is wrong."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError("no front matter: the file must start with a --- line")
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        raise ValueError("the front matter has no closing --- line")
    item: dict = {}
    for line in lines[1:end]:
        if not line.strip():
            continue
        name, sep, value = line.partition(":")
        if not sep:
            raise ValueError(f"not `name: value`: {line.strip()!r}")
        try:
            item[name.strip()] = json.loads(value)
        except ValueError:
            raise ValueError(f"{name.strip()}: not one line of JSON: {value.strip()!r}") from None
    for need in ("key", "title", "kind", "status"):
        if not item.get(need):
            raise ValueError(f"missing {need}")
    return item, "\n".join(lines[end + 1:]).strip()


def write(path: Path, item: dict, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(dumps(item, body), encoding="utf-8")
    os.replace(tmp, path)


def item_id(scope: str, key: str) -> str:
    return f"{scope}.{key}"


def path_of(queue: Path, id: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_-]+\.[a-z0-9-]+", id or ""):
        raise ValueError(f"{id!r} is not an item id (like shop.pricing-page)")
    return queue / f"{id}.md"


def load(queue: Path, id: str) -> Tuple[dict, str]:
    path = path_of(queue, id)
    if not path.is_file():
        raise ValueError(f"no open item {id} (answered or dropped ones are in {queue / CLOSED})")
    item, body = loads(path.read_text(encoding="utf-8"))
    item["id"], item["path"] = id, str(path)
    return item, body


def items(queue: Path) -> List[dict]:
    """The open items, newest first. An unreadable one is listed with its `error`; a missing queue
    folder is empty (nothing raised yet), an unreadable one raises OSError."""
    if not queue.exists():
        return []
    out = []
    for path in sorted(queue.glob("*.md")):
        if path.name.startswith("."):
            continue
        id = path.stem
        try:
            item, _ = loads(path.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            out.append({"id": id, "path": str(path), "error": str(exc), "title": id, "kind": "error",
                        "updated": "", "created": ""})
            continue
        item["id"], item["path"] = id, str(path)
        out.append(item)
    return sorted(out, key=lambda i: i.get("updated") or i.get("created") or "", reverse=True)


def in_order(found: List[dict]) -> List[dict]:
    """Newest-first items in the sidebar's order: by group, the group with the newest item first,
    newest first within it (a group is the raiser's scope, which the item records). The panel goes
    through them in this order (‹ ›, "2 of 5"), and on to the next one when the item it shows is
    answered or dropped."""
    groups: Dict[str, List[dict]] = {}
    for i in found:
        groups.setdefault(scope_of(i), []).append(i)
    return [i for g in groups.values() for i in g]


def closed_items(queue: Path) -> List[dict]:
    """The answered and dropped items (closed/), the newest answer first. Each one's `id` is its
    file's name, which `find` takes; an unreadable one is listed with its `error`."""
    folder = queue / CLOSED
    if not folder.is_dir():
        return []
    out = []
    for path in folder.glob("*.md"):
        if path.name.startswith("."):
            continue
        try:
            item, _ = loads(path.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            item = {"error": str(exc), "title": path.stem, "kind": "error", "status": "?"}
        item["id"], item["path"] = path.stem, str(path)
        out.append(item)
    return sorted(out, key=lambda i: (last_change(i), i["id"]), reverse=True)     # -2 after its twin


def last_change(item: dict) -> str:
    return item.get("answered") or item.get("updated") or item.get("created") or ""


def find(queue: Path, id: str) -> Tuple[dict, str]:
    """One item, open or closed: an open item's id, a closed one's file name (closed_items' id), or
    the id an item had while it was open (its newest answer)."""
    path = path_of(queue, id)
    if path.is_file():
        return load(queue, id)
    path = queue / CLOSED / f"{id}.md"
    if not path.is_file():
        same = [i for i in closed_items(queue) if was(i, id)]
        if not same:
            raise ValueError(f"no item {id}, open or answered")
        path = Path(same[0]["path"])
    item, body = loads(path.read_text(encoding="utf-8"))
    item["id"], item["path"] = path.stem, str(path)
    return item, body


def was(closed: dict, id: str) -> bool:
    """A closed item had this id while it was open."""
    m = CLOSED_NAME.fullmatch(closed.get("id", ""))
    return bool(m) and m.group(1) == id


def may_see(role: str, initiative: str, me: str, item: dict) -> str:
    """Why an agent may not see or answer an item; "" when it may. The one rule for the hub's
    `attention` and `answer`, enforced by the hub: the manager, every item; an initiative manager,
    its own initiative's; any other agent, the items it raised."""
    if role == "manager":
        return ""
    id = item.get("id") or "the item"
    if role == "initiative-manager":
        return "" if initiative and item.get("initiative") == initiative else f"{id} is not {initiative}'s"
    if me and item.get("raised_by") == me:
        return ""
    return f"{id} was raised by {item.get('raised_by') or 'another agent'}, not you: an agent sees its own items only"


def ago(stamp: str, now: Optional[datetime.datetime] = None) -> str:
    """How long ago, shortly: 5m, 2h, 3d, now; "?" for no time."""
    try:
        secs = ((now or datetime.datetime.now()) - datetime.datetime.fromisoformat(stamp)).total_seconds()
    except (TypeError, ValueError):
        return "?"
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
        if secs >= size:
            return f"{int(secs // size)}{unit}"
    return "now"


# --- raising ----------------------------------------------------------------------------------------

def _text(fields: dict, name: str, required: bool, one_line: bool = False, limit: int = 0) -> str:
    value = fields.get(name, "")
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ValueError(f"{name} must be text")
    value = " ".join(value.split()) if one_line else value.strip()
    if required and not value:
        raise ValueError(f"{name} is empty")
    if limit and len(value) > limit:
        raise ValueError(f"{name} is longer than {limit} characters")
    return value


def _options(value, what: str) -> List[str]:
    if value in (None, ""):
        return []
    if not isinstance(value, list) or not all(isinstance(o, str) for o in value):
        raise ValueError(f"{what} must be a list of short texts")
    opts = [" ".join(o.split()) for o in value]
    if any(not o for o in opts):
        raise ValueError(f"{what}: an option is empty")
    if len(set(opts)) != len(opts):
        raise ValueError(f"{what}: an option is there twice")
    if len(opts) > MAX_OPTIONS:
        raise ValueError(f"{what}: at most {MAX_OPTIONS} options")
    return opts


def check(fields: dict) -> dict:
    """An item's fields as an agent gives them, checked and cleaned; raises ValueError saying why."""
    unknown = set(fields) - {"key", "title", "kind", "about", "decide", "recommendation", "options",
                             "questions", "file", "body"}
    if unknown:
        raise ValueError(f"unknown field(s): {', '.join(sorted(unknown))}")
    key = _text(fields, "key", True)
    if not KEY.fullmatch(key):
        raise ValueError(f"key {key!r}: use a-z, 0-9 and -, at most 64, starting with a letter or digit")
    if key.startswith(RELAY_PREFIX):
        raise ValueError(f"key {key!r}: keys starting with {RELAY_PREFIX} are the hub's, for the permission "
                         "prompts it relays from Claude Code: pick another")
    kind = _text(fields, "kind", True).lower()
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}, not {kind!r}")
    out = {"key": key, "kind": kind, "title": _text(fields, "title", True, one_line=True, limit=TITLE_MAX),
           "about": _text(fields, "about", True), "decide": _text(fields, "decide", True),
           "recommendation": _text(fields, "recommendation", False),
           "options": _options(fields.get("options"), "options"), "questions": []}
    raw = fields.get("questions") or []
    if not isinstance(raw, list) or len(raw) > MAX_QUESTIONS:
        raise ValueError(f"questions must be a list of at most {MAX_QUESTIONS}")
    seen = set()
    for n, q in enumerate(raw, 1):
        if not isinstance(q, dict):
            raise ValueError(f"question {n} must be an object: {{id, text, options, free}}")
        extra = set(q) - {"id", "text", "options", "free"}
        if extra:
            raise ValueError(f"question {n}: unknown field(s): {', '.join(sorted(extra))}")
        qid = q.get("id") if isinstance(q.get("id"), str) else ""
        if not QID.fullmatch(qid):
            raise ValueError(f"question {n}: id must be a short slug (a-z, 0-9, _ and -)")
        if qid in seen:
            raise ValueError(f"question {n}: id {qid!r} is there twice")
        seen.add(qid)
        text = _text(q, "text", True)
        opts = _options(q.get("options"), f"question {qid} options")
        free = q.get("free", False)
        if not isinstance(free, bool):
            raise ValueError(f"question {qid}: free must be true or false")
        if not opts and not free:
            raise ValueError(f"question {qid} has no options and allows no typed answer: the owner "
                             "couldn't answer it")
        out["questions"].append({"id": qid, "text": text, "options": opts, "free": free})
    file = _text(fields, "file", False)
    if file:
        p = Path(os.path.expanduser(file))
        if not p.is_absolute():
            raise ValueError(f"file must be an absolute path, not {file!r}")
        if not p.is_file():
            raise ValueError(f"file {file} doesn't exist (or isn't a file)")
        file = str(p)
    out["file"] = file
    body = fields.get("body") or ""
    if not isinstance(body, str):
        raise ValueError("body must be Markdown text")
    out["body"] = body.strip()
    return out


def drop_copy(queue: Path, file: str) -> None:
    """Delete a worker's raised file, when it is a copy the hub made (attention_tools.py)."""
    path = Path(file or "/")
    if path.parent.parent == queue / FILES and ".." not in path.parts and path.is_file():
        path.unlink()


def scope_of(raiser: dict) -> str:
    return raiser.get("initiative") or ("manager" if raiser.get("role") == "manager" else "other")


def raise_item(queue: Path, fields: dict, raiser: dict,
               now: datetime.datetime | None = None, *, grant_folder: Path | None = None,
               action_fields: dict | None = None) -> tuple[str, bool]:
    """Write an item (raiser: raised_by, raised_by_desc, role, initiative, folder, session, hub_home,
    opened_by). The same scope and key updates the open item. Returns (its id, whether it is new).
    The assistant Discuss started for an item updates it without becoming its raiser: the answer
    still names the raiser to its initiative manager, and Discuss finds both."""
    if grant_folder is not None and (action_fields or grant_folder.is_dir()):
        clean = check(fields)
        may_update(queue, item_id(scope_of(raiser), clean["key"]), raiser)     # before its grant goes
        with action_grants.locked(grant_folder):
            action_grants.revoke(grant_folder, item_id(scope_of(raiser), clean["key"]))
            return _write_raised(queue, fields, raiser, now, action_fields=action_fields)
    return _write_raised(queue, fields, raiser, now)


def may_update(queue: Path, ident: str, raiser: dict) -> None:
    """Refuse a worker that would replace an open item it didn't raise.

    The owner's click would then answer other words than its raiser wrote. Managers may; so may the
    item's assistant.
    """
    if raiser.get("role") in (MANAGER_ROLE, IM_ROLE) or not path_of(queue, ident).is_file():
        return
    try:
        old, _ = load(queue, ident)
    except (ValueError, UnicodeDecodeError):
        return                                  # a broken file: replaced
    same = [(old.get(k) or "") == (raiser.get(k) or "") for k in ("raised_by", "session")]
    known = [bool(raiser.get(k)) for k in ("raised_by", "session")]
    nobody = all(same) and not any(known)       # two shells without an id: nothing to tell them apart
    if not (nobody or any(s and k for s, k in zip(same, known)) or is_assistant(old, raiser)):
        raise ValueError(f"{ident} is open and was raised by {old.get('raised_by') or 'another agent'}, not you: pick "
                         "another key, or ask your initiative manager to update it")


def _write_raised(queue: Path, fields: dict, raiser: dict, now: datetime.datetime | None, *,
                  action_fields: dict | None = None) -> tuple[str, bool]:
    clean = check(fields)
    body = clean.pop("body")
    id = item_id(scope_of(raiser), clean["key"])
    may_update(queue, id, raiser)
    path = path_of(queue, id)
    stamp = now_iso(now)
    created, new, old = stamp, True, {}
    if path.is_file():
        try:
            old, _ = loads(path.read_text(encoding="utf-8"))
            created, new = old.get("created") or stamp, False
        except (ValueError, UnicodeDecodeError):
            new = False                         # a broken file of the same id: replaced
    if old.get("policy_request"):
        raise ValueError(f"{id}: already an open pi permission request; pick another key")
    if not action_fields and is_assistant(old, raiser):
        raiser = old
    item = {**clean, "status": OPEN, "created": created, "updated": stamp,
            **{k: raiser.get(k, "") for k in RAISER if raiser.get(k)},
            **{k: old[k] for k in ASSISTANT if old.get(k)}}
    if action_fields:
        item.update(action_fields, action_revision=uuid.uuid4().hex)
    write(path, item, body)
    if old.get("file") != item.get("file"):
        drop_copy(queue, old.get("file") or "")
    return id, new


def is_assistant(item: dict, raiser: dict) -> bool:
    """The raiser is the item's assistant: its terminal, or its conversation resumed in another."""
    return bool((item.get("assistant") and raiser.get("raised_by") == item["assistant"])
                or (item.get("assistant_session") and raiser.get("session") == item["assistant_session"]))


# --- Markdown helpers ---------------------------------------------------------------------------------

FRONT_MATTER = re.compile(r"\A\ufeff?---[ \t]*\r?\n.*?^---[ \t]*\r?$\n?", re.S | re.M)


def strip_front_matter(text: str) -> str:
    """Markdown without a leading `---` block: rendered, it would be a setext heading of its fields."""
    return FRONT_MATTER.sub("", text, count=1)


def first_paragraph(body: str, limit: int = 600) -> str:
    """The first paragraph of prose: its lines up to a blank line, a list item or a heading."""
    lines: List[str] = []
    for line in body.splitlines():
        bare = line.strip()
        if not bare or re.match(r"([-*+]|\d+[.)]|#{1,6}|>|```)(\s|$)", bare):
            if lines:
                break
            if bare.startswith("#") or not bare:
                continue
            return ""                            # it starts with a list or a quote: no paragraph
        lines.append(bare)
    text = " ".join(lines)
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + " …"


# --- an initiative's space -----------------------------------------------------------------------------

def spaces_of(home: Path) -> Dict[str, str]:
    """initiative → its Herdr space, as cos names it: initiative.toml's `space`, else its name (the
    panel gives an initiative's badge its space's colour)."""
    import initiative as ini_lib
    out: Dict[str, str] = {}
    for name in ini_lib.names(home):
        try:
            out[name] = ini_lib.load(home, name).space or name
        except (OSError, ValueError):
            out[name] = name
    try:
        for name in instance.initiative_managers(home):
            out.setdefault(name, name)
    except (OSError, ValueError):
        pass
    return out


# --- decisions in an initiative manager's outbox ---------------------------------------------------

def from_decision(queue: Path, entry_path: Path, initiative: str, meta: Dict[str, str],
                  now: Optional[datetime.datetime] = None) -> Optional[str]:
    """Make the item for one outbox entry of kind decision, once (keyed on the file): its id, or
    None when it exists already (open or closed)."""
    key = ("decision-" + "-".join(re.findall(r"[a-z0-9]+", entry_path.stem.lower())))[:64].rstrip("-")
    id = item_id(initiative, key)
    if path_of(queue, id).exists() or any((queue / CLOSED).glob(f"{id}-*.md")):
        return None
    body = strip_front_matter(entry_path.read_text(encoding="utf-8")).strip()
    raise_item(queue, {"key": key, "kind": "decision", "title": meta["title"][:TITLE_MAX],
                       "about": first_paragraph(body) or f"{initiative}'s initiative manager asks for a decision.",
                       "decide": meta["title"], "body": body, "file": str(entry_path)},
               {"initiative": initiative, "role": "initiative-manager",
                "raised_by_desc": f"initiative manager of {initiative}", "source": str(entry_path)}, now)
    return id


# --- answering --------------------------------------------------------------------------------------

DONE = "Done."       # an error item's answer when the owner says only that it was done


def check_answer(item: dict, payload: dict, drop: bool = False) -> dict:
    """The owner's answer, checked against the item: {choice, answers, note}; raises ValueError."""
    if not isinstance(payload, dict):
        raise ValueError("the answer must be an object: {choice, answers, note}")
    extra = set(payload) - {"choice", "answers", "note"}
    if extra:
        raise ValueError(f"unknown field(s) in the answer: {', '.join(sorted(extra))}")
    note = payload.get("note") or ""
    if not isinstance(note, str):
        raise ValueError("note must be text")
    note = note.strip()
    if drop:
        return {"choice": "", "answers": {}, "note": note}
    options = item.get("options") or []
    choice = payload.get("choice") or ""
    if not isinstance(choice, str):
        raise ValueError("choice must be one of the options")
    if options and choice not in options:
        raise ValueError(f"choose one of: {', '.join(options)}" if not choice else
                         f"{choice!r} is not one of the options ({', '.join(options)})")
    if not options and choice:
        raise ValueError("this item has no options to choose from: write the answer in note")
    given = payload.get("answers") or {}
    if not isinstance(given, dict):
        raise ValueError("answers must be an object: question id -> answer")
    questions = {q["id"]: q for q in item.get("questions") or []}
    unknown = set(given) - set(questions)
    if unknown:
        raise ValueError(f"no question {', '.join(sorted(unknown))} in this item")
    answers = {}
    for qid, q in questions.items():
        value = given.get(qid, "")
        value = " ".join(value.split()) if isinstance(value, str) else None
        if value is None:
            raise ValueError(f"the answer to {qid} must be text")
        if not value:
            raise ValueError(f"{q['text']!r} ({qid}) has no answer")
        if value not in q["options"] and not q["free"]:
            raise ValueError(f"{qid}: answer one of {', '.join(q['options'])}")
        answers[qid] = value
    if not options and not questions and not note:
        if item.get("kind") != "error":
            raise ValueError("this item has no options or questions: write the answer in note")
        note = DONE         # an error asks for something to be done: answered with nothing, it was
    return {"choice": choice, "answers": answers, "note": note}


def answer_text(item: dict, answer: dict, status: str, by: str = "") -> str:
    """The answer in words: for the item's body and for the message to the agent. `by` is who
    decided (default: the item's decided_by, else the owner)."""
    by = by or item.get("decided_by") or OWNER
    if status == DROPPED:
        lines = ["Dropped: the owner doesn't want to act on it." if by == OWNER else f"Dropped by {by}."]
    else:
        lines = []
        if answer["choice"]:
            lines.append(f"Choice: {answer['choice']}")
        for q in item.get("questions") or []:
            lines.append(f"{' '.join(q['text'].split())} {answer['answers'][q['id']]}")
    if answer["note"]:
        lines.append(f"Note: {answer['note']}")
    if item.get("action"):
        lines.append(item.get("grant_result") or action_grants.NO_GRANT)
    return "\n".join(lines)


def close(queue: Path, item: dict, body: str, status: str, answer: dict, via: str, sent_to: str,
          now: Optional[datetime.datetime] = None, decided_by: str = OWNER, recorded_by: str = "",
          delivered: bool = True) -> Path:
    """Write the answer, who decided and whom it went to into the item and move it to closed/;
    returns where it is now. closed/ is the history a decision dispatcher learns from: it keeps
    both. `delivered` is when the answer reached its manager ("" while it waits in pending/)."""
    stamp = now or datetime.datetime.now()
    rec = {k: v for k, v in item.items() if k in FIELDS}
    rec.update({"status": status, "answered": now_iso(stamp), "answer": answer, "answered_via": via,
                "decided_by": decided_by, "sent_to": sent_to, "delivered": now_iso(stamp) if delivered else ""})
    if recorded_by:
        rec["recorded_by"] = recorded_by
    heading = ("Dropped" if status == DROPPED else "Answer" if decided_by == OWNER
               else f"Decided by {decided_by}")
    body = (body.rstrip() + "\n\n" if body.strip() else "") + \
        f"## {heading} ({now_iso(stamp)}, {via})\n\n" + \
        answer_text(item, answer, status, decided_by).replace("\n", "\n\n")
    dest = queue / CLOSED / f"{item['id']}-{stamp:%Y%m%d-%H%M%S}.md"
    n = 1
    while dest.exists():
        n += 1
        dest = queue / CLOSED / f"{item['id']}-{stamp:%Y%m%d-%H%M%S}-{n}.md"
    write(dest, rec, body)
    Path(item["path"]).unlink()
    drop_copy(queue, item.get("file") or "")
    return dest


# --- where an answer goes: always through a manager -------------------------------------------------
#
# Every answer (the panel's, one recorded from chat, a dispatcher's) goes to the item's initiative
# manager, or to the manager for an item of no initiative (or of an initiative without one), never
# straight to the agent that raised it. The message names that agent, whether it runs, its session
# and the item, so the manager relays the answer, resumes it, or briefs a worker (the
# attention-answer skill). When the initiative manager isn't running and the manager is, it goes to
# the manager now (`absent` names that initiative): the manager does what the answer says, or starts
# that initiative manager with it; the message's todo says which it looks like. When neither runs,
# the answer waits in pending/, and the first of the two whose session starts takes it: its hub
# (cos-mcp) puts it in, oldest first, once (a claim by rename, and a ledger entry in the spool). The
# attention_pending source tells the manager of one that has waited too long.

MANAGER_ROLE, IM_ROLE = "manager", "initiative-manager"     # hub.MANAGER, hub.INITIATIVE_MANAGER
SKILL = "attention-answer"
FILES = "files"             # in the queue: copies of what unattended workers raised, by initiative


def manager_for(home: Path, item: dict) -> Tuple[str, str]:
    """The manager an item's answer goes to: (role, initiative). Its initiative's initiative manager
    when the initiative has one (initiatives/<i>/manager.toml); else the manager."""
    ini = item.get("initiative") or ""
    if ini and ini in instance.initiative_managers(home):
        return IM_ROLE, ini
    return MANAGER_ROLE, ""


_SAID = (
    (re.compile(r"Granted by the owner"), "Allowed, once."),
    (re.compile(r"No: the owner did not allow"), "Not allowed: the agent is told."),
    (re.compile(r"Its hub sends it to .+?'s Claude Code"), "The waiting agent gets it now."),
    (re.compile(r"Not sent: you are"), "Recorded."),
    (re.compile(r"(\S{1,100}?)'s initiative manager isn't running"),
     "{0}'s manager isn't running: it gets this when it starts."),
    (re.compile(r"the manager isn't running"), "The manager isn't running: it gets this when it starts."),
    (re.compile(r"Sent to \S+ \(initiative manager of (\S+?)[,)]"), "Sent to {0}'s manager."),
    (re.compile(r"Sent to \S+ \(the manager[,)]"), "Sent to the manager."),
)


def said(text: str) -> str:
    """Return the answer's result in a few plain words, for the owner's panel.

    What became of it and who has it now, without file paths; the full text stays for agents and the CLI.
    """
    first = "Dropped." if text.startswith(DROPPED) else "Answered."
    for pattern, words in _SAID:
        found = pattern.search(text)
        if found:
            return f"{first} {words.format(*found.groups())}"
    return first


def whose(role: str, initiative: str) -> str:
    return f"{initiative}'s initiative manager" if role == IM_ROLE else "the manager"


def route(home: Path, item: dict, herdr):
    """Whom the answer goes to, now: (the running manager it is for, or None; the live agents, or
    None without Herdr; why nobody, or "")."""
    import hub
    from herdr import HerdrError
    role, ini = manager_for(home, item)
    if not herdr.available():
        return None, None, "Herdr isn't on PATH"
    try:
        d = hub.discover(herdr, home)
    except (HerdrError, OSError, ValueError) as exc:
        return None, None, f"Herdr: {exc}"
    target = d.initiative_manager(ini) if role == IM_ROLE else d.manager()
    return target, d, "" if target is not None else f"{whose(role, ini)} isn't running"


def raised_by_it(item: dict, role: str, initiative: str, to: str) -> bool:
    """The manager the answer goes to raised the item itself: by its id, or by its role and
    initiative (an outbox decision; an item it raised in a session it has restarted since)."""
    if item.get("raised_by") and item["raised_by"] == to:
        return True
    return item.get("role") == role and (item.get("initiative") or "") == initiative


def open_id(record: dict) -> str:
    """The id a closed record had while it was open."""
    m = CLOSED_NAME.fullmatch(record.get("id", ""))
    return m.group(1) if m else record.get("id", "")


IM_KINDS = {"merge": "a merge", "approve": "a permission it asked for", "decision": "a decision it asked for"}


def start_im(initiative: str) -> str:
    return f"`cos run {initiative} manager`, or the hub's `start` {initiative} with words [\"manager\"]"


def absent_todo(record: dict, initiative: str, mine: bool, raiser: str, live, drop: bool) -> str:
    """What the manager does with an answer for `initiative`'s initiative manager, which isn't
    running: which case it looks like, when the item tells (the attention-answer skill)."""
    im = f"{initiative}'s initiative manager"
    head = f"This answer is for {im}, which isn't running, so it came to you. "
    start = (f"start {im} with the task ({start_im(initiative)}) and send it this answer, word for word, "
             f"once it runs (the {SKILL} skill). Never change the answer.")
    if raiser and record.get("recorded_by") == raiser:
        return head + (f"{raiser} recorded this answer itself, from the owner's chat with it: it has it. "
                       "Nothing to relay; take it into your records.")
    if drop:
        return head + (f"A drop: nothing to start. Close what waited on it, journal it (the {SKILL} skill); "
                       f"{im} sees it in its Attention history.")
    if raiser and live is not None:
        return head + (f"It looks like yours to do: relay it to {raiser}, which runs, with send (kind answer), "
                       f"as the {SKILL} skill says. Never change the answer.")
    kind = IM_KINDS.get(record.get("kind") or "")
    if mine or kind:
        why = f"{kind}" if kind else "it raised the item itself"
        return head + f"It looks like work for {im} ({why}): " + start
    return head + (f"Load the {SKILL} skill. When the work is yours (file a ticket, tell an agent, a small "
                   f"action), do what the answer says. When it needs {im} (its branch, its board, its "
                   "agents' context), " + start)


def decider(record: dict) -> Tuple[str, str, str]:
    """Who decided a closed record, three ways: (the message's opening, its from_desc, kind of
    decider: owner, shell or dispatcher)."""
    decided_by = record.get("decided_by") or OWNER
    if decided_by == OWNER:
        return "The owner", "the owner, through Attention", "owner"
    if record.get("answered_via") == CLI:
        return (f"Not the owner: {decided_by}, from a shell, without the panel's click,",
                f"{decided_by}, through Attention's CLI: not the owner", "shell")
    return (f"{decided_by} (Attention's decision dispatcher, for the owner)",
            f"{decided_by}, for the owner, through Attention's decision dispatcher", "dispatcher")


def answer_message(record: dict, to: str, role: str, initiative: str, d=None, absent: str = "") -> dict:
    """The hub message that takes an answer (a closed record, with its `id` and `path`) to the
    manager it is for: the answer, who raised the item (running now or not, its session), and
    what to do with it. `d`, the live agents, says who runs; None when Herdr can't tell.
    `absent` is the initiative whose initiative manager the answer is for when it isn't running
    and the manager takes it instead (`role` is then the manager's)."""
    status = record.get("status", ANSWERED)
    drop = status == DROPPED
    who, from_desc, _ = decider(record)
    raiser = record.get("raised_by") or ""
    desc = record.get("raised_by_desc") or ""
    session = record.get("session") or ""
    mine = raised_by_it(record, IM_ROLE, absent, "") if absent else raised_by_it(record, role, initiative, to)
    live = d.get(raiser) if d is not None and raiser else None
    if mine and absent:
        by = f"{absent}'s initiative manager, which isn't running"
        by += f"; its session {session}" if session else ""
    elif mine:
        by = "you."
    elif raiser:
        state = ("running now" if live is not None else "which has ended" if d is not None
                 else "running or not: Herdr can't tell")
        by = f"{raiser} ({live.describe() if live is not None else desc or 'an agent'}), {state}"
        by += f"; its session {session}" if session else "; no session id, so it can't be resumed"
    else:
        by = "no agent that is running: " + (desc or "it was raised without the hub")
        if record.get("source"):
            by += f", from {record['source']}"
    if absent:
        todo = absent_todo(record, absent, mine, raiser, live, drop)
    elif mine:
        todo = "You raised it: act on it, within what it asked (the attention-answer skill)."
    elif raiser and record.get("recorded_by") == raiser:
        todo = (f"{raiser} recorded this answer itself, from the owner's chat with it: it has it. "
                "Nothing to relay; take it into your records.")
    elif raiser:
        todo = (f"Load the {SKILL} skill and follow it: relay this answer to {raiser} with send (kind "
                "answer) while it runs; if it has ended, resume it, brief a worker, or do it yourself. "
                "Never change the answer.")
    else:
        todo = (f"Load the {SKILL} skill and follow it: nobody waits for this answer, so brief a worker "
                "or do it yourself, within what the item asked.")
    words = answer_text(record, record.get("answer") or {"choice": "", "answers": {}, "note": ""}, status)
    key = record.get("key") or open_id(record).partition(".")[2]
    body = (f"{who} {'dropped' if drop else 'answered'} “{record.get('title', '')}” in Attention.\n\n{words}\n\n"
            f"Raised by: {by}\nThe item: {open_id(record)} (key {key}), answered in {record['path']}\n\n{todo}")
    return {"from": OWNER, "to": to, "from_desc": from_desc,
            "kind": "dropped" if drop else "answer", "title": record.get("title", ""), "body": body, "file": "",
            "sent": now_iso()}


def respond(home: Path, queue: Path, id: str, payload: dict, drop: bool, via: str, herdr, spool,
            recorder: str = "", now: Optional[datetime.datetime] = None, decided_by: str = OWNER,
            panel_token: str = "", panel_token_path: Path | None = None, *, grant_result: str = "") -> str:
    """The one way an answer comes back, from the panel, from chat, or from the decision dispatcher.
    It goes to the item's manager, never directly to the raiser. The `recorder` in chat is not sent its own answer.
    `decided_by` is who decided: the owner, or what a dispatcher names. A permission prompt the
    hub relayed (an item with `relay`) is answered only with the panel's token, and its answer
    goes back to Claude Code as the prompt's verdict (answer_relay). A pi permission request also
    needs the panel's token, but its answer can grant exactly one retry instead (answer_policy)."""
    item, body = load(queue, id)
    if item.get("relay") or item.get("waiting"):
        return answer_relay(queue, item, body, payload, drop, via, spool, panel_token, now)
    if item.get("policy_request") and (out := answer_policy(home, id, herdr, spool,
            submitted=_PolicyAnswer(queue, payload, drop, via, panel_token, now, panel_token_path))):
        return out
    item.update({"grant_result": grant_result} if grant_result else {})
    answer, status = check_answer(item, payload, drop), (DROPPED if drop else ANSWERED)
    role, ini = manager_for(home, item)
    target, d, why = route(home, item, herdr)
    absent = ""                                  # the initiative whose initiative manager isn't running
    if target is None and role == IM_ROLE and d is not None:
        target = d.manager()
        if target is None:
            why = f"neither {whose(role, ini)} nor the manager is running"
        else:
            absent = ini
    instead = f", for {whose(role, ini)}, which isn't running" if absent else ""
    if target is not None and recorder and target.id == recorder:
        sent_to, send = f"{target.id} ({target.describe()}, recorded it{instead})", False
    elif target is not None:
        sent_to, send = f"{target.id} ({target.describe()}{instead})", True
    else:
        sent_to, send = f"{whose(role, ini)}, pending ({why}): the first manager to start gets it", False
    closed = close(queue, item, body, status, answer, via, sent_to, now, decided_by, recorder,
                   delivered=target is not None)
    record, _ = loads(closed.read_text(encoding="utf-8"))
    record["id"], record["path"] = closed.stem, str(closed)
    raiser = item.get("raised_by") or ""
    if raiser and (raiser == recorder or raised_by_it(item, role, ini, "" if absent or target is None else target.id)):
        raiser = ""                              # nobody to relay it to
    if target is None:
        path = keep_pending(queue, closed, role, ini)
        later = (f"the first of {whose(role, ini)} and the manager to start gets it" if role == IM_ROLE
                 else "its hub delivers it when its session starts")
        return f"{status}: {closed}. {whose(role, ini)} isn't running ({why}): the answer waits in {path}, and {later}"
    if not send:
        if absent:
            return (f"{status}: {closed}. Not sent: you are the manager and recorded it, and {whose(role, ini)} "
                    f"isn't running: act on it, or start it with the answer (the {SKILL} skill)")
        relay = f"; relay it to {raiser}, which raised it (the {SKILL} skill)" if raiser else ""
        return f"{status}: {closed}. Not sent: you are {whose(role, ini)} and recorded it{relay}"
    if absent:
        deliver(home, herdr, spool, target, answer_message(record, target.id, MANAGER_ROLE, "", d, absent=absent))
        return f"{status}: {closed}. Sent to {sent_to}"
    deliver(home, herdr, spool, target, answer_message(record, target.id, role, ini, d))
    return f"{status}: {closed}. Sent to {sent_to}" + (f", which relays it to {raiser}" if raiser else "")


def deliver(home: Path, herdr, spool, agent, msg: dict) -> None:
    """Queue a message for an agent; one that doesn't listen on a channel has it typed in now, when
    it is the first waiting (else a hub server types it in later, in order)."""
    import hub
    from herdr import HerdrError
    path = spool.put(agent.id, msg)
    if not agent.listens:
        box = sorted(p for p in path.parent.iterdir() if p.suffix == ".json" and not p.name.startswith("."))
        if box and box[0] == path:
            try:
                hub.Dispatcher(herdr, home, spool).type_out({agent.id: [path]}, hub.discover(herdr, home))
            except HerdrError:
                pass                             # left in the spool: a hub server types it in later


# --- Claude Code's permission prompts, relayed --------------------------------------------------------
#
# A session's hub (cos-mcp, a Claude Code channel) declares Claude Code's permission relay. When the
# session stops at a permission prompt (a tool call an `ask` rule holds), Claude Code sends the hub
# the request, and the hub raises it here as an item: kind approve, the exact command, Allow and
# Deny, keyed by the request (`permission-<id>`; agents can't raise or update such a key). The
# owner's click is written as a verdict for that hub (VERDICTS in the spool), which sends it to
# Claude Code: the click answers the prompt itself. It never goes to a manager to relay.
#
# Only the panel's click counts. The panel passes a token read from a file in Herdr's home (TOKEN,
# made by install-mod), which agents are denied reading; an answer without it (an agent's `answer`,
# the CLI run by hand) never decides a relayed prompt. The verdict carries an HMAC of the token, so
# the hub that sends it checks it too. All of it runs as the owner's Unix user: it raises the bar
# for an agent, it isn't proof (docs/design/attention.md, "Permission prompts").

RELAY_PREFIX = "permission-"
POLICY_PREFIX = "pi-permission-"
REQUEST_ID = re.compile(r"[a-km-z]{5}")          # Claude Code's: five lowercase letters, never l
ALLOW, DENY = "Allow", "Deny"
TOKEN = "cos-panel-token"                        # in Herdr's home: what the panel shows it is the panel
VERDICTS = "verdicts"                            # in the hub's spool: <pid of the hub>/<request>.json
PREVIEW_MAX = 4000                               # what the item shows of the call (Claude Code caps it)
MERGE = re.compile(r"\bgh\s+pr\s+merge\b([^\n;&|]*)")


RELAY_DEFAULT = ["Bash(gh pr merge *)"]          # manager.toml [attention] relay, when it says none
RULE = re.compile(r"([A-Za-z][A-Za-z0-9_]*)(?:\((.+)\))?")
COMMAND = re.compile(r'"command"\s*:\s*"((?:[^"\\]|\\.)*)')


def relay_rules(home: Path) -> List[str]:
    """The permission prompts to relay, as rules in Claude Code's syntax: manager.toml's `[attention]
    relay`, RELAY_DEFAULT when it says none, [] (off) for an empty list. ValueError on a bad one."""
    import flat_toml
    path = home / "manager.toml"
    section = (flat_toml.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}).get("attention", {})
    if not isinstance(section, dict):
        raise ValueError("[attention] must be a section")
    rules = section.get("relay", RELAY_DEFAULT)
    if not isinstance(rules, list):
        raise ValueError(f'[attention] relay must be a list, like relay = ["Bash(gh pr merge *)"], not {rules!r}')
    for rule in rules:
        m = RULE.fullmatch(rule.strip())
        if not m or (m.group(2) is not None and m.group(1) != "Bash"):
            raise ValueError(f"[attention] relay: {rule!r}: a tool's name (Write), or Bash(<command pattern>)")
    return [r.strip() for r in rules]


def call_command(preview: str) -> str:
    """The shell command in a Bash call's input_preview (JSON-shaped, perhaps cut short); the text
    itself when it has none."""
    try:
        data = json.loads(preview)
        if isinstance(data, dict) and isinstance(data.get("command"), str):
            return data["command"]
    except ValueError:
        pass
    m = COMMAND.search(preview or "")
    if m:
        try:
            return json.loads(f'"{m.group(1)}"')
        except ValueError:
            return m.group(1)
    return preview or ""


def bash_matches(pattern: str, command: str) -> bool:
    """One command against a Bash rule's pattern: `*` is anything; a trailing ` *` (or `:*`) also
    matches the command with no arguments. Spaces are compared folded."""
    pattern, command = " ".join(pattern.split()), " ".join(command.split())
    if pattern.endswith(":*"):
        pattern = pattern[:-2] + " *"
    tail = pattern.endswith(" *")
    parts = [re.escape(p) for p in (pattern[:-2] if tail else pattern).split("*")]
    return re.fullmatch(".*".join(parts) + ("(?: .*)?" if tail else ""), command, re.S) is not None


def relay_match(rules: List[str], tool: str, preview: str) -> str:
    """The first rule a call matches ("" for none). A Bash rule matches when any part of a compound
    command does, as an ask rule does."""
    for rule in rules:
        m = RULE.fullmatch(rule)
        if not m or m.group(1) != tool:
            continue
        if m.group(2) is None:
            return rule
        if any(bash_matches(m.group(2), part) for part in SEPARATOR.split(call_command(preview)) if part.strip()):
            return rule
    return ""


def token_path(herdr: Optional[Path] = None) -> Path:
    return (herdr or herdr_home()) / TOKEN


def make_token(path: Optional[Path] = None) -> Path:
    """The panel's token, made once (owner-only, never printed); where it is."""
    path = path or token_path()
    if path.parent.is_dir() and not path.exists():
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            return path
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(secrets.token_hex(32) + "\n")
    return path


def read_token(path: Optional[Path] = None) -> str:
    try:
        return (path or token_path()).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def panel_ok(given: str, path: Optional[Path] = None) -> bool:
    """`given` is the panel's token. False when there is none to compare with."""
    token = read_token(path)
    return bool(token and given) and hmac.compare_digest(token, given.strip())


def verdict_mac(token: str, pid: int, request_id: str, behavior: str) -> str:
    return hmac.new(token.encode(), f"{pid}:{request_id}:{behavior}".encode(), hashlib.sha256).hexdigest()


def verdict_dir(spool_root: Path, pid: int) -> Path:
    return spool_root / VERDICTS / str(pid)


def merge_pr(command: str) -> str:
    """The PR a `gh pr merge` command merges (its number), or ""."""
    m = MERGE.search(command or "")
    if not m:
        return ""
    found = re.search(r"/pull/(\d+)|(?:^|\s)#?(\d+)(?=[\s\"'}]|$)", m.group(1))
    return (found.group(1) or found.group(2)) if found else ""


def merge_item(queue: Path, scope: str, raiser: dict, pr: str) -> Optional[dict]:
    """The open merge item for PR `pr` that the same agent raised (its terminal, or its role and
    initiative when it has none), when there is exactly one: the relayed prompt replaces it."""
    if not pr:
        return None
    named = re.compile(rf"(?:#|/pull/|\bPR\s+){pr}\b", re.I)
    found = []
    for i in items(queue):
        if i.get("error") or i.get("kind") != "merge" or i.get("relay") or not i["id"].startswith(scope + "."):
            continue
        same = (i.get("raised_by") == raiser.get("raised_by") if raiser.get("raised_by") else
                i.get("role") == raiser.get("role"))
        _, body = load(queue, i["id"])
        if same and any(named.search(t or "") for t in (i.get("title"), i.get("about"), i.get("decide"), body)):
            found.append(i)
    return found[0] if len(found) == 1 else None


def raise_relay(queue: Path, request: dict, raiser: dict, pid: int,
                now: Optional[datetime.datetime] = None) -> Tuple[str, str]:
    """The item for one permission request ({request_id, tool_name, description, input_preview}) of
    the session whose hub is `pid`: (its id, the id of the merge item it replaced, or "")."""
    rid = request.get("request_id") if isinstance(request.get("request_id"), str) else ""
    if not REQUEST_ID.fullmatch(rid):
        raise ValueError(f"request_id {rid!r} is not Claude Code's (five letters a-z, no l)")
    tool = " ".join(str(request.get("tool_name") or "a tool").split())[:60]
    what = " ".join(str(request.get("description") or "").split())
    call = str(request.get("input_preview") or "").strip()[:PREVIEW_MAX]
    who = raiser.get("raised_by_desc") or "an agent"
    if raiser.get("raised_by"):
        who += f" ({raiser['raised_by']})"
    runs = re.findall(r"`{3,}", call)
    fence = "`" * (max(map(len, runs)) + 1 if runs else 3)
    shown = f"**{tool}**" + (f": {what}" if what else "") + f"\n\n{fence}\n{call or '(nothing shown)'}\n{fence}"
    scope = scope_of(raiser)
    id = item_id(scope, RELAY_PREFIX + rid)
    stamp = now_iso(now)
    old = merge_item(queue, scope, raiser, merge_pr(call)) if tool == "Bash" else None
    item = {"key": RELAY_PREFIX + rid, "kind": "approve",
            "title": " ".join(f"Allow {tool}: {what or call or 'this call'}".split())[:TITLE_MAX],
            "about": f"Claude Code in {who} stopped at a permission prompt and asks you.",
            "decide": "Let it run exactly the call below, once? Allow runs it; Deny refuses it, and the agent is told.",
            "recommendation": "", "options": [ALLOW, DENY], "questions": [], "file": "",
            "status": OPEN, "created": stamp, "updated": stamp,
            **{k: raiser.get(k, "") for k in RAISER if raiser.get(k)},
            "relay": {"request_id": rid, "pid": pid, "terminal": raiser.get("raised_by", ""), "tool": tool}}
    body = shown
    if old is not None:
        _, old_body = load(queue, old["id"])
        item.update(title=old["title"], recommendation=old.get("recommendation") or "", replaces=old["id"],
                    about=f"{old.get('about') or ''}\n\nIt is running the merge now: Claude Code stopped at its "
                          f"permission prompt, and your answer here answers that prompt.".strip())
        body = shown + (f"\n\n{old_body}" if old_body else "")
    write(path_of(queue, id), item, body)
    if old is not None:
        _, old_body = load(queue, old["id"])
        close(queue, old, old_body, DROPPED,
              {"choice": "", "answers": {}, "note": f"Replaced by {id}: the permission prompt for the merge itself."},
              "replaced", f"nobody: {id} took its place", now, decided_by="hub")
    return id, old["id"] if old is not None else ""


def answer_waiting(queue: Path, item: dict, body: str, answer: dict, via: str) -> str:
    """Close an item its hub raised for an agent stopped at a dialog; tell nobody.

    The agent waits for its terminal, not for an answer here (core/lib/hubtools/relay.py).
    """
    closed = close(queue, item, body, answer["status"], answer["answer"], via,
                   "nobody: the agent waits for its terminal, not for an answer here")
    return f"{answer['status']}: {closed}. Sent to nobody: answer the agent in its terminal (Discuss shows it)"


def answer_relay(queue: Path, item: dict, body: str, payload: dict, drop: bool, via: str, spool,
                 panel_token: str, now: Optional[datetime.datetime] = None) -> str:
    """The owner's click on a relayed prompt: closed, and its verdict left for the hub that raised
    it. Refused without the panel's token."""
    if item.get("waiting"):
        note = str(payload.get("note") or "") if isinstance(payload, dict) else ""
        answer = {"choice": "", "answers": {}, "note": note}
        return answer_waiting(queue, item, body, {"status": DROPPED if drop else ANSWERED, "answer": answer}, via)
    relay = item["relay"]
    who = relay.get("terminal") or "its agent"
    if not panel_ok(panel_token):
        raise ValueError(f"{item['id']} is a permission prompt from {who}'s Claude Code: only the owner's click "
                         "in the Attention panel answers it (or the prompt in that terminal). An agent's `answer`, "
                         "or the CLI without the panel's token, never does")
    answer = check_answer(item, payload, drop)
    behavior = "allow" if not drop and answer["choice"] == ALLOW else "deny"
    pid, rid = int(relay.get("pid") or 0), relay["request_id"]
    folder = verdict_dir(spool.root, pid)
    folder.mkdir(parents=True, exist_ok=True)
    closed = close(queue, item, body, DROPPED if drop else ANSWERED, answer, via,
                   f"{who}'s Claude Code, as the prompt's verdict: {behavior}", now)
    tmp = folder / f".tmp-{rid}.json"
    tmp.write_text(json.dumps({"request_id": rid, "behavior": behavior, "item": str(closed),
                               "mac": verdict_mac(read_token(), pid, rid, behavior)}), encoding="utf-8")
    os.replace(tmp, folder / f"{rid}.json")
    return f"{behavior}: {closed}. Its hub sends it to {who}'s Claude Code as the prompt's answer"


def raise_policy(queue: Path, request: dict, denial: dict, action: str, effect: str, note: str,
                 now: datetime.datetime) -> str:
    """A pi request needs the owner's click, not the decision dispatcher."""
    name = denial["initiative"]
    who = "its initiative manager" if denial["role"] == IM_ROLE else "an agent"
    call = json.dumps(denial["call"], ensure_ascii=False)
    command = denial["call"]["input"].get("command")
    note = " ".join(note.split())
    if ("`" in note or call in note or isinstance(command, str) and command and
            " ".join(command.split()) in note):
        raise ValueError("describe the purpose and effect in plain words; the call is already in Details")
    title = f"{name}: {who} wants to {action or 'run a blocked action'}"
    about = f"{who.capitalize()} needs this action to continue work on {name}."
    about = (note or about) + (f" {effect}" if effect else " Approval covers this action only.")
    key = POLICY_PREFIX + request["id"]
    id = item_id(name, key)
    path = path_of(queue, id)
    if not path.exists():
        fence = "`" * max([3, *(len(run) + 1 for run in re.findall(r"`{3,}", call))])
        write(path, dict(key=key, title=title[:TITLE_MAX], kind="approve", status=OPEN, initiative=name,
                         role=denial["role"], raised_by=denial["agent"], raised_by_desc=who,
                         created=now_iso(now), updated=now_iso(now), about=about,
                         decide="Allow this action once?", options=["Allow once", "Not yet"],
                         policy_request={"id": request["id"], "call": request["identity"][-1]}),
              f"## Details\n\n{fence}\n{call}\n{fence}")
    return id


class _PolicyAnswer(typing.NamedTuple):
    queue: Path
    payload: dict
    drop: bool
    via: str
    token: str
    now: datetime.datetime | None
    token_path: Path | None


def answer_policy(home: Path, item_id_value: str, herdr: Herdr, spool: Spool, *, submitted: _PolicyAnswer) -> str:
    """Answer only the recorded Pi call while its requesting session is current."""
    import policy

    queue, payload, drop, via, token, now, panel_token_path = submitted
    if not drop and (via != "panel" or not panel_ok(token, panel_token_path)):   # a drop grants nothing
        raise ValueError(f"{item_id_value}: only the owner's click in the Attention panel answers this request")
    now = now or datetime.datetime.now().astimezone()
    with policy.request_lock(spool.root):
        item, body = load(queue, item_id_value)
        ref = item["policy_request"]
        request = policy.record(spool.root, "requests", ref["id"])
        if not request or request["state"] != "pending" or request["reviewer_role"] != OWNER:
            if drop:   # it ended without the owner: dropped like any item ("" sends it on), nothing granted
                return ""
            raise ValueError("this request is no longer waiting for the owner: Drop clears it")
        denial = policy.record(spool.root, "denials", request["denial"])
        if (not denial or denial["home"] != str(home.resolve()) or item["initiative"] != denial["initiative"] or
                policy.request_identity(denial) != request["identity"] or request["identity"][-1] != ref["call"] or
                item_id_value != item_id(denial["initiative"], POLICY_PREFIX + request["id"])):
            raise ValueError("this item does not match the blocked call")
        try:
            ended = (not policy.same_request_session(spool.root, denial) or
                     denial["agent"] not in herdr.snapshot().live)
        except HerdrError as exc:
            raise ValueError(f"Could not check the requesting Pi session: {exc}") from None
        if ended:
            policy.retire_request(home, spool.root, request, denial, now)
            return f"{request['id']} expired: {policy.SESSION_ENDED}"
        answer = check_answer(item, payload, drop)
        allowed = not drop and answer["choice"] == "Allow once"
        if allowed:
            until = policy.grant_owner(home, denial, request["id"], token.strip(), now)
            text = f"Granted by the owner for this exact call once, until {until}: run it again."
        else:
            text = "No: the owner did not allow this call."
        if answer["note"]:
            text += f"\n\n{answer['note']}"
        who = denial["agent"]
        closed = close(queue, item, body, DROPPED if drop else ANSWERED, answer, via, who, now)
        request.update(state="grant" if allowed else "deny", decided_by=OWNER, decided=now.timestamp(),
                       note=answer["note"], scope="once")
        policy.save_record(spool.root, "requests", request)
        policy.reply_to_request(spool, denial, request["id"], text)
    return f"{closed}: {text}"


def withdraw(queue: Path, id: str, why: str, now: Optional[datetime.datetime] = None) -> Optional[Path]:
    """Take a relayed prompt off the list without a verdict (answered in the terminal, its session
    ended): dropped, sent to nobody. None when it isn't open any more."""
    try:
        item, body = load(queue, id)
    except (ValueError, UnicodeDecodeError):
        return None
    return close(queue, item, body, DROPPED, {"choice": "", "answers": {}, "note": why}, "hub",
                 "nobody: no verdict was needed", now, decided_by="hub")


# --- pending: an answer whose manager wasn't running -------------------------------------------------

def pending_dir(queue: Path) -> Path:
    return queue / PENDING


def keep_pending(queue: Path, closed: Path, role: str, initiative: str) -> Path:
    """Keep an answer for its manager until its session starts: one small file, named so that the
    names sort oldest first."""
    folder = pending_dir(queue)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{time.time_ns()}-{closed.stem}.json"
    tmp = folder / f".tmp-{path.name}"
    tmp.write_text(json.dumps({"for": role, "initiative": initiative, "item": str(closed), "queued": now_iso()},
                              ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)
    return path


def pending(queue: Path) -> List[dict]:
    """The answers waiting, oldest first: each {for, initiative, item, queued, name, path}. A file
    that can't be read is listed with its `error`."""
    folder = pending_dir(queue)
    if not folder.is_dir():
        return []
    out = []
    for path in sorted(folder.glob("*.json")):
        if path.name.startswith("."):
            continue
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(entry, dict) or entry.get("for") not in (MANAGER_ROLE, IM_ROLE) or not entry.get("item"):
                raise ValueError("not a pending answer")
        except (OSError, ValueError) as exc:
            entry = {"error": str(exc)}
        entry.update(name=path.name, path=str(path))
        out.append(entry)
    return out


def take_pending(home: Path, role: str, initiative: str, me: str, spool, d=None,
                 now: Optional[datetime.datetime] = None, absent=()) -> List[str]:
    """Put the answers kept for this manager (role, initiative) into its own mailbox in the spool,
    oldest first, each once (its hub then pushes them into the session), and note in each item whom
    it reached. `me` is the manager's terminal; `d`, the live agents, if known. `absent` (the
    manager only): initiatives whose initiative manager isn't running, whose answers the manager
    takes too, as answers it acts on or hands over (answer_message's `absent`). Each answer is
    claimed by a rename, so of a manager and an initiative manager starting together only one gets
    it. The items' paths."""
    queue = queue_dir(home)
    absent = set(absent) if role == MANAGER_ROLE else set()
    mine = [p for p in pending(queue) if not p.get("error") and (
        (p["for"] == role and (p.get("initiative") or "") == (initiative if role == IM_ROLE else ""))
        or (p["for"] == IM_ROLE and (p.get("initiative") or "") in absent))]
    done = []
    for entry in mine:
        path = Path(entry["path"])
        claimed = path.with_name(f".claim-{os.getpid()}-{path.name}")
        try:
            os.rename(path, claimed)            # another session of the same manager may race us
        except FileNotFoundError:
            continue
        closed = Path(entry["item"])
        try:
            record, body = loads(closed.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            print(f"attention: pending answer {path.name}: {closed} can't be read ({exc}); dropped",
                  file=sys.stderr)
            claimed.unlink()
            continue
        record.update(id=closed.stem, path=str(closed))
        if spool.mark(f"attention-pending:{path.name}"):
            other = entry["initiative"] if entry["for"] != role else ""
            spool.put(me, answer_message(record, me, role, initiative, d, absent=other))
            what = f"{me} ({whose(role, initiative)})" if d is None or d.get(me) is None else \
                f"{me} ({d.get(me).describe()})"
            what += f", for {whose(IM_ROLE, other)}, which wasn't running" if other else ", when it started"
            write(closed, {**{k: v for k, v in record.items() if k in FIELDS},
                           "sent_to": what, "delivered": now_iso(now)}, body)
            done.append(str(closed))
        claimed.unlink()
    return done


# --- discuss ----------------------------------------------------------------------------------------

def discuss(home: Path, queue: Path, id: str, herdr, spool, into: Optional[Tuple[str, str]] = None,
            below: str = "", sleep=time.sleep, clock=time.monotonic, spawn=None, wall=time.time) -> dict:
    """What Discuss does: make sure the item has a live owner, then bring it below the Attention pane.
    In this order:

    1. The agent that raised it still runs: it is told which item the owner opened and how to change
       it, and, given `into` (the space and tab ids of the Attention pane's tab) and `below` (that
       pane's id), its terminal moves into that tab, below the pane: {"moved": its id, ...}; any
       other agent Discuss put there goes home first. Already in that tab of its own: it stays and
       is focused, {"here": its id, ...}. Without `into`, or when the move fails: {"show": its id,
       ...} (the panel shows it in a window; "why" says why it didn't move).
    2. Its initiative manager raised it and runs under another id (it restarted since): that one is
       told and brought, the same way; never its old conversation resumed as a second one.
    3. Its initiative manager raised it and is down: a light start (`cos run <i> manager --light`:
       the initiative manager in tab 1 of its space, nothing it needs; the space_by part first when
       that builds the space and it isn't open), in the background, and {"starting": the
       initiative, "services": that part or ""} at once. The panel asks again until case 2 brings
       it. When it can't start: the assistant (5), with "why".
    4. Any other agent that raised it has ended: its conversation is resumed below the pane (right
       of the focused one without `below`), {"opened": the new terminal}, and closed when the
       discussion ends.
    5. Nobody to bring or resume (the item was made from a file, raised without the hub, its agent
       ended without a session id, or its launcher refuses --resume): an
       assistant is started in the item's initiative, briefed on it, in the same place,
       {"opened": ..., "assistant": "new"}; the next Discuss resumes it ("resumed"), or brings it
       while it runs ("running").
    What can't work: {"error": what to do}. `spawn` and `wall` stand in for the light start's
    process and the time, in the tests."""
    import hub
    from herdr import HerdrError
    item, _ = load(queue, id)
    if not herdr.available():
        return {"error": "Herdr isn't on PATH"}
    try:
        d = hub.discover(herdr, home)
    except (HerdrError, OSError, ValueError) as exc:
        return {"error": f"Herdr: {exc}"}
    running = d.get(item["raised_by"]) if item.get("raised_by") else None
    if running is not None:
        if herdr.labels_of(running.id).get(TOLD) != id and not (item.get("relay") or item.get("waiting")):  # a dialog
            tell_raiser(spool, herdr, running, item)
        return bring(herdr, running, item["title"], into, below, sleep, clock)
    name = item.get("initiative") or ""
    by_im = bool(name) and item.get("role") == IM_ROLE
    if by_im:
        im = d.initiative_manager(name)
        if im is not None:
            light = start_path(queue, name).is_file()
            clear_start(queue, name)
            if herdr.labels_of(im.id).get(TOLD) != id:
                tell_raiser(spool, herdr, im, item, note=again_note(name, light))
            return bring(herdr, im, item["title"], into, below, sleep, clock)
    helper = d.get(item["assistant"]) if item.get("assistant") else None
    if helper is not None and herdr.labels_of(helper.id).get(ASSISTANT_LABEL) == id:
        return {**bring(herdr, helper, item["title"], into, below, sleep, clock), "assistant": "running"}
    if by_im:
        out = light_start(home, queue, item, herdr, spawn or spawn_light, wall)
        if "starting" in out:
            return out
        return assistant(home, queue, item, d, herdr, spool, into, below, sleep, clock, gone=out["why"])
    if not item.get("session"):
        return assistant(home, queue, item, d, herdr, spool, into, below, sleep, clock)
    try:
        argv, folder = resume_argv(home, item)
    except NoResume as exc:
        gone = f"{item.get('raised_by') or 'its agent'} has ended, and {exc}"
        return assistant(home, queue, item, d, herdr, spool, into, below, sleep, clock, gone=gone)
    except (OSError, ValueError) as exc:
        return {"error": str(exc)}
    try:
        address = open_below(herdr, argv, folder, f"discuss: {item['title']}", into, below, sleep, clock)
    except Ended as exc:
        return {"error": f"Its conversation didn't start: {exc}"}
    except HerdrError as exc:
        return {"error": f"Herdr: {exc}"}
    return {"opened": address, "argv": argv, "folder": str(folder)}


class NoResume(ValueError):
    """The launcher it would be resumed with refuses --resume (resume = false in initiative.toml)."""


def refuses_resume(ini, launcher: str):
    """The agent part that says `launcher` refuses --resume (`resume = false`), or None. A part
    without a launcher of its own has the initiative's, so its `resume = false` speaks for the
    initiative's launcher too: an agent opened with that launcher can't be resumed either."""
    return next((p for p in ini.parts.values()
                 if p.kind == "agent" and not p.resume and p.launcher == launcher), None)


def resume_argv(home: Path, item: dict, *, harness_override: Optional[str] = None) -> Tuple[List[str], Path]:
    """How to resume the conversation that raised an item, where it ran: (argv, folder). Its
    initiative's launcher and env, `--resume <session>`, and the hub it had. ValueError when it
    can't be resumed; NoResume when its launcher refuses --resume (refuses_resume)."""
    import hub
    if not item.get("session"):
        raise ValueError(f"{item.get('raised_by') or 'its agent'} left no session id: it can't be resumed")
    launcher, env = "claude", {}
    ini_name = item.get("initiative") or ""
    ini = None
    role = item.get("role") or hub.AGENT
    target = role
    if ini_name and (ini_lib.notes_folder(home, ini_name) / ini_lib.FILE).is_file():
        ini = ini_lib.load(home, ini_name)
        launcher, env = ini.launcher or "claude", dict(ini.env)
        if role == hub.INITIATIVE_MANAGER and ini_lib.MANAGER in ini.parts:
            target = ini.parts[ini_lib.MANAGER]
            launcher = target.launcher or launcher
        part = refuses_resume(ini, launcher)
        if part is not None:
            raise NoResume(f"its launcher, {launcher}, refuses --resume (resume = false on parts.{part.name} "
                           f"in {ini_name}'s initiative.toml)")
    elif ini_name and role == hub.AGENT:        # it may be what keeps its workers to their own tool servers
        raise ValueError(f"{ini_name} has no {ini_lib.FILE} any more, which says how its workers start")
    folder = Path(item.get("folder") or home)
    if not folder.is_dir():
        raise ValueError(f"{folder}, where it ran, isn't a folder any more")
    hub_home = Path(item["hub_home"]) if item.get("hub_home") else None
    inst = instance.load(home)
    choice = harness.resolve(inst, ini, target, override=harness_override)
    argv = shlex.split(launcher) + ["--resume", item["session"]]
    if ini is not None and role == hub.AGENT:
        argv += claude_worker.resumed(ini, folder, choice.name)
    if hub_home is not None:
        argv += hub.claude_args(hub_home, opened_by=(item.get("opened_by") or "")
                                if item.get("role") == hub.AGENT else None)
    if env:
        argv = ["env"] + [f"{k}={v}" for k, v in env.items()] + argv
    return harness.wrap(argv, choice, ini_name), folder


def _started(argv: list[str], folder: Path, server: str) -> dict[str, object]:
    """How a session was resumed, with a note when Claude Code's settings take the hub from it."""
    note = "" if harness.wrapped(argv) else claude_worker.without_hub(folder, Path.home(), server)
    return {"argv": argv, "folder": str(folder), **({"note": note.strip()} if note else {})}


def resume(home: Path, queue: Path, id: str, herdr, sleep=time.sleep, clock=time.monotonic) -> dict:
    """Resume the agent that raised an answered item, in a new tab of its initiative's space (the
    attention-answer skill: it has ended and the work needs its context). {"opened": its terminal,
    "space", "tab", ...}, or {"error": why not}."""
    import hub
    from herdr import HerdrError
    item, _ = find(queue, id)
    if not herdr.available():
        return {"error": "Herdr isn't on PATH"}
    try:
        d = hub.discover(herdr, home)
    except (HerdrError, OSError, ValueError) as exc:
        return {"error": f"Herdr: {exc}"}
    if item.get("raised_by") and d.get(item["raised_by"]) is not None:
        return {"error": f"{item['raised_by']} is running: send it the answer instead"}
    name = item.get("initiative") or ""
    im = d.initiative_manager(name) if name and item.get("role") == IM_ROLE else None
    if im is not None:                           # it restarted since it raised the item: never a second one
        return {"error": f"{name}'s initiative manager runs ({im.id}), in a session newer than the one that "
                         "raised it: send it the answer instead"}
    try:
        argv, folder = resume_argv(home, item)
    except NoResume as exc:
        return {"error": f"{item.get('raised_by') or 'its agent'} can't be resumed: {exc}. Start it with "
                         f"`cos run {name} manager`, or brief a worker"}
    except (OSError, ValueError) as exc:
        return {"error": str(exc)}
    space = (ini_lib.load(home, name).space or name) if name and (ini_lib.notes_folder(home, name) /
                                                                   ini_lib.FILE).is_file() else name
    if not space:
        return {"error": "it belongs to no initiative, so it has no space to resume in: brief a new agent "
                         "(open-agent) or do it yourself"}
    tab = f"resumed: {item.get('key') or open_id(item).partition('.')[2]}"[:60]
    try:
        snap = herdr.snapshot()
        where = snap.space(space)
        if snap.is_live(snap.tab(space, tab)):
            return {"error": f"{space} has a tab {tab!r} running already: send to it"}
        spec = {"name": tab, "folder": str(folder), "argv": argv, "focus": False}
        if where is None:
            herdr.do("space.new", {**{k: v for k, v in spec.items() if k != "name"}, "name": space, "tab": tab})
        else:
            herdr.do("tab.new", {**spec, "space": where["id"]})
        deadline = clock() + MOVE_WAIT
        while True:
            snap = herdr.snapshot()
            live = snap.live_terminals(snap.tab(space, tab)) if snap.tab(space, tab) else []
            if live or clock() >= deadline:
                break
            sleep(0.2)
    except HerdrError as exc:
        return {"error": f"Herdr: {exc}"}
    if not live:
        return {"error": f"the tab {tab!r} opened in {space}, but its program isn't running: look at it"}
    address = live[0]["terminal"]
    try:
        why = ended(herdr, address, sleep, clock)
    except HerdrError as exc:
        return {"error": f"Herdr: {exc}"}
    if why:
        return {"error": f"the tab {tab!r} opened in {space}, but its conversation didn't start: {why}"}
    if not harness.wrapped(argv) and hub.CHANNELS in argv:   # pass Claude Code's warning in the background
        subprocess.Popen([sys.executable, str(Path(hub.__file__)), "confirm", address],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return {"opened": address, "space": space, "tab": tab, **_started(argv, folder, hub.SERVER)}


def tell_raiser(spool, herdr, agent, item: dict, note: str = "") -> None:
    """Tell the running raiser which item the owner is discussing with it, once: its terminal keeps
    the id it was last told about (TOLD), so Discuss again on that item (a second click, the agent
    already below) sends nothing. Sending it back forgets it: the next discussion tells it again.
    `note`: what else it should know (an initiative manager in a newer session than the raiser's)."""
    from herdr import HerdrError
    id, key = item["id"], item.get("key") or item["id"].partition(".")[2]
    spool.put(agent.id, {
        "from": OWNER, "from_desc": "the owner, through Attention", "to": agent.id, "kind": "fyi",
        "title": f"discussing: {item['title']}",
        "body": (f"The owner opened your Attention item “{item['title']}” (id {id}, key {key}) and is "
                 f"talking it over with you in this conversation, the item above you. When they ask "
                 f"you to change it, raise it again with the hub's raise and the same key ({key}): the "
                 f"item they see changes at once. Don't answer it for them (no answer tool): they "
                 f"submit it in the panel. The item: {item['path']}" + (f"\n\n{note}" if note else "")),
        "file": "", "sent": now_iso()})
    try:
        herdr.label(agent.id, {TOLD: id})
    except HerdrError:
        pass                                     # then it is told again next time


def bring(herdr, agent, title: str, into: Optional[Tuple[str, str]], below: str, sleep, clock) -> dict:
    """A running agent below the Attention pane (Discuss's first case): moved, here, or shown."""
    from herdr import HerdrError
    out = {"show": agent.id, "space": agent.space, "tab": agent.tab, "title": title}
    if into is None:
        return out
    try:
        for other in visitors(herdr, *into):
            if other != agent.id:
                send_back(herdr, other, sleep, clock)
        if agent.tab_id == into[1] and not herdr.labels_of(agent.id).get("attention.tab"):
            herdr.do("pane.focus", {"terminal": agent.id})          # in this tab already: stays
            return {"here": agent.id, "space": agent.space, "tab": agent.tab, "title": title}
        why = move_below(herdr, agent.id, *into, pane=below, sleep=sleep, clock=clock)
    except HerdrError as exc:
        why = f"Herdr: {exc}"
    if why:
        return {**out, "why": why}
    return {"moved": agent.id, "space": agent.space, "tab": agent.tab, "title": title}


def open_below(herdr, argv: List[str], folder: Path, name: str, into: Optional[Tuple[str, str]], below: str,
               sleep, clock, labels: Optional[Dict[str, str]] = None) -> str:
    """Open a conversation below the Attention pane (right of the focused pane without one), after
    sending back whatever Discuss put there; labelled to close when the discussion ends. Its id.
    Ended (its last line) when it exits within START_CHECK s: a launcher that refuses what it was
    given."""
    import hub
    from herdr import HerdrError
    if into is not None:                         # the place below the item is the new one's
        send_all_back(herdr, *into, sleep=sleep, clock=clock)
    if below:
        herdr.do("pane.focus", {"pane": below})
    out = herdr.do("terminal.open", {"argv": argv, "folder": str(folder), "place": "down" if below else "right",
                                     "name": name[:60]})
    address = out.get("terminal", "")
    marks = {**({RESUMED: into[1]} if into is not None else {}), **(labels or {})}
    if address and marks:                        # it ends with the discussion
        herdr.label(address, marks)
    why = ended(herdr, address, sleep, clock) if address else ""
    if why:
        pane = pane_of(herdr, address)
        if pane:                                 # whatever Herdr left of it
            try:
                herdr.do("pane.close", {"pane": pane})
            except HerdrError:
                pass
        raise Ended(why)
    if address and not harness.wrapped(argv) and hub.CHANNELS in argv:  # don't hold the panel
        subprocess.Popen([sys.executable, str(Path(hub.__file__)), "confirm", address],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return address


START_CHECK = 2.0                       # s: a conversation reopened or an assistant opened must last this long


class Ended(Exception):
    """A terminal Discuss opened exited at once; the message is its last line."""


def ended(herdr, address: str, sleep, clock) -> str:
    """"" when the terminal still runs START_CHECK s after it opened, else what it last printed. Only
    where a conversation is reopened or an assistant opened: a launcher that refuses its arguments
    exits at once, and the pane must not say it was resumed."""
    from herdr import HerdrError
    deadline = clock() + START_CHECK
    while address in herdr.snapshot().live:
        if clock() >= deadline:
            return ""
        sleep(0.2)
    try:
        lines = [line.strip() for line in herdr.read(address).splitlines() if line.strip()]
    except HerdrError:
        lines = []
    return lines[-1] if lines else f"{address} exited at once"


# --- the light start: Discuss on an item whose initiative manager raised it and is down ------------
#
# `cos run <i> manager --light` in a process of its own (it can take a minute: the space_by part when
# the space isn't open, its tab, the channels warning, tab 1), so Discuss answers at once with
# {"starting"} and the panel asks again. The start is kept in <queue>/.starting/<i>.json ({"started",
# "item", "services", "wait"}, then {"rc", "said"} when cos is done):
# while it is there and young, Discuss starts nothing more; once the initiative manager runs, Discuss
# finds it (case 2) and removes the file.

STARTING = ".starting"
START_WAIT = 120.0                      # s: how long a light start may take before Discuss gives up on it
SCRIPT = Path(__file__).resolve().parents[1] / "bin" / "attention.py"   # what spawn_light runs
COS = Path(__file__).resolve().parents[1] / "bin" / "cos.py"


def start_path(queue: Path, initiative: str) -> Path:
    return queue / STARTING / f"{initiative}.json"


def clear_start(queue: Path, initiative: str) -> None:
    for path in (start_path(queue, initiative), start_path(queue, initiative).with_suffix(".log")):
        try:
            path.unlink()
        except FileNotFoundError:
            pass


def read_start(queue: Path, initiative: str) -> Optional[dict]:
    try:
        state = json.loads(start_path(queue, initiative).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return state if isinstance(state, dict) else None


def write_start(queue: Path, initiative: str, state: dict) -> None:
    path = start_path(queue, initiative)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}")
    tmp.write_text(json.dumps(state), encoding="utf-8")
    os.replace(tmp, path)


def again_note(initiative: str, light: bool) -> str:
    """What an initiative manager that didn't raise the item in this session is told besides."""
    note = (f"You raised it in an earlier session ({initiative}'s initiative manager): it is yours. Read it "
            "before you talk it over.")
    if light:
        note += (f" Discuss started you light, for this: your services may be down. Start them with "
                 f"`cos run {initiative} services` (or the parts the work needs) when the work needs them.")
    return note


def light_start(home: Path, queue: Path, item: dict, herdr, spawn, wall) -> dict:
    """Case 3 of discuss: {"starting": the initiative, "services": the space_by part when it builds
    the space first, ...} while its initiative manager comes up (the first call starts it), or
    {"why": ...} when it can't."""
    name = item["initiative"]
    state = read_start(queue, name)
    if state is not None:
        said = [line for line in str(state.get("said") or "").splitlines() if line.strip()]
        tail = f" (cos said: {' / '.join(said[-3:])})" if said else ""
        started = float(state.get("started") or 0)
        if state.get("rc") not in (None, 0):
            clear_start(queue, name)
            return {"why": f"{name}'s initiative manager couldn't be started{tail}"}
        wait = float(state.get("wait") or START_WAIT)
        if 0 <= wall() - started < wait:
            return {"starting": name, "services": state.get("services") or "", "title": item["title"],
                    "item": item["id"]}
        clear_start(queue, name)
        return {"why": f"{name}'s initiative manager didn't come up within {wait:.0f} s{tail}"}
    ini = ini_lib.load(home, name)
    if not ini.path.is_file():
        return {"why": f"{name}'s initiative manager is down, and {name} has no initiative.toml to start it from"}
    if ini.problems:
        return {"why": f"{name}'s initiative manager is down, and its initiative.toml has problems: cos check {name}"}
    if ini_lib.MANAGER not in ini.parts:
        return {"why": f"{name}'s initiative manager is down, and {name}'s initiative.toml has no manager part "
                       "to start it from"}
    from herdr import HerdrError
    services, wait = "", START_WAIT
    if ini.space_by:                             # cos run builds a missing space with that part first
        try:
            missing = herdr.snapshot().space(ini.space) is None
        except HerdrError:
            missing = True
        if missing:
            services, wait = ini.space_by, START_WAIT + ini.parts[ini.space_by].wait
    write_start(queue, name, {"started": wall(), "item": item["id"], "services": services, "wait": wait})
    try:
        spawn(home, queue, name)
    except OSError as exc:
        clear_start(queue, name)
        return {"why": f"{name}'s initiative manager couldn't be started: {exc}"}
    return {"starting": name, "services": services, "title": item["title"], "item": item["id"]}


def spawn_light(home: Path, queue: Path, initiative: str) -> None:
    """`attention.py start-light <i>` in a process of its own, which outlives this one."""
    from herdr import clean_env
    log = start_path(queue, initiative).with_suffix(".log")
    with open(log, "w", encoding="utf-8") as out:
        subprocess.Popen([sys.executable, str(SCRIPT), "--queue", str(queue), "start-light", initiative],
                         env=clean_env({"MANAGER_HOME": str(home)}), stdin=subprocess.DEVNULL, stdout=out,
                         stderr=subprocess.STDOUT, start_new_session=True)


def run_light(home: Path, queue: Path, initiative: str, herdr, sleep=time.sleep, clock=time.monotonic,
              wall=time.time, poll: float = 1.0) -> dict:
    """The light start itself (`attention.py start-light`): cos run <i> manager --light, its result
    kept in the start's file for Discuss to read."""
    out = io.StringIO()
    try:
        spec = importlib.util.spec_from_file_location("cos_cli", COS)
        cos_cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cos_cli)
        with tempfile.TemporaryFile("w+") as child:
            rc = cos_cli.Cos(home, herdr=herdr, out=out, child_out=child, sleep=sleep, clock=clock,
                             poll=poll).run(initiative, [ini_lib.MANAGER], light=True)
    except Exception as exc:                     # anything: Discuss must hear why, not wait it out
        rc = 1
        out.write(f"{type(exc).__name__}: {exc}\n")
    state = {**(read_start(queue, initiative) or {"started": wall()}), "rc": rc, "said": out.getvalue().strip(),
             "ended": wall()}
    write_start(queue, initiative, state)
    return state


# --- the assistant: Discuss when nobody that raised it can be reached -------------------------------
#
# Started like an agent `open_agent` opens: the initiative's launcher (its env flag is on that line,
# as `cos run` and open_agent use it), its env, its folder, and the hub as an agent of that initiative
# (`--initiative`: it sits in the owner's tab, whose space says nothing of it). A fixed session id
# (`--session-id`, made here) is recorded on the item before it starts, so the next Discuss resumes
# it. Its updates (`raise`, same key) keep the item its raiser's (raise_item).

ASSISTANT_LABEL = "attention.assistant"         # on its terminal: the item it is for
TEMPLATE = Path(__file__).resolve().parents[1] / "templates" / "attention-assistant.md"


def assistant(home: Path, queue: Path, item: dict, d, herdr, spool, into: Optional[Tuple[str, str]],
              below: str, sleep, clock, gone: str = "") -> dict:
    """Start, or resume, the item's assistant below the Attention pane; {"error": …} when it can't.
    `gone`: why nobody that raised it can talk, when it isn't the plain case (no session id); the
    answer then says it ("why")."""
    import hub
    from herdr import HerdrError
    why = gone
    gone = gone or (f"{item['raised_by']} has ended without a session id to resume" if item.get("raised_by") else
                    "Nobody that raised it can be resumed")
    name = item.get("initiative") or ""
    if not name:      # the manager's home would make a second manager; a scratch folder, a raise elsewhere
        return {"error": f"{gone}, and it belongs to no initiative, so there is nowhere to start an assistant: "
                         "answer it here, or ask the manager about it in its chat"}
    toml = ini_lib.notes_folder(home, name) / ini_lib.FILE
    if not toml.is_file():
        return {"error": f"{gone}. An assistant starts in {name} through its launcher, and {name} has no "
                         f"initiative.toml: add {toml} with a launcher (plain \"claude\" is fine), then Discuss again"}
    ini = ini_lib.load(home, name)
    if not ini.launcher:
        return {"error": f"{gone}. An assistant starts in {name} through its launcher, and {toml} has none: "
                         "add `launcher` (plain \"claude\" is fine), then Discuss again"}
    try:
        launcher = shlex.split(ini.launcher)
    except ValueError as exc:
        return {"error": f"{gone}. {name}'s launcher in {toml} can't be read ({exc}): fix it (cos check {name})"}
    try:
        choice = harness.resolve(instance.load(home), ini, hub.AGENT, light=True)
    except (OSError, ValueError) as exc:
        return {"error": f"{gone}. Its assistant can't start: {exc} (cos check {name})"}
    search = os.pathsep.join([os.path.expanduser("~/.local/bin"),            # as herdr.clean_env
                              ini.env.get("PATH") or os.environ.get("PATH", "")])
    if not (launcher[0] == "claude" and choice.name == "pi") and not shutil.which(launcher[0], path=search):
        return {"error": f"{gone}. {name}'s launcher, {launcher[0]}, is not on PATH: fix `launcher` in {toml}"}
    if not ini.folder.is_dir():
        return {"error": f"{gone}. {name}'s folder, {ini.folder}, isn't a folder: fix `folder` in {toml}"}
    session = item.get("assistant_session") or ""
    if session:
        brief, tail = Path(item.get("assistant_brief") or ""), ["--resume", session]
    else:
        session = str(uuid.uuid4())
        try:
            brief = write_brief(home, ini, item)
        except OSError as exc:
            return {"error": f"the assistant's brief can't be written: {exc}"}
        tail = ["--session-id", session]
    argv = launcher + tail + hub.claude_args(home, opened_by="", initiative=name)
    if tail[0] == "--session-id":
        argv.append(f"Read {brief} and follow it.")
    if ini.env:
        argv = ["env"] + [f"{k}={v}" for k, v in ini.env.items()] + argv
    argv = harness.wrap(argv, choice, name)
    try:
        address = open_below(herdr, argv, ini.folder, f"assistant: {item['title']}", into, below, sleep,
                             clock, labels={ASSISTANT_LABEL: item["id"]})
    except Ended as exc:
        return {"error": f"{gone}. Its assistant didn't start either: {exc}"}
    except HerdrError as exc:
        return {"error": f"Herdr: {exc}"}
    record(queue, item["id"], {"assistant": address, "assistant_session": session, "assistant_brief": str(brief)})
    out = {"opened": address, "assistant": "resumed" if tail[0] == "--resume" else "new", "initiative": name,
           "brief": str(brief), "argv": argv, "folder": str(ini.folder)}
    if out["assistant"] == "new":
        out["told"] = tell_manager(home, herdr, spool, d, item, address, brief)
    if why:
        out["why"] = why
    return out


def write_brief(home: Path, ini, item: dict, now: Optional[datetime.datetime] = None) -> Path:
    """The assistant's brief, from core/templates/attention-assistant.md, in the initiative's home:
    briefs/attention-<key>.md (written again for each new assistant)."""
    text = Path(item["path"]).read_text(encoding="utf-8").strip()
    runs = re.findall(r"`{3,}", text)
    fence = "`" * (max(map(len, runs)) + 1 if runs else 3)
    raiser = item.get("raised_by") or ""
    desc = item.get("raised_by_desc") or ""
    by = (f"{desc} ({raiser}), which has ended" if desc and raiser else raiser or desc or "nobody known")
    if item.get("source"):
        by += f", from {item['source']}"
    role, _ = manager_for(home, item)
    answer_to = whose(role, ini.name) + (f", which relays it to {raiser}" if raiser else "") + \
        " (kept for it until it runs, if it isn't)"
    values = {"date": (now or datetime.datetime.now()).date().isoformat(), "initiative": ini.name,
              "id": item["id"], "key": item.get("key") or item["id"].partition(".")[2],
              "kind": item.get("kind", ""), "title": item.get("title", ""), "raised_by": by,
              "item_path": item["path"], "file": item.get("file") or "none", "fence": fence,
              "item_text": text, "folder": str(ini.folder), "notes": str(ini.notes), "answer_to": answer_to}
    brief = re.sub(r"\{\{([a-z_]+)\}\}", lambda m: values.get(m.group(1), m.group(0)),
                   TEMPLATE.read_text(encoding="utf-8"))
    path = ini.notes / "briefs" / f"attention-{values['key']}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(brief, encoding="utf-8")
    return path


def record(queue: Path, id: str, fields: Dict[str, str]) -> None:
    """Set fields on an open item as it is now, without touching `updated` (its place in the list)."""
    item, body = load(queue, id)
    write(Path(item["path"]), {**{k: v for k, v in item.items() if k in FIELDS}, **fields}, body)


def tell_manager(home: Path, herdr, spool, d, item: dict, address: str, brief: Path) -> str:
    """One fyi to the initiative manager: the owner is discussing its item with an assistant. Whom it
    went to, or why nobody."""
    name = item["initiative"]
    im = d.initiative_manager(name)
    if im is None:
        return f"nobody: {name}'s initiative manager isn't running"
    raiser = item.get("raised_by") or "the agent that raised it"
    deliver(home, herdr, spool, im, {
        "from": OWNER, "from_desc": "the owner, through Attention", "to": im.id, "kind": "fyi",
        "title": f"assistant on: {item['title']}",
        "body": (f"The owner is discussing {name}'s Attention item “{item['title']}” (id {item['id']}) with an "
                 f"assistant that Discuss started below it (terminal {address}), because {raiser} can't be "
                 f"reached. Its brief: {brief}. It may change the item (raise, the same key) and tell you "
                 f"what it changed or learned; it answers nothing for the owner. Their answer, when they "
                 f"submit it, comes to you, naming who raised it. The item: {item['path']}"),
        "file": "", "sent": now_iso()})
    return im.id


# --- Discuss as a split: the agent's terminal below the item, and back ------------------------------
#
# A running agent moves below the Attention pane by `terminal.park` (its pane goes, it keeps running;
# a tab left empty closes), then `terminal.keep` "down" of that pane, focused first. Back is park
# again, then its own space and tab named in its labels (herdr.space, herdr.tab): Herdr shows a
# terminal without a pane in the tab those name, and remakes a tab that closed with the same id,
# last in its space, so it is renamed and moved to where it was. Where it was is kept on the
# terminal (HOME_LABELS), so it can go back from any process, after a restart too, and so `cos` can
# tell a part that is away from one that stopped (`parked`). A conversation Discuss resumed
# (RESUMED, the tab it was opened in) has no home: it is closed instead.

HOME_LABELS = ("attention.space", "attention.tab", "attention.index", "attention.name", "attention.space_name")
RESUMED = "attention.resumed"
TOLD = "attention.told"                 # the item a running raiser was last told it is discussing
PANE_WARNING = "closing ends it; End sends it back"
MOVE_WAIT = 8.0                         # s: how long a park or an adoption may take


def locate(spaces: List[dict], terminal: str) -> Optional[Tuple[dict, dict, int]]:
    """The space and tab showing a terminal, and the tab's place in its space (1 = first)."""
    for space in spaces:
        for n, tab in enumerate(space.get("tabs", []), 1):
            if any(t.get("terminal") == terminal for t in tab.get("terminals", [])):
                return space, tab, n
    return None


def pane_of(herdr, terminal: str) -> Optional[str]:
    found = locate(herdr.snapshot().spaces, terminal)
    return next((t.get("pane") for t in (found or ({}, {}, 0))[1].get("terminals", [])
                 if t.get("terminal") == terminal), None)


def _wait(test, sleep, clock, what: str) -> None:
    deadline = clock() + MOVE_WAIT
    while not test():
        if clock() >= deadline:
            from herdr import HerdrError
            raise HerdrError(f"{what}: still not done after {MOVE_WAIT:.0f} s")
        sleep(0.2)


def park(herdr: Herdr, terminal: str, sleep: typing.Callable[[float], None],
         clock: typing.Callable[[], float]) -> None:
    """Take the terminal's pane away, if it has one; wait until Herdr has let go of it."""
    if locate(herdr.snapshot().spaces, terminal):
        herdr.do("terminal.park", {"terminal": terminal})
        _wait(lambda: "herdr.tab" not in herdr.labels_of(terminal), sleep, clock, f"parking {terminal}")


def arrived(herdr: Herdr, terminal: str, tab: str, sleep: typing.Callable[[float], None],
            clock: typing.Callable[[], float]) -> None:
    """Wait until Herdr shows the terminal in the tab with that id (after its labels named it)."""

    def there() -> bool:
        found = locate(herdr.snapshot().spaces, terminal)
        return bool(found) and found[1].get("id") == tab
    _wait(there, sleep, clock, f"showing {terminal} in its new tab")


def move_below(herdr, terminal: str, space: str, tab: str, pane: str = "", sleep=time.sleep,
               clock=time.monotonic) -> str:
    """Move a running terminal into the tab `tab` of space `space`, below `pane` (below the focused
    pane without one), keeping where it was on the terminal; name its new pane with a warning and
    focus it. "" when it is there, else why not."""
    from herdr import HerdrError
    snap = herdr.snapshot()
    if terminal not in snap.live:
        return f"{terminal} isn't running"
    found = locate(snap.spaces, terminal)
    if found is None:
        return f"{terminal} has no pane in any tab"
    home_space, home_tab, index = found
    if home_tab.get("id") == tab:
        return ""
    if not herdr.labels_of(terminal).get("attention.tab"):        # a second move keeps the first home
        name = home_tab.get("name") or ""
        herdr.label(terminal, {"attention.space": home_space.get("id", ""), "attention.tab": home_tab.get("id", ""),
                               "attention.index": str(index), "attention.name": "" if name == str(index) else name,
                               "attention.space_name": home_space.get("name") or ""})
    park(herdr, terminal, sleep, clock)
    if pane:
        herdr.do("pane.focus", {"pane": pane})
    herdr.do("terminal.keep", {"terminal": terminal, "place": "down"})
    arrived(herdr, terminal, tab, sleep, clock)
    mine = pane_of(herdr, terminal)
    if mine:                       # its header says what closing it does: nothing can stop that
        try:
            herdr.do("pane.rename", {"pane": mine, "name": f"{home_tab.get('name') or terminal} · {PANE_WARNING}"})
            herdr.do("pane.focus", {"pane": mine})
        except HerdrError:
            pass
    return ""


def send_back(herdr, terminal: str, sleep=time.sleep, clock=time.monotonic) -> str:
    """Return a terminal Discuss moved to its own tab, with its name and place, then forget the
    move; close one Discuss resumed. "" when it is home (or was never moved), else why not."""
    labels = herdr.labels_of(terminal)
    if labels.get(RESUMED):
        snap = herdr.snapshot()
        if terminal in snap.live:
            pane = pane_of(herdr, terminal)
            if pane:
                herdr.do("pane.close", {"pane": pane})
            else:
                herdr.do("terminal.kill", {"terminal": terminal})
        return ""
    space, tab = labels.get("attention.space", ""), labels.get("attention.tab", "")
    if not tab:
        return ""
    snap = herdr.snapshot()
    if terminal in snap.live:
        found = locate(snap.spaces, terminal)
        if found is None or found[1].get("id") != tab:
            park(herdr, terminal, sleep, clock)
            herdr.label(terminal, {"herdr.space": space, "herdr.tab": tab})
            arrived(herdr, terminal, tab, sleep, clock)
        found = locate(herdr.snapshot().spaces, terminal)
        name = labels.get("attention.name", "")
        if found and name and found[1].get("name") != name:
            herdr.do("tab.rename", {"id": tab, "name": name})
        try:
            index = int(labels.get("attention.index") or 0)
        except ValueError:
            index = 0
        if found and index and found[2] != index:
            herdr.do("tab.move", {"id": tab, "index": min(index, len(found[0].get("tabs", [])))})
    herdr.label(terminal, {k: "" for k in HOME_LABELS + (TOLD,)})
    return ""


def parked(herdr, snap, space: str, tab: str) -> Optional[dict]:
    """The running terminal Discuss moved out of the tab named `tab` in the space named `space`, while
    it is still away: {"terminal", "space", "tab" (the names of where it is now, "" for both when it
    has no pane), "status"}; None when there is none. Its home tab is usually gone (Herdr closes a
    tab left empty, and a space with no tab), so it is found by the names on its labels: the tab's
    (attention.name), and the space's (attention.space_name; for a move made before that label, the
    id of a space still open by that name)."""
    open_ids = {s.get("id") for s in snap.spaces if s.get("name") == space}
    for address, labels in herdr.labeled(f"attention.name={tab}").items():
        named = labels.get("attention.space_name")
        if address not in snap.live or not (named == space if named else labels.get("attention.space") in open_ids):
            continue
        found = locate(snap.spaces, address)
        if found and found[1].get("id") == labels.get("attention.tab"):
            continue                                   # back home already
        where, there, _ = found or ({}, {}, 0)
        term = next((t for t in there.get("terminals", []) if t.get("terminal") == address), {})
        return {"terminal": address, "space": where.get("name") or "", "tab": there.get("name") or "",
                "status": term.get("status") or ""}
    return None


def visitors(herdr, space: str, tab: str) -> List[str]:
    """The terminals Discuss put in this tab: moved here from a home elsewhere, or resumed here."""
    found = next((t for s in herdr.snapshot().spaces if s.get("id") == space
                  for t in s.get("tabs", []) if t.get("id") == tab), None)
    out = []
    for term in (found or {}).get("terminals", []):
        address = term.get("terminal") or ""
        labels = herdr.labels_of(address) if address else {}
        home = labels.get("attention.tab")
        if (home and home != tab) or labels.get(RESUMED):
            out.append(address)
    return out


def send_all_back(herdr, space: str, tab: str, sleep=time.sleep, clock=time.monotonic) -> List[str]:
    """Return every agent Discuss moved into this tab, and close what it resumed there; which went."""
    gone = []
    for address in visitors(herdr, space, tab):
        send_back(herdr, address, sleep, clock)
        gone.append(address)
    return gone


# --- what the panel shows ---------------------------------------------------------------------------

def preview(file: str) -> dict:
    """The item's file as the panel shows it: {path, type, text, language, marks}."""
    if not file:
        return {}
    p = Path(file)
    out: dict = {"path": file, "type": "missing", "text": "", "language": "", "marks": []}
    if not p.is_file():
        return out
    try:
        raw = p.read_bytes()
    except OSError as exc:
        out["text"] = str(exc)
        return out
    if b"\0" in raw[:8192]:
        out["type"] = "binary"
        return out
    ext = p.suffix.lower()
    text = raw.decode("utf-8", errors="replace")
    if ext == ".log" or ext == ".out" or ".log." in p.name:
        lines = text.splitlines()[-LOG_LINES:]
        out.update(type="log", text="\n".join(lines),
                   marks=[i for i, line in enumerate(lines) if LOG_MARK.search(line)])
        return out
    truncated = len(raw) > PREVIEW_BYTES
    if truncated:
        text = raw[:PREVIEW_BYTES].decode("utf-8", errors="ignore")
    out["truncated"] = truncated
    if ext in (".md", ".markdown"):
        out.update(type="markdown", text=strip_front_matter(text))
    elif ext in (".html", ".htm"):
        out.update(type="html", text=text, language="html")
    elif ext in CODE:
        out.update(type="code", text=text, language=CODE[ext])
    else:
        out.update(type="text", text=text)
    return out
