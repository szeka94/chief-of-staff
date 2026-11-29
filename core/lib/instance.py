"""Which instance a home runs: the manager, or an initiative PM scoped to one initiative.

An instance is a home folder that runs chief-of-staff core: the fork itself (the manager), or a
PM home made by core/bin/new-pm.py, whose `core/` links back to its manager's. The home's
`manager.toml` says which, in `[instance]`; a manager lists its PMs in `[pms]`:

    [instance]
    kind = "pm"                          # manager | pm
    initiative = "acme-shop"             # pm: the one initiative it is scoped to
    parent = "/home/me/chief-of-staff"   # pm: the manager's home
    repo = "/home/me/acme-shop"          # pm: the initiative's own folder (its second working folder)
    pm_silent_after = 7200               # manager: seconds before pm_silent (core/sources/pm_watchdog.py)

    [pms]                                # manager: initiative = "<the PM's home>"
    acme-shop = "/home/me/pms/acme-shop"

No manager.toml, or no [instance], is a manager without PMs (every fork from before PMs).

**The scope.** A source reads it with `load()`: in a PM, it watches only `initiative` and tags its
lines with it. The watch drops any line tagged for another initiative (`Watch(scope=…)`), so a
source copied over from the manager can't make a PM act outside its initiative.

**The mailboxes.** A PM's home has `inbox/` (manager → PM) and `outbox/` (PM → manager): one
Markdown file per message, never edited once it is there. Name it `YYYY-MM-DD-HHMM-<slug>.md`, and
start it with this frontmatter (all four fields required):

    ---
    kind: escalation
    initiative: acme-shop
    created: 2030-03-10T14:05
    title: Checkout redesign needs a pricing decision
    ---
    What happened, the evidence, the recommendation, links.

    kind        outbox: report (worth knowing) | escalation (stuck, or beyond the PM's authority) |
                decision (only the owner can decide; the PM's recommendation in the body)
                inbox: task (work to do) | ticket (a ticket to file on the board)
    initiative  the PM's initiative
    created     ISO 8601, local time
    title       one short line

The readers (core/sources/pm_reports.py on the manager's side, pm_inbox.py on the PM's) pass every
entry on once, and never change the folder. A file younger than SETTLE seconds waits for the next
poll, in case it is still being written.

Python 3.9+, standard library only.
"""

from __future__ import annotations

import datetime
import os
from pathlib import Path
from typing import Dict, List, Optional

from flat_toml import loads

KINDS = ("manager", "pm")
ENTRY_KINDS = {"outbox": ("report", "escalation", "decision"), "inbox": ("task", "ticket")}
ENTRY_FIELDS = ("kind", "initiative", "created", "title")
SILENT_AFTER = 7200      # default pm_silent_after, seconds
SETTLE = 5               # seconds a new mailbox file is left alone, in case it is half written
STALE = 7 * 86400        # on a mailbox's first read, entries older than this count as already read


def default_home() -> Path:
    return Path(os.environ.get("MANAGER_HOME") or Path(__file__).resolve().parents[2])


def _path(value: str) -> Optional[Path]:
    return Path(os.path.expanduser(value)) if value else None


class Instance:
    """What `[instance]` and `[pms]` say, with defaults filled."""

    def __init__(self, home: Path, kind: str = "manager", initiative: str = "",
                 parent: Optional[Path] = None, repo: Optional[Path] = None,
                 pms: Optional[Dict[str, Path]] = None, pm_silent_after: int = SILENT_AFTER) -> None:
        self.home, self.kind, self.initiative = home, kind, initiative
        self.parent, self.repo = parent, repo
        self.pms = pms or {}
        self.pm_silent_after = pm_silent_after

    @property
    def scope(self) -> str:
        """The one initiative a PM may act on; "" for a manager (every initiative)."""
        return self.initiative if self.kind == "pm" else ""

    def in_scope(self, tag: str) -> bool:
        return not self.scope or tag in ("", self.scope)


def load(home: Optional[Path] = None) -> Instance:
    """The instance `<home>/manager.toml` describes; raises ValueError on a bad [instance] or [pms]."""
    home = home or default_home()
    path = home / "manager.toml"
    data = loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    inst, pms = data.get("instance", {}), data.get("pms", {})
    if not isinstance(inst, dict) or not isinstance(pms, dict):
        raise ValueError(f"{path}: [instance] and [pms] must be sections")
    kind = str(inst.get("kind", "manager") or "manager")
    if kind not in KINDS:
        raise ValueError(f"{path}: [instance] kind must be one of {', '.join(KINDS)}, not {kind!r}")
    initiative = str(inst.get("initiative", "") or "").strip()
    parent = _path(str(inst.get("parent", "") or "").strip())
    if kind == "pm" and not (initiative and parent):
        raise ValueError(f"{path}: a pm needs [instance] initiative and parent")
    if kind == "pm" and pms:
        raise ValueError(f"{path}: [pms] is the manager's list; a pm has none")
    silent_after = inst.get("pm_silent_after", SILENT_AFTER)
    if isinstance(silent_after, bool) or not isinstance(silent_after, int) or silent_after <= 0:
        raise ValueError(f"{path}: [instance] pm_silent_after must be a positive number of seconds")
    homes = {}
    for name, value in pms.items():
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{path}: [pms] {name} must be the PM's home folder, as a string")
        homes[name] = _path(value.strip())
    return Instance(home, kind, initiative, parent, _path(str(inst.get("repo", "") or "").strip()),
                    homes, silent_after)


def read_entry(path: Path, box: str) -> Dict[str, str]:
    """A mailbox entry's frontmatter; raises ValueError saying what is wrong with it."""
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError("no frontmatter: the file must start with a --- line")
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        raise ValueError("the frontmatter has no closing --- line")
    meta: Dict[str, str] = {}
    for line in lines[1:end]:
        if not line.strip():
            continue
        key, sep, value = line.partition(":")
        if not sep:
            raise ValueError(f"not `key: value`: {line.strip()!r}")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        meta[key.strip()] = value
    missing = [f for f in ENTRY_FIELDS if not meta.get(f)]
    if missing:
        raise ValueError(f"missing {', '.join(missing)}")
    if meta["kind"] not in ENTRY_KINDS[box]:
        raise ValueError(f"kind must be one of {', '.join(ENTRY_KINDS[box])} in {box}/, "
                         f"not {meta['kind']!r}")
    try:
        datetime.datetime.fromisoformat(meta["created"])
    except ValueError:
        raise ValueError(f"created is not an ISO 8601 time: {meta['created']!r}") from None
    return meta


def unseen(folder: Path, memory: dict, now: float) -> List[Path]:
    """The entries in a mailbox not passed on yet, oldest name first; `memory["seen"]` keeps the rest.

    No baseline: an entry exists to be read, so the first read passes on what is there, except
    entries older than STALE (a mailbox read for the first time, or after a lost .signals/).
    `seen` holds only names still in the folder, so it never outgrows it.
    """
    if not folder.is_dir():
        raise FileNotFoundError(f"{folder} does not exist")
    first = "seen" not in memory
    seen = set(memory.get("seen", []))
    files = sorted(p for p in folder.iterdir()
                   if p.is_file() and p.suffix == ".md" and not p.name.startswith("."))
    new: List[Path] = []
    for path in files:
        if path.name in seen:
            continue
        age = now - path.stat().st_mtime
        if age < SETTLE:
            continue
        seen.add(path.name)
        if not (first and age > STALE):
            new.append(path)
    names = {p.name for p in files}
    memory["seen"] = sorted(n for n in seen if n in names)
    return new
