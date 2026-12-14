"""Which instance a home runs: the manager, or an initiative manager scoped to one initiative.

An instance is a folder that runs chief-of-staff core. The manager's home is the fork itself. An
initiative manager's home is its initiative's folder in the fork, `initiatives/<i>/` (the one that
holds charter.md and state.md), set up by core/bin/new-initiative-manager.py; its `core` links to
the fork's. The home's `manager.toml` says which, in `[instance]`:

    [instance]
    kind = "initiative"                  # manager | initiative
    initiative = "acme-shop"             # initiative: the one initiative it is scoped to
    parent = "/home/me/chief-of-staff"   # initiative: the manager's home
    repo = "/home/me/acme-shop"          # initiative: its own folder (the second working folder)
    initiative_silent_after = 7200       # manager: seconds before initiative_silent

No manager.toml, or no [instance], is a manager (every fork from before initiative managers).
An initiative has an initiative manager when `initiatives/<i>/manager.toml` says
kind = "initiative" (`initiative_managers()`); one without is the same folder without those files.

**The scope.** A source reads it with `load()`: in an initiative manager, it watches only
`initiative` and tags its lines with it. The watch drops any line tagged for another initiative
(`Watch(scope=…)`), so a source copied over from the manager can't make it act elsewhere.

**The mailboxes.** An initiative manager's home has `inbox/` (manager → initiative manager) and
`outbox/` (initiative manager → manager): one Markdown file per message, never edited once it is
there. Name it `YYYY-MM-DD-HHMM-<slug>.md`, and start it with this frontmatter (all four required):

    ---
    kind: escalation
    initiative: acme-shop
    created: 2030-03-10T14:05
    title: Checkout redesign needs a pricing decision
    ---
    What happened, the evidence, the recommendation, links.

    kind        outbox: report (worth knowing) | escalation (stuck, or beyond its authority) |
                decision (only the owner can decide; the recommendation in the body)
                inbox: task (work to do) | ticket (a ticket to file on the board)
    initiative  the initiative
    created     ISO 8601, local time
    title       one short line

The readers (core/sources/initiative_reports.py on the manager's side, initiative_inbox.py on the
initiative manager's) pass every entry on once, and never change the folder. A file younger than
SETTLE seconds waits for the next poll, in case it is still being written.

Python 3.9+, standard library only.
"""

from __future__ import annotations

import datetime
import hashlib
import os
import re
import typing
from importlib import import_module
from pathlib import Path
from typing import Dict, List, Optional

import paths
from flat_toml import Table, loads

if typing.TYPE_CHECKING:
    import place
    from bus.levels import BusSettings

KINDS = ("manager", "initiative")
ENTRY_KINDS = {"outbox": ("report", "escalation", "decision"), "inbox": ("task", "ticket")}
# Low priority: an initiative manager's report is a line in the manager's event stream. The hub
# files it and never pushes it into the manager's session; the manager's signal watch brings it in
# with its next wake or briefing (core/sources/initiative_reports.py). Escalations and decisions wake it.
QUEUED = {"outbox": ("report",)}
ENTRY_FIELDS = ("kind", "initiative", "created", "title")
SILENT_AFTER = 7200      # default initiative_silent_after, seconds
SETTLE = 5               # seconds a new mailbox file is left alone, in case it is half written
STALE = 7 * 86400        # on a mailbox's first read, entries older than this count as already read


def default_home(called: str | Path | None = None) -> Path:
    """Return the default home, preserving an entry script's call path when given."""
    return paths.home(called=called)


def _path(value: str) -> Optional[Path]:
    return Path(os.path.expanduser(value)) if value else None


class Instance:
    """What `[instance]` says, with defaults filled."""

    def __init__(self, home: Path, kind: str = "manager", initiative: str = "",
                 parent: Optional[Path] = None, repo: Optional[Path] = None,
                 silent_after: int = SILENT_AFTER, *, harness=None, pi=None) -> None:
        self.home, self.kind, self.initiative = home, kind, initiative
        self.parent, self.repo, self.silent_after = parent, repo, silent_after
        self.harness = {} if harness is None else harness
        self.pi = {} if pi is None else pi
        self.signals: BusSettings | None = None

    @property
    def scope(self) -> str:
        """The one initiative an initiative manager may act on; "" for the manager (every one)."""
        return self.initiative if self.kind == "initiative" else ""

    def in_scope(self, tag: str) -> bool:
        return not self.scope or tag in ("", self.scope)


def _signals(raw: Table, path: Path, parent: Path | None) -> BusSettings | None:
    if parent is not None:
        path = parent / "manager.toml"
        raw = loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    section = raw.get("signals")
    try:
        settings = import_module("bus.levels")
    except ModuleNotFoundError as exc:
        if exc.name != "bus" or section is not None:
            raise
        return None  # Classic watch also supports a standalone copy without the bus package.
    if section is not None and not isinstance(section, dict):
        raise ValueError(f"{path}: [signals] must be a section")
    try:
        return typing.cast("BusSettings", settings.load_settings(section))
    except ValueError as exc:
        raise ValueError(f"{path}: [signals] {exc}") from None


def load(home: Optional[Path] = None) -> Instance:
    """The instance `<home>/manager.toml` describes; raises ValueError on a bad [instance]."""
    home = home or default_home()
    path = home / "manager.toml"
    raw = loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    inst = raw.get("instance", {})
    if not isinstance(inst, dict):
        raise ValueError(f"{path}: [instance] must be a section")
    kind = str(inst.get("kind", "manager") or "manager")
    if kind not in KINDS:
        raise ValueError(f"{path}: [instance] kind must be one of {', '.join(KINDS)}, not {kind!r}")
    initiative = str(inst.get("initiative", "") or "").strip()
    parent = _path(str(inst.get("parent", "") or "").strip())
    if kind == "initiative" and not (initiative and parent):
        raise ValueError(f"{path}: an initiative manager needs [instance] initiative and parent")
    silent_after = inst.get("initiative_silent_after", SILENT_AFTER)
    if isinstance(silent_after, bool) or not isinstance(silent_after, int) or silent_after <= 0:
        raise ValueError(f"{path}: [instance] initiative_silent_after must be a positive number of seconds")
    loaded = Instance(home, kind, initiative, parent, _path(str(inst.get("repo", "") or "").strip()),
                      silent_after, harness=raw.get("harness"), pi=raw.get("pi"))
    loaded.signals = _signals(raw, path, parent if kind == "initiative" else None)
    return loaded


def message_mode(home: Path) -> str:
    """Read the portfolio manager's message setting; only both enables the queue."""
    path = home / "manager.toml"
    raw = loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    section = raw.get("hub", {})
    mode = _message_setting(section, path)
    if mode not in ("mailbox", "both", "log") or not isinstance(mode, str):
        raise ValueError(f'{path}: [hub] messages must be "mailbox", "both", or "log"')
    return mode


def _message_setting(section: object, path: Path) -> object:
    if isinstance(section, dict):
        return section.get("messages", "mailbox")
    raise ValueError(f"{path}: [hub] must be a section")


def initiative_managers(home: Path) -> Dict[str, Path]:
    """The manager's initiatives that have an initiative manager: name → its folder. A folder whose
    manager.toml can't be read raises (fail loudly), as does one scoped to another initiative."""
    found: Dict[str, Path] = {}
    for toml in sorted((home / "initiatives").glob("*/manager.toml")):
        inst = load(toml.parent)
        if inst.kind != "initiative":
            continue
        if inst.initiative != toml.parent.name:
            raise ValueError(f"{toml}: initiative = {inst.initiative!r}, but the folder is {toml.parent.name!r}")
        found[inst.initiative] = toml.parent
    return found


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


def write_entry(folder: Path, kind: str, initiative: str, title: str, body: str,
                now: Optional[datetime.datetime] = None) -> Path:
    """Add one entry to a mailbox (`folder` is an inbox/ or outbox/) and return its path.

    Never overwrites: a second entry with the same minute and slug gets -2, -3, … The kind is
    checked against the box, and the file against read_entry before it is left there.
    """
    box = folder.name
    if box not in ENTRY_KINDS:
        raise ValueError(f"{folder} is not an inbox/ or outbox/")
    if kind not in ENTRY_KINDS[box]:
        raise ValueError(f"kind must be one of {', '.join(ENTRY_KINDS[box])} in {box}/, not {kind!r}")
    title = " ".join(title.split())
    if not title:
        raise ValueError("title is empty")
    now = (now or datetime.datetime.now()).replace(second=0, microsecond=0)
    slug = "-".join(re.findall(r"[a-z0-9]+", title.lower()))[:48].strip("-") or kind
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{now:%Y-%m-%d-%H%M}-{slug}"
    path, n = folder / f"{stem}.md", 1
    while path.exists():
        n += 1
        path = folder / f"{stem}-{n}.md"
    text = (f"---\nkind: {kind}\ninitiative: {initiative}\ncreated: {now:%Y-%m-%dT%H:%M}\n"
            f"title: {title}\n---\n{body.strip()}\n")
    tmp = folder / f".{path.name}.tmp"           # dot files are skipped by unseen()
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    read_entry(path, box)
    return path


def hub_dir(at: place.Place | None = None) -> Path:
    """The place's spool, or the one exported to this helper by its caller."""
    if at is not None:
        return at.hub_dir
    if os.environ.get("COS_HUB_DIR"):
        return import_module("place").ambient_hub()
    run = os.environ.get("XDG_RUNTIME_DIR")
    if run:
        return Path(run) / "cos-hub"
    state = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(state) / "cos-hub"


def place_for(home: Path) -> place.Place:
    """An initiative manager uses its portfolio manager's machine resources."""
    inst = load(home)
    return import_module("place").current(inst.parent if inst.kind == "initiative" and inst.parent else home)


def ledger_name(key: str) -> str:
    return hashlib.sha1(key.encode()).hexdigest()


def delivered(path: Path) -> bool:
    """The hub has put this mailbox entry into its receiver's session already."""
    return (hub_dir() / "seen" / ledger_name(f"delivered:{path.resolve()}")).exists()


def unseen(folder: Path, memory: dict, now: float) -> List[Path]:
    """The entries in a mailbox not passed on yet, oldest name first; `memory["seen"]` keeps the rest.

    No baseline: an entry exists to be read, so the first read passes on what is there, except
    entries older than STALE (a mailbox read for the first time, or after a lost .signals/), and
    entries the hub has delivered into the session already (`delivered`): a message wakes once.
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
        if not (first and age > STALE) and not delivered(path):
            new.append(path)
    names = {p.name for p in files}
    memory["seen"] = sorted(n for n in seen if n in names)
    return new
