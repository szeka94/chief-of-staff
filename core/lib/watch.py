"""The signal watch: sources keep the state current; the manager is woken only when it matters.

How it works
------------
- **Sources** (one Python file each: core's defaults in `core/sources/`, then the fork's own in
  `sources/`, where a file of the same name replaces the default) are polled on their own schedule.
  Each poll returns only what is *new*, as `Signal`s. A source remembers what it has seen in its
  own `memory` dict, which the watch saves between polls and restarts.
- **Every signal says how long it may wait** before the manager must see it: its `level` gives
  the default (urgent: now · important: 10 min · info: 1 h), and `within=<seconds>` overrides it
  (an email can wait an hour; production down cannot wait at all).
- **New signals wait in the pending queue** (`.signals/state.json`), so nothing is lost when no
  manager is listening.
- **The watch wakes the manager when the first pending signal is due.** Then *everything* pending
  is flushed with it, urgent first: one wake carries every waiting line.
- A source that raises (or returns something that isn't a list of Signals) three polls in a row
  produces one `source_down` line; the first good poll after that produces `source_up`.
- In the hub, a home's own source reloads when its file changes, keeping its memory; core's
  defaults wait for the hub's restart (core/lib/source_reload.py).
- **A local tool can drop a signal** without being a source: `drop(state_dir, Signal(...))` leaves
  it in `.signals/inbox/`, and every poll takes what's there into the queue. `core/bin/for-owner.py`
  reports the owner's command this way, and `core/bin/secret.py` a missing login; the running
  watch sees it within a minute.
- **A scoped instance** (an initiative manager: `[instance] kind = "initiative"` in its
  manager.toml, see core/lib/instance.py) gets `scope=<its initiative>`: a source's line tagged for
  any other initiative is dropped (and logged), so it never acts outside its initiative.

The line the manager reads:   LEVEL [tag] kind: what happened → what to do

Written for Python 3.9+ (the Python that ships with macOS); standard library only.
"""

from __future__ import annotations

import contextlib
import fcntl
import importlib.machinery
import importlib.util
import json
import os
import re
import sys
import time
from itertools import count
from pathlib import Path
from threading import Event
from types import CodeType
from typing import Callable, Dict, List, Optional

try:
    from bus.event import event_id, next_unkeyed, seen_before, signal_metadata

    _has_bus = True
except ModuleNotFoundError as exc:
    if exc.name != "bus":
        raise
    _has_bus = False
    _fallback_serial = count(1)

URGENT, IMPORTANT, INFO = "urgent", "important", "info"
LEVEL_ORDER = (URGENT, IMPORTANT, INFO)
DEFAULT_WAIT = {URGENT: 0, IMPORTANT: 600, INFO: 3600}  # seconds a signal may wait, by level
DOWN_AFTER = 3          # failed polls in a row before a source_down line
TEXT_LIMIT = 300        # characters; a signal is one line
INBOX = "inbox"         # <state_dir>/inbox/*.json: signals dropped by local tools, taken on every poll
MAX_SLEEP = 60         # check the inbox and retry a busy watch lock at least once a minute
RELOAD = "reload"       # the source of the watch's own source_reload_failed / source_reloaded lines


class Signal:
    """One event the manager should know about.

    kind    short snake_case name of what happened (`outage`, `new_email`, `ci_red`); the
            playbook (`sources/PLAYBOOK.md`) has a section per kind.
    text    what happened, in one line, with the identifiers the manager needs.
    action  what the manager should do about it (optional; the playbook has the rest).
    tag     the initiative it belongs to (its folder name under initiatives/), or "" for global.
    level   urgent | important | info: how much it matters, and the default wait.
    within  seconds it may wait before it must wake the manager; overrides the level's default.
    key     optional stable id within this source, for dedupe.
    facts   optional small map of scalar fields.
    """

    __slots__ = ("action", "facts", "key", "kind", "level", "tag", "text", "within")

    def __init__(self, kind: str, text: str, action: str = "", tag: str = "",
                 level: str = IMPORTANT, within: float | None = None, **metadata: object) -> None:
        if level not in DEFAULT_WAIT:
            raise ValueError(f"level must be one of {LEVEL_ORDER}, not {level!r}")
        if not re.fullmatch(r"[a-z][a-z0-9_]*", kind or ""):
            raise ValueError(f"kind must be snake_case, not {kind!r}")
        if within is not None and within < 0:
            raise ValueError("within must be 0 or more seconds")
        self.kind, self.text, self.action, self.tag = kind, one_line(text), one_line(action), tag
        self.level, self.within = level, within
        if _has_bus:
            self.key, self.facts = signal_metadata(metadata)
        elif metadata.keys() <= {"key", "facts"} and metadata.get("key") is None and not metadata.get("facts"):
            self.key, self.facts = None, {}
        else:
            raise ValueError("signal key and facts require the bus package")

    @property
    def wait(self) -> float:
        return DEFAULT_WAIT[self.level] if self.within is None else float(self.within)

    def __repr__(self) -> str:
        return f"Signal({render(self.record(0, ''))!r})"

    def record(self, now: float, source: str) -> dict:
        """Make a watch record, keeping metadata separate from the rendered line."""
        ident = (f"{source}:{int(now * 1000)}-{next(_fallback_serial)}" if not _has_bus
                 else event_id(source, self.key, now, next_unkeyed() if self.key is None else 0))
        return {"ts": now, "due": now + self.wait, "level": self.level, "kind": self.kind,
                "text": self.text, "action": self.action, "tag": self.tag, "source": source,
                "id": ident, "facts": dict(self.facts)}


class Source:
    """Subclass this in `sources/<name>.py`; see core/templates/source.py for the full contract.

    name     unique id, also the key of its memory (default: the file's name)
    every    seconds between polls
    poll     poll(memory) -> list of Signals; only what is new since the last poll
    dry_run  set by `signals.py --try`: a source that writes anything besides its memory (rare;
             core/sources/ask_owner.py) must write nothing
    """

    name: str = ""
    every: float = 300
    dry_run: bool = False

    def poll(self, memory: dict) -> List[Signal]:
        raise NotImplementedError


def one_line(text: str) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    return text if len(text) <= TEXT_LIMIT else text[: TEXT_LIMIT - 1] + "…"


def drop(state_dir: Path, signal: Signal) -> Path:
    """Leave one signal in the watch's inbox; the next poll (a running --wait, or a --flush) takes it."""
    inbox = state_dir / INBOX
    inbox.mkdir(parents=True, exist_ok=True)
    name = f"{time.time():.6f}-{os.getpid()}"
    tmp = inbox / f".{name}.tmp"  # written whole, then renamed: a poll never reads half a file
    tmp.write_text(json.dumps({k: getattr(signal, k) for k in Signal.__slots__}), encoding="utf-8")
    path = inbox / f"{name}.json"
    os.replace(tmp, path)
    return path


def render(record: dict) -> str:
    """`LEVEL [tag] kind: text → action`; no tag for global lines, no arrow without an action."""
    tag = f" [{record['tag']}]" if record.get("tag") else ""
    action = f" → {record['action']}" if record.get("action") else ""
    return f"{record['level'].upper()}{tag} {record['kind']}: {record['text']}{action}"


def load_sources(*folders: Path, home: Optional[Path] = None,
                 log: Optional[Callable[[str], None]] = None) -> List[Source]:
    """Load Source subclasses from public Python files in the folders that exist.

    A later file overrides one of the same name (an empty file turns it off). Duplicate source
    names otherwise raise. The hub passes its home to sources that accept one and logs broken files.
    """
    lib = str(Path(__file__).resolve().parent)
    if lib not in sys.path:
        sys.path.insert(0, lib)  # so a source's `from watch import Signal, Source` finds this module
    files: Dict[str, Path] = {}
    for folder in folders:
        if folder.is_dir():
            for path in sorted(folder.glob("*.py")):
                if not path.name.startswith("_"):
                    files.pop(path.name, None)  # a later folder wins, and loads in its place
                    files[path.name] = path
    sources: List[Source] = []
    for path in files.values():
        sources.extend(load_file(path, home, log))
    names = [s.name for s in sources]
    dupes = sorted({n for n in names if names.count(n) > 1})
    if dupes:
        raise ValueError(f"two sources share a name: {dupes}")
    return sources


class _FreshLoader(importlib.machinery.SourceFileLoader):
    """Compile the file itself: a .pyc matches by mtime in whole seconds, so a reload could miss an edit."""

    def get_code(self, _fullname: str) -> CodeType:
        return self.source_to_code(self.get_data(self.path), self.path)


def load_file(path: Path, home: Path | None = None, log: Callable[[str], None] | None = None) -> list[Source]:
    """The sources one file defines; [] when it is off. A broken file raises, or is logged with a log."""
    lib = Path(__file__).resolve().parent
    if str(lib) not in sys.path:
        sys.path.insert(0, str(lib))  # so a source's `from watch import Signal, Source` finds this module
    if not _source_enabled(path, lib.parent, home):
        return []
    loader = _FreshLoader(f"cos_source_{path.stem}", str(path))
    spec = importlib.util.spec_from_file_location(loader.name, path, loader=loader)
    if spec is None:
        raise ImportError(f"can't load {path}")
    module = importlib.util.module_from_spec(spec)
    try:
        loader.exec_module(module)
        classes = [v for v in vars(module).values() if isinstance(v, type) and issubclass(v, Source)
                   and v is not Source and v.__module__ == module.__name__]
    except Exception as exc:  # the classic CLI still reports a bad source and exits
        if log is None:
            raise
        log(f"[signals] {path.name}: {exc!r}")
        return []
    sources: list[Source] = []
    for value in classes:
        try:
            source = value()
            source.name = source.name or path.stem
            if home is not None and hasattr(source, "home") and source.home is None:
                source.home = home
        except Exception as exc:
            if log is None:
                raise
            log(f"[signals] {path.name}: {exc!r}")
            continue
        sources.append(source)
    return sources


def _source_enabled(path: Path, core: Path, home: Path | None) -> bool:
    if path.name == "initiative_loops.py":
        return bool(importlib.import_module("loops").source_enabled(path, core, home))
    if path.name == "specialist_health.py" and path.parent.resolve() == (core / "sources").resolve():
        return bool(importlib.import_module("specialists.registry").health_enabled(home or core.parent))
    return True


@contextlib.contextmanager
def watch_lock(state_dir: Path):
    """A non-blocking lock shared by the classic watch and the hub; yield whether we hold it."""
    state_dir.mkdir(parents=True, exist_ok=True)
    with open(state_dir / "watch.lock", "a+") as lock:  # don't empty the holder's pid on open
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        lock.truncate(0)
        lock.write(f"{os.getpid()}\n")  # cos restart uses this to identify the holder
        lock.flush()
        yield True


class Watch:
    """Polls due sources, keeps the pending queue, decides when to wake, flushes everything."""

    def __init__(self, sources: List[Source], state_dir: Path,
                 clock: Callable[[], float] = time.time, log: Callable[[str], None] = None,
                 scope: str = "",
                 reload: Callable[[], tuple[list[Source] | None, list[Signal]]] | None = None) -> None:
        self.sources = sources
        # source_reload.HomeSources.check, each round: the sources now (None: unchanged), lines to send.
        self.reload = reload
        self.state_dir = state_dir
        self.scope = scope    # an initiative manager's initiative: lines tagged for another are dropped
        self.clock = clock
        self.log = log or (lambda line: print(line, file=sys.stderr))
        self.path = state_dir / "state.json"
        self.data: dict = {}
        self._load()

    def _load(self) -> None:
        self.data = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        self.data.setdefault("sources", {})
        self.data.setdefault("pending", [])

    @contextlib.contextmanager
    def _transaction(self):
        """Reload, change, save, under a file lock: a `--flush` and a running `--wait` never clash."""
        self.state_dir.mkdir(parents=True, exist_ok=True)
        with open(self.state_dir / "state.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self._load()
            yield
            self.save()

    # --- polling --------------------------------------------------------------------------------
    def poll(self, force: bool = False, *, catch_exit: bool = False) -> List[dict]:
        """Poll every source that is due (all of them with force); the new records."""
        with self._transaction():
            return self._poll(force, catch_exit)

    def _poll(self, force: bool, catch_exit: bool) -> List[dict]:
        now = self.clock()
        new: list[dict | None] = []
        if self.reload is not None:  # a reloaded source keeps its entry, by name: no early poll or repeat
            sources, notes = self.reload()
            if sources is not None:
                self.sources = sources
            new.extend(self._queue(note.record(now, RELOAD), key=note.key) for note in notes)
        for source in self.sources:
            entry = self.data["sources"].setdefault(source.name, {"memory": {}, "last_poll": 0,
                                                                  "failures": 0, "down": False})
            if not force and now - entry["last_poll"] < source.every:
                continue
            entry["last_poll"] = now  # stamped first: a failing poll also waits its full interval
            try:
                signals = source.poll(entry["memory"])
                if signals is None:
                    signals = []
                if not isinstance(signals, list) or not all(isinstance(s, Signal) for s in signals):
                    raise TypeError("poll() must return a list of Signal")
                json.dumps(entry["memory"])  # memory must stay JSON
            except (Exception, SystemExit) as exc:  # one source must never stop the hub watch
                if isinstance(exc, SystemExit) and not catch_exit:
                    raise  # preserve the classic CLI's exit
                entry["failures"] += 1
                self.log(f"[signals] {source.name}: {exc!r}")
                if entry["failures"] == DOWN_AFTER and not entry["down"]:
                    entry["down"] = True
                    signals = [Signal("source_down", f"signal source {source.name} failing: {exc!r}",
                                      "fix the source or tell the owner; its stderr has the error")]
                else:
                    continue
            else:
                if entry["down"]:
                    signals = [Signal("source_up", f"signal source {source.name} works again",
                                      level=INFO)] + signals
                entry["failures"], entry["down"] = 0, False
            for signal in signals:
                if self.scope and signal.tag not in ("", self.scope):
                    self.log(f"[signals] {source.name}: dropped a [{signal.tag}] {signal.kind} line: "
                             f"this instance is scoped to {self.scope}")
                    continue
                new.append(self._queue(signal.record(now, source.name), key=signal.key))
        new.extend(self._take_inbox(now))
        return list(filter(None, new))

    def _queue(self, record: dict, *, key: str | None = None) -> dict | None:
        if key is not None and _has_bus and seen_before(
            self.data.setdefault("seen_ids", {}), record["source"], record["id"]
        ):
            self.log(f"[signals] {record['source']}: dropped duplicate id {record['id']!r}")
            return None
        self.data["pending"].append(record)
        self._append_log(record)
        return record

    def _take_inbox(self, now: float) -> List[dict]:
        """Queue every signal dropped in the inbox; a file that isn't one becomes an inbox_bad line."""
        new, taken = [], []
        for path in sorted((self.state_dir / INBOX).glob("*.json")):
            try:
                signal = Signal(**json.loads(path.read_text(encoding="utf-8")))
            except Exception as exc:  # noqa: BLE001 - a bad drop must never stop the watch
                self.log(f"[signals] inbox {path.name}: {exc!r}")
                bad = path.with_name(path.name + ".bad")
                os.replace(path, bad)
                signal = Signal("inbox_bad", f"unreadable signal in the inbox: {exc!r}",
                                f"read {bad}; whoever dropped it may be waiting on you")
            else:
                taken.append(path)
            record = self._queue(signal.record(now, INBOX), key=signal.key)
            if record is not None:
                new.append(record)
        if taken:
            self.save()  # queued before the files go: a crash here repeats a line, never loses one
            for path in taken:
                path.unlink()
        return new

    # --- waking and flushing --------------------------------------------------------------------
    def due(self) -> bool:
        self._load()
        now = self.clock()
        return any(record["due"] <= now for record in self.data["pending"])

    def flush(self, push: Callable[[list[str]], bool | None] | None = None, *,
              stop: Optional[Event] = None,
              delivery: Optional[contextlib.AbstractContextManager] = None) -> List[str]:
        """Empty the queue, urgent first then oldest first. A push must succeed before it is emptied."""
        with contextlib.ExitStack() as finish, self._transaction():
            pending = sorted(self.data["pending"], key=lambda r: (LEVEL_ORDER.index(r["level"]), r["ts"]))
            if push is not None:
                # A briefing may have flushed the due lines since due(); check again under the lock.
                if not any(r["due"] <= self.clock() for r in pending):
                    return []
                # Guard the push and save, not the wait for the briefing's state lock.
                if delivery is not None:
                    finish.enter_context(delivery)
                if stop is not None and stop.is_set():
                    return []
                if push([render(r) for r in pending]) is False:
                    return []  # the receiver is busy; leave the batch pending
            self.data["pending"] = []
            self.data["last_flush"] = self.clock()
        return [render(r) for r in pending]

    def wait(self, emit: Callable[[list[str]], bool | None], stop: Event | None = None,
             delivery: Optional[contextlib.AbstractContextManager] = None) -> bool:
        """Wait for a batch, or return False if the lock is busy. With stop, retry and push until stopped."""
        while stop is None or not stop.is_set():
            with watch_lock(self.state_dir) as held:
                if held:
                    while stop is None or not stop.is_set():
                        self.poll(catch_exit=stop is not None)
                        if self.due():
                            if stop is None:
                                emit(self.flush())
                                return True
                            if stop.is_set():
                                break  # the session ended while polling; leave the lines queued
                            self.flush(push=emit, stop=stop, delivery=delivery)
                        delay = max(1.0, min(MAX_SLEEP, self.next_event() - self.clock()))
                        if stop is None:
                            time.sleep(delay)
                        elif stop.wait(delay):
                            break
                    return True
            if stop is None:
                return False
            stop.wait(MAX_SLEEP)
        return True

    def next_event(self) -> float:
        """When something may next need doing: a source's next poll, or a pending signal's deadline."""
        self._load()
        times = [self.data["sources"].get(s.name, {}).get("last_poll", 0) + s.every for s in self.sources]
        times += [r["due"] for r in self.data["pending"]]
        return min(times) if times else self.clock() + 60

    # --- files ----------------------------------------------------------------------------------
    def save(self) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=1, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)

    def _append_log(self, record: dict) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        with open(self.state_dir / "log.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
