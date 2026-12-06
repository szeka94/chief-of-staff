"""The decision dispatcher: every Attention item passes it before it is left for the owner.

An item raised or updated (the hub's `raise`, `core/bin/attention.py raise`, a decision from an
initiative manager's outbox) is offered to the dispatcher the manager's `manager.toml` names:

    [attention]
    dispatcher = "passthrough"        # the default when unset

It returns a routing: `owner` (the item stays in the owner's list: today's behaviour) or `decided`
(an answer, and who decided: the item is answered through attention.respond(), exactly as the
owner's answer would be, with `decided_by` in its closed/ record). The only dispatcher shipped is
`passthrough`, which leaves everything to the owner. A fork adds its own as a file in its home,
`dispatchers/<name>.py`, defining one subclass of `Dispatcher`.

An unknown name, a file that doesn't load, a dispatcher that raises or returns something that isn't
a valid routing: the item goes to the owner, and the problem is said loudly, once until it changes
(an IMPORTANT `attention_dispatcher` signal line in the manager's watch), and in what `run` returns.
docs/design/attention-dispatch.md has the design, and what comes later.

Python 3.9+, standard library only.
"""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path
from typing import List, Optional, Tuple

import attention
import flat_toml

OWNER, DECIDED = "owner", "decided"
PASSTHROUGH = "passthrough"
FOLDER = "dispatchers"                  # a fork's own, in its home
NAME = re.compile(r"[a-z][a-z0-9_]{0,39}")
PROBLEM = ".dispatcher-problem"         # in the queue: the problem last said, so it is said once


class Routing:
    """What a dispatcher decides for one item. `answer` is {choice, answers, note}, checked like the
    owner's; `decided_by` (decided only) names who decided, e.g. "manager": never "owner"."""

    __slots__ = ("route", "answer", "decided_by")

    def __init__(self, route: str = OWNER, answer: Optional[dict] = None, decided_by: str = "") -> None:
        self.route, self.answer, self.decided_by = route, answer, decided_by

    def __repr__(self) -> str:
        return f"Routing({self.route!r}, {self.answer!r}, {self.decided_by!r})"


class History:
    """Read access to the items already answered or dropped (attention/closed/): what the owner, or
    a dispatcher, decided before. Read only when a dispatcher asks."""

    def __init__(self, queue: Path) -> None:
        self.queue = queue

    def items(self) -> List[dict]:
        """Newest answer first; each has its fields (answer, decided_by, answered_via, …), id and path."""
        return attention.closed_items(self.queue)

    def body(self, item: dict) -> str:
        return attention.loads(Path(item["path"]).read_text(encoding="utf-8"))[1]


class Dispatcher:
    """Subclass this in `dispatchers/<name>.py`. `route` gets the open item (its fields, `id` and
    `path`), its Markdown body and the history, and returns a Routing. It must not write anything:
    what it returns is carried out for it."""

    name: str = ""

    def route(self, item: dict, body: str, history: History) -> Routing:
        raise NotImplementedError


class Passthrough(Dispatcher):
    """Everything to the owner."""

    name = PASSTHROUGH

    def route(self, item: dict, body: str, history: History) -> Routing:
        return Routing(OWNER)


def configured(home: Path) -> str:
    """The dispatcher manager.toml names; passthrough when it names none. ValueError on a bad one."""
    path = home / "manager.toml"
    data = flat_toml.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    section = data.get("attention", {})
    if not isinstance(section, dict):
        raise ValueError("[attention] must be a section")
    name = section.get("dispatcher", "") or PASSTHROUGH
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise ValueError(f"[attention] dispatcher = {name!r}: a name of a-z, 0-9 and _, starting with a letter")
    return name


def load_file(path: Path) -> Dispatcher:
    """The one Dispatcher subclass a dispatchers/<name>.py defines, made, named after the file."""
    lib = str(Path(__file__).resolve().parent)
    if lib not in sys.path:
        sys.path.insert(0, lib)          # so its `from dispatch import Dispatcher, Routing` finds this
    spec = importlib.util.spec_from_file_location(f"cos_dispatcher_{path.stem}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    found = [v for v in vars(module).values() if isinstance(v, type) and issubclass(v, Dispatcher)
             and v.__module__ == module.__name__]
    if len(found) != 1:
        raise ValueError(f"it must define one subclass of Dispatcher, not {len(found)}")
    made = found[0]()
    made.name = path.stem
    return made


def choose(home: Path) -> Tuple[Dispatcher, str]:
    """(the dispatcher to use, the problem that made it passthrough instead: "" when none)."""
    try:
        name = configured(home)
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        return Passthrough(), f"manager.toml: {exc}"
    if name == PASSTHROUGH:
        return Passthrough(), ""
    path = home / FOLDER / f"{name}.py"
    if not path.is_file():
        return Passthrough(), (f"[attention] dispatcher = {name!r}: no such dispatcher "
                               f"({PASSTHROUGH}, or a file {FOLDER}/{name}.py in the home)")
    try:
        return load_file(path), ""
    except Exception as exc:             # anything a fork's file does wrong: passthrough, said loudly
        return Passthrough(), f"{FOLDER}/{name}.py doesn't load: {type(exc).__name__}: {exc}"


def check(routing, item: dict) -> str:
    """What is wrong with a dispatcher's routing for this item; "" when nothing. A decided answer
    gets the owner's checks (attention.check_answer), and is replaced by the checked one."""
    if not isinstance(routing, Routing):
        return f"it returned {type(routing).__name__}, not a Routing"
    if routing.route == OWNER:
        return ""
    if routing.route != DECIDED:
        return f"route {routing.route!r}: {OWNER} or {DECIDED}"
    by = routing.decided_by
    if not isinstance(by, str) or not by.strip() or "\n" in by:
        return "a decided item needs decided_by: who decided, in one line (e.g. manager)"
    if by.strip() == attention.OWNER:
        return "decided_by can't be the owner: only the owner answers as the owner"
    routing.decided_by = by.strip()
    try:
        routing.answer = attention.check_answer(item, routing.answer if routing.answer is not None else {})
    except ValueError as exc:
        return f"its answer to {item.get('id')}: {exc}"
    return ""


def report(home: Path, queue: Path, problem: str) -> None:
    """Say a problem once, as a signal line in the manager's watch, until it changes; forget it when
    the dispatcher works again."""
    marker = queue / PROBLEM
    if not problem:
        if marker.exists():
            marker.unlink()
        return
    if marker.is_file() and marker.read_text(encoding="utf-8") == problem:
        return
    import watch
    watch.drop(home / ".signals", watch.Signal(
        "attention_dispatcher", f"Attention's decision dispatcher fell back to {PASSTHROUGH}: {problem}",
        f"fix [attention] dispatcher in manager.toml or its {FOLDER}/ file; until then every item goes "
        "to the owner"))
    queue.mkdir(parents=True, exist_ok=True)
    marker.write_text(problem, encoding="utf-8")


def run(home: Path, queue: Path, id: str, herdr=None, spool=None) -> Tuple[str, str]:
    """Pass the open item `id` (just raised or updated) through the dispatcher: (the route taken,
    what to tell whoever raised it: "" when it simply stays for the owner). A decided item is
    answered and sent on, as the owner's answer would be; Herdr and the spool are made only then."""
    item, body = attention.load(queue, id)
    dispatcher, problem = choose(home)
    routing = Routing(OWNER)
    if not problem:
        try:
            routing = dispatcher.route(dict(item), body, History(queue))
            problem = check(routing, item)
        except Exception as exc:         # a dispatcher's bug never loses an item: the owner gets it
            problem = f"it failed: {type(exc).__name__}: {exc}"
        if problem:
            routing, problem = Routing(OWNER), f"dispatcher {dispatcher.name}: {problem}"
    report(home, queue, problem)
    if routing.route == OWNER:
        return OWNER, (f"The decision dispatcher has a problem, so it is left for the owner: {problem}"
                       if problem else "")
    if herdr is None or spool is None:
        import hub
        from herdr import Herdr
        herdr = herdr if herdr is not None else Herdr()
        spool = spool if spool is not None else hub.Spool(hub.default_spool())
    said = attention.respond(home, queue, id, routing.answer, False, f"dispatcher {dispatcher.name}", herdr,
                             spool, decided_by=routing.decided_by)
    return DECIDED, f"decided by {routing.decided_by} (dispatcher {dispatcher.name}), not left for the owner: {said}"
