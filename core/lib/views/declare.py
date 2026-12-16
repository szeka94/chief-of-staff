"""What a space's view shows, declared in `[view]` (core/lib/views/__init__.py has the format)."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import flat_toml
import hub
import initiative as ini_lib
from chat import settings

SHIPPED = {"chat": "chat", "attention": "attention"}  # pane name -> the mod in core/herdr
FRONTS = ("chat", "terminal")
ARRANGES = ("row", "column")
VIEW_KEYS = ("front", "panes", "arrange")
SIZES = {"row": "width", "column": "height"}
NAME = re.compile(r"[A-Za-z0-9_-]+")


@dataclass
class Pane:
    """One base pane: the mod it shows, its props and its fixed size, if any."""

    name: str
    mod: str  # its folder name in Herdr's mods/
    props: dict[str, Any] = field(default_factory=dict)
    px: int | None = None
    folder: Path | None = None  # an initiative's own mod, linked as mods/<mod>


@dataclass
class View:
    """A space's base panes, shown while its agent's tab is the shown tab."""

    space: str  # the Herdr space's name
    tab: str  # the agent's tab
    thread: str  # the chat thread of the space's agent
    front: str = "chat"
    arrange: str = "row"
    panes: list[Pane] = field(default_factory=list)

    @property
    def child(self) -> str:
        """The stack child's id: stable for a space name, whatever characters it has."""
        return "sv-" + hashlib.sha256(self.space.encode("utf-8")).hexdigest()[:10]


@dataclass
class Owner:
    """Whose view it is: `name` names the linked copies of its own mods, `notes` starts their paths."""

    name: str
    notes: Path
    space: str
    tab: str
    thread: str


@dataclass
class _Reading:
    owner: Owner
    arrange: str
    mods: Path | None
    problems: list[str] = field(default_factory=list)


def read(table: dict[str, Any], owner: Owner, *, chat: bool, mods: Path | None = None) -> tuple[View | None, list[str]]:
    """The view `table` (a whole initiative.toml or manager.toml) declares, and its problems.

    Without `[view]` it is the chat alone when chat is on, else nothing. A "chat" pane is left out
    while chat is off; a view left with no pane is None. `mods` (Herdr's mods/ folder), when given,
    is where a mod named without a path must be.
    """
    section = table.get("view")
    tables = {key[len("view.") :]: value for key, value in table.items() if key.startswith("view.")}
    if section is None and not tables:
        chat_alone = [Pane("chat", "chat", {"thread": owner.thread, "face": True})]
        return (View(owner.space, owner.tab, owner.thread, panes=chat_alone) if chat else None), []
    if not isinstance(section, (dict, type(None))):
        return None, ["view must be a table: [view]"]
    problems: list[str] = []
    raw = _split(section or {}, tables, problems)
    front = _choice(raw, "front", FRONTS, problems)
    reading = _Reading(owner, _choice(raw, "arrange", ARRANGES, problems), mods, problems)
    names = raw.get("panes", ["chat"])
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        problems.append('view.panes must be a list of pane names, like ["chat", "board"]')
        names = []
    elif not names:
        problems.append("view.panes is empty: leave it out for the chat alone")
    view = View(owner.space, owner.tab, owner.thread, front=front, arrange=reading.arrange)
    for pane in _panes(names, tables, reading):
        if pane.mod != "chat" or chat:
            view.panes.append(pane)
    return (view if view.panes else None), problems


def _split(section: dict[str, Any], tables: dict[str, Any], problems: list[str]) -> dict[str, Any]:
    """[view]'s own keys; a nested table (initiative.toml's reader) joins `tables`."""
    raw: dict[str, Any] = {}
    for key, value in section.items():
        if isinstance(value, dict):
            tables[key] = value
        elif key in VIEW_KEYS:
            raw[key] = value
        else:
            problems.append(f"view.{key}: unknown key (known: {', '.join(VIEW_KEYS)}, or a [view.<pane>] table)")
    return raw


def _choice(raw: dict[str, Any], key: str, choices: tuple[str, ...], problems: list[str]) -> str:
    value = raw.get(key, choices[0])
    if value in choices:
        return str(value)
    problems.append(f"view.{key} must be one of {', '.join(choices)}, not {value!r}")
    return choices[0]


def _panes(names: list[str], tables: dict[str, Any], reading: _Reading) -> list[Pane]:
    seen: set[str] = set()
    found = []
    for name in names:
        if not NAME.fullmatch(name):
            reading.problems.append(f"view.panes: {name!r} is not a pane name (letters, digits, - and _)")
        elif name in seen:
            reading.problems.append(f"view.panes: {name!r} is named twice")
        else:
            seen.add(name)
            pane = _pane(name, tables.get(name), reading)
            if pane is not None and pane.mod == "chat":
                pane.props = {**pane.props, "thread": reading.owner.thread, "face": True}
            found += [pane] if pane is not None else []
    reading.problems.extend(f"[view.{n}]: {n!r} is not in view.panes" for n in tables if n not in seen)
    return found


def _pane(name: str, raw: object, reading: _Reading) -> Pane | None:
    what = f"[view.{name}]"
    if raw is None:
        if name in SHIPPED:
            return Pane(name, SHIPPED[name], {"part": "pane"} if name == "attention" else {})
        reading.problems.append(
            f"view.panes: {name!r} needs a {what} table with its mod (shipped: {', '.join(SHIPPED)})"
        )
        return None
    if not isinstance(raw, dict):
        reading.problems.append(f"{what} must be a table")
        return None
    pane = Pane(name, SHIPPED.get(name, ""))
    for key, value in raw.items():
        _pane_key(pane, key, value, reading)
    if not pane.mod:
        if "mod" not in raw:
            reading.problems.append(f"{what} needs mod = (a mod folder of yours, or a mod name)")
        return None
    if name == "attention":
        pane.props.setdefault("part", "pane")
    return pane


def _pane_key(pane: Pane, key: str, value: object, reading: _Reading) -> None:
    what, size = f"[view.{pane.name}]", SIZES[reading.arrange]
    if key == size:
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            reading.problems.append(f"{what}.{key} must be a whole number of px above 0")
        else:
            pane.px = value
    elif key in SIZES.values():
        reading.problems.append(f"{what}.{key}: the panes sit in a {reading.arrange}, so they take a {size}")
    elif key == "mod":
        if pane.name in SHIPPED:
            reading.problems.append(f"{what}.mod: {pane.name!r} is shipped; give another pane name for your own mod")
        elif not isinstance(value, str) or not value.strip():
            reading.problems.append(f"{what}.mod must be a mod folder or a mod name")
        else:
            _mod(pane, value.strip(), reading)
    elif isinstance(value, (str, int, bool)) or (isinstance(value, list) and all(isinstance(v, str) for v in value)):
        pane.props[key] = value
    else:
        reading.problems.append(f"{what}.{key}: a prop is a string, a number, true/false or a list of strings")


def _mod(pane: Pane, value: str, reading: _Reading) -> None:
    what = f"[view.{pane.name}].mod"
    if "/" in value or value.startswith("."):
        folder = Path(value) if Path(value).is_absolute() else reading.owner.notes / value
        missing = [f for f in ("main.js", "mod.json") if not (folder / f).is_file()]
        if missing:
            reading.problems.append(f"{what}: {folder} is not a mod folder (no {' or '.join(missing)})")
        else:
            pane.mod, pane.folder = f"{reading.owner.name}-{pane.name}", folder
    elif not NAME.fullmatch(value):
        reading.problems.append(f"{what}: {value!r} is neither a folder (with a /) nor a mod name")
    elif reading.mods is not None and not (reading.mods / value).is_dir():
        reading.problems.append(f"{what}: no mod {value!r} in {reading.mods}")
    else:
        pane.mod = value


def collect(home: Path, mods: Path | None = None) -> tuple[list[View], list[str]]:
    """Every view: the manager's (manager.toml) and each initiative manager's (initiative.toml).

    The problems found start with where each is. A view with problems is still used, without the panes that have them.
    """
    problems: list[str] = []
    try:
        chat = settings.enabled(home)
    except ValueError as exc:
        chat, problems = False, [str(exc)]
    path = home / "manager.toml"
    try:
        table = flat_toml.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except ValueError as exc:
        table = {}
        problems.append(f"{path}: {exc}")
    manager = Owner("manager", home, hub.MANAGER_SPACE, hub.MANAGER_TAB, "manager")
    view, said = read(table, manager, chat=chat, mods=mods)
    problems += [f"{path}: {p}" for p in said]
    found = [view] if view else []
    for name in ini_lib.names(home):
        ini = ini_lib.load(home, name)
        part = ini.parts.get(ini_lib.MANAGER)
        if part is None:  # no initiative manager: its space has no agent of its own to face
            continue
        view, said = read(ini.view_table, Owner(name, ini.notes, ini.space, part.tab, name), chat=chat, mods=mods)
        problems += [f"{ini.path}: {p}" for p in said]
        if view and not any(v.space == view.space for v in found):
            found.append(view)
    return found, problems
