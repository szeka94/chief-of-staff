"""Run the signals bus without a session or a Herdr connection."""

from __future__ import annotations

import fcntl
import json
import os
import re
import sys
from argparse import Namespace
from collections.abc import Callable, Generator, Iterator, Mapping
from contextlib import ExitStack, closing, contextmanager
from dataclasses import asdict, dataclass, field
from datetime import timedelta
from functools import partial
from importlib import import_module
from itertools import chain
from math import isfinite
from pathlib import Path
from threading import Event as StopEvent
from typing import cast
from zoneinfo import ZoneInfo

import paths
import place
from bus import (
    bookmarks,
    claims,
    diagram,
    digest,
    fixtures,
    lookup,
    proc,
    replay,
    router,
    source_spec,
    tree,
    tree_loader,
)
from bus.connector import claim_lock
from bus.entries import EventTrace, make_event, make_source
from bus.event import Event, FactValue
from bus.ingest import Ingest, Seen
from bus.levels import IMPORTANT, URGENT, BusSettings
from bus.listeners import MANAGER, OWNER, branch_owner, im
from bus.log import Log
from bus.runner import RawPollEvent, Runner, RunnerConfig
from specialists import registry

_POLL_SECONDS = 1.0
_SOURCE_STEM = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]*")


@dataclass(frozen=True)
class ServiceEnv:
    """Install paths, time and process dependencies for the service."""

    home: Path
    root: Path
    clock: Callable[[], float]
    sleep: Callable[[float], None]
    tz: ZoneInfo
    env: Mapping[str, str]
    run_proc: proc.ProcRunner = proc.run


@dataclass(frozen=True)
class EmitRequest:
    """Fields of a signal from outside the polling loop."""

    kind: str
    text: str
    action: str = ""
    level: str = IMPORTANT
    key: str | None = None
    source: str = "emit"
    facts: Mapping[str, FactValue] = field(default_factory=dict)


def _read(path: Path) -> dict[str, object]:
    try:
        raw: object = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(raw, dict):
        raise TypeError(f"{path}: expected a JSON object")
    return cast(dict[str, object], raw)


def _save(path: Path, data: Mapping[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, allow_nan=False, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def _source_name(scope: str, stem: str) -> str:
    if not _SOURCE_STEM.fullmatch(stem):
        raise ValueError(f"invalid classic source name: {stem!r}")
    return f"{scope}.{stem}" if scope else stem


def _homes(home: Path) -> dict[str, Path]:
    initiatives = cast(dict[str, Path], import_module("instance").initiative_managers(home))
    for name in initiatives:
        im(name)  # Reject names that cannot be used as bus listeners.
    return {"": home, **initiatives}


def _carry_sources(state: dict[str, object], scope: str, folder: Path) -> int:
    sources = cast(dict[str, dict[str, object]], state.get("sources", {}))
    for stem, previous in sources.items():
        path = folder / f"{_source_name(scope, stem)}.json"
        if not path.exists():
            _save(path, {"bookmark": previous["memory"], "last_run": previous["last_poll"]})
    return len(sources)


def _carry_pending(state: dict[str, object], scope: str, ingest: Ingest) -> int:
    pending = cast(list[dict[str, object]], state.get("pending", []))
    seen = cast(dict[str, list[str]], state.get("seen_ids", {}))
    for record in pending:
        stem = cast(str, record["source"])
        ident = record.get("id")
        key = ident.split(":", 1)[1] if isinstance(ident, str) and ident in seen.get(stem, ()) else record.get("key")
        ingest.take(
            {**record, "key": key}, _source_name(scope, stem), forced_facts={"initiative": scope} if scope else None
        )
    return len(pending)


def carry_over(
    home: Path, bus_dir: Path, ingest: Ingest, *, now: float, homes: Mapping[str, Path] | None = None
) -> bool:
    """Import classic state once, after the caller has locked the polling homes."""
    marker = bus_dir / "carried_over.json"
    if marker.exists():
        return False
    sources = pending = 0
    for scope, target in (homes if homes is not None else _homes(home)).items():
        state = _read(target / ".signals" / "state.json")
        sources += _carry_sources(state, scope, bus_dir / "sources")
        pending += _carry_pending(state, scope, ingest)
    _save(marker, {"ts": now, "sources": sources, "pending": pending})
    return True


def rewind_slept(state_dir: Path, seconds: float) -> int:
    """Backdate saved source schedules to exercise the missed-run policy."""
    if not isfinite(seconds) or seconds < 0:
        raise ValueError("sleep duration must be finite and non-negative")
    count = 0
    for path in sorted(state_dir.glob("*.json")):
        state = _read(path)
        updates = {
            key: value - seconds
            for key in ("last_run", "next_run")
            if isinstance(value := state.get(key), (float, int)) and not isinstance(value, bool)
        }
        if updates:
            _save(path, {**state, **updates})
            count += 1
    return count


@contextmanager
def _service_lock(folder: Path) -> Iterator[None]:
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "service.lock").open("a+", encoding="utf-8") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("a signals bus service is already running") from None
        lock.truncate(0)
        lock.write(f"{os.getpid()}\n")
        lock.flush()
        yield


def _settings(home: Path) -> BusSettings:
    inst = import_module("instance").load(home)
    if inst.kind != "manager":
        raise ValueError("the signals bus runs from the manager home")
    settings = cast("BusSettings | None", inst.signals)
    if settings is None or settings.engine != "bus":
        raise ValueError('the signals engine is "watch"; set [signals] engine = "bus" to use the bus')
    return settings


def _decision(
    event: Event,
    root: tree.Tree,
    clock: Callable[[], float],
    label: object,
    *,
    known: set[str],
    lookups: tree.LookupAsk,
) -> tree.Decision:
    if not isinstance(label, str) or not (match := tree.find_leaf(root, label)):
        return tree.classify(event, root, clock=clock, lookups=lookups)
    path, leaf = match
    refused = isinstance(leaf, tree.Drop) and event.level == URGENT
    if refused:
        leaf = tree.Route(branch_owner(path, known), level=URGENT)
    labels = ((label,) if path else ()) + (leaf.labels if isinstance(leaf, tree.Route) else ())
    return tree.Decision(path, leaf, labels, "source", drop_refused=refused)


class _Pipeline:
    def __init__(self, service: Service, homes: Mapping[str, Path], settings: BusSettings) -> None:
        self.ctx, self.log, self.folder = service.ctx, service.log, service.folder
        user_home = paths.user_home(self.ctx.env)
        standing = registry.listeners(self.ctx.home, user_home=user_home)
        self.specialist_check = partial(registry.validate_listener, self.ctx.home, user_home=user_home)
        self.settings, self.known = settings, {MANAGER, *(im(scope) for scope in homes if scope), *standing}
        self.root, self.problem = tree_loader.load(self.ctx.home / "signals" / "tree.py")
        self.lookups = service.lookups()
        tail = self.log.tail_seq()
        for listener in sorted(self.known | {OWNER}):
            bookmarks.ensure(self.folder / "bookmarks", listener, tail)

    def ingest(self, label: object = None) -> Ingest:
        return Ingest(Seen(self.folder / "seen"), self.ctx.clock, on_event=lambda event: self._record(event, label))

    def _record(self, event: Event, label: object) -> Event:
        decision = _decision(event, self.root, self.ctx.clock, label, known=self.known, lookups=self.lookups.ask)
        trace = EventTrace(
            decision.labels,
            decision.classified_by,
            decision.confidence,
            decision.steps,
            decision.unsure_at,
            decision.drop_refused,
            decision.cost_ms,
        )
        entry = make_event(event, trace)
        deliveries = router.route(
            event, decision, self.known, settings=self.settings, specialist_check=self.specialist_check
        )
        self.log.append(entry)
        for delivery in deliveries:
            self.log.append(delivery)
        return event

    def take(self, raw: RawPollEvent) -> tuple[Event | None, bool]:
        return self.ingest(raw.raw.get("label")).take(
            raw.raw, raw.source, forced_facts={"initiative": raw.scope} if raw.scope else None
        )

    def _drop(self, path: Path, scope: str) -> str:
        try:
            _, duplicate = self.take(RawPollEvent(_source_name(scope, "inbox"), _read(path), scope))
        except (TypeError, ValueError):
            path.replace(path.with_suffix(".json.bad"))
            sys.stderr.write(f"cos-bus: invalid inbox drop {path.name}\n")
            return "invalid"
        path.unlink()
        return "duplicates" if duplicate else "events"

    def inbox(self, homes: Mapping[str, Path], counts: dict[str, int]) -> None:
        for scope, home in homes.items():
            for path in sorted((home / ".signals" / "inbox").glob("*.json")):
                counts[self._drop(path, scope)] += 1

    def count(self, raw: RawPollEvent) -> str:
        try:
            _, duplicate = self.take(raw)
        except (TypeError, ValueError):
            sys.stderr.write(f"cos-bus: {raw.source}: invalid event\n")
            return "invalid"
        return "duplicates" if duplicate else "events"


class Service:
    """Poll one install, or publish a signal alongside the polling process."""

    def __init__(self, ctx: ServiceEnv) -> None:
        self.ctx = ctx
        self.folder = ctx.home / ".signals" / "bus"
        self.log = Log(self.folder / "log", ctx.clock)
        self._problem = ""

    def _place_env(self) -> dict[str, str]:
        ctx = self.ctx
        at = place.load(ctx.home, env=ctx.env, user_home=paths.user_home(ctx.env))
        env = dict(ctx.env)
        if not at.primary:
            env.pop("HERDR_HOME", None)
        env.update(at.env())
        return env

    def lookups(self) -> lookup.Lookups:
        """Set up the approved lookup programs for one evaluation pass."""
        ctx = self.ctx
        specs = lookup.load_lookups(ctx.home, self.folder)
        return lookup.Lookups(specs, env=self._place_env() if specs else {}, cwd=ctx.home, run_proc=ctx.run_proc)

    def _runner(self, homes: Mapping[str, Path]) -> Runner:
        ctx = self.ctx
        env = self._place_env()
        specs = source_spec.load_all(ctx.home, ctx.root, self.folder)
        if any(homes.get(spec.scope) != spec.home for spec in specs):
            raise RuntimeError("initiative homes changed while acquiring watch locks; retry")
        config = RunnerConfig(self.folder / "sources", ctx.root, ctx.home, ctx.clock, ctx.tz, env, ctx.run_proc)
        for spec in specs:
            path = config.state_dir / f"{spec.name}.json"
            state = _read(path)
            last = state.get("last_run")
            if "next_run" not in state and isinstance(last, (int, float)) and spec.schedule.form == "every":
                _save(path, {**state, "next_run": last + spec.schedule.interval})
        return Runner(specs, config)

    def _step(self, homes: Mapping[str, Path], settings: BusSettings, slept: float) -> dict[str, int]:
        pipe = _Pipeline(self, homes, settings)
        if pipe.problem and pipe.problem != self._problem:
            sys.stderr.write(f"cos-bus: {pipe.problem}; using the manager route\n")
        self._problem = pipe.problem
        carry_over(self.ctx.home, self.folder, pipe.ingest(), now=self.ctx.clock(), homes=homes)
        runner = self._runner(homes)
        if slept:
            rewind_slept(runner.cfg.state_dir, slept)
        result = runner.tick()
        for notice in result.notices:
            self.log.append(
                make_source(
                    notice.source, notice.event, failures=notice.failures, detail=notice.detail, ts=self.ctx.clock()
                )
            )
        counts = {"events": 0, "duplicates": 0, "invalid": 0, "notices": len(result.notices)}
        for raw in result.events:
            counts[pipe.count(raw)] += 1
        pipe.inbox(homes, counts)
        self._finish(runner, counts, pipe.settings)
        return counts

    def _finish(self, runner: Runner, counts: dict[str, int], settings: BusSettings) -> None:
        now = self.ctx.clock()
        up = bookmarks.live_listeners(self.folder / "listeners", now, import_module("hub").pid_alive)
        states = {name: {k: v for k, v in row.items() if k != "bookmark"} for name, row in runner.states().items()}
        with claim_lock(self.folder):
            records = self.log.read()
            passed = claims.expire(claims.state(records), now=now, up=up, tz=self.ctx.tz, settings=settings)
            for entry in passed:
                self.log.append(entry)
            self._count_duplicates(counts.get("duplicates", 0), now)
            self._daily(records + passed, states, now)
        self.log.compress_closed_months(now)
        status = {
            "ts": now,
            "sources": states,
            "listeners": sorted(up),
            "counts": counts,
            "tree_problem": self._problem,
            "open_claims": {key: asdict(claim) for key, claim in claims.state(records + passed).items()},
        }
        _save(self.folder / "status.json", status)

    def _count_duplicates(self, count: int, now: float) -> None:
        if not count:
            return
        path = self.folder / "digest_state.json"
        state = _read(path)
        counts = cast(dict[str, int], state.get("duplicates", {}))
        day = digest.local_day(now, self.ctx.tz).isoformat()
        counts[day] = counts.get(day, 0) + count
        _save(path, {**state, "duplicates": counts})

    def _daily(self, records: list[dict[str, object]], states: Mapping[str, Mapping[str, object]], now: float) -> None:
        path = self.folder / "digest_state.json"
        day = digest.local_day(now, self.ctx.tz) - timedelta(days=1)
        state = _read(path)
        last_day = state.get("last_day")
        day_key = day.isoformat()
        if isinstance(last_day, str) and last_day >= day_key:
            return
        counts = cast(dict[str, int], state.get("duplicates", {}))
        if last_day is not None or any(
            isinstance(ts := row.get("ts"), (int, float)) and digest.local_day(ts, self.ctx.tz) == day
            for row in records
        ):
            for entry in digest.daily_event(
                records, states, day=day_key, now=now, tz=self.ctx.tz, duplicates=counts.get(day_key, 0)
            ):
                self.log.append(entry)
        remaining = {key: count for key, count in counts.items() if key > day_key}
        _save(path, {"last_day": day_key, **({"duplicates": remaining} if remaining else {})})

    def _ticks(self, *, slept: float = 0) -> Generator[dict[str, int], None, None]:
        settings = _settings(self.ctx.home)
        with _service_lock(self.folder), ExitStack() as locks:
            held: set[Path] = set()
            while True:
                homes = _homes(self.ctx.home)
                for home in homes.values():
                    if home not in held:
                        if not locks.enter_context(import_module("watch").watch_lock(home / ".signals")):
                            raise RuntimeError(f"a watch is already running in {home}")
                        held.add(home)
                yield self._step(homes, settings, slept)
                slept = 0

    def tick(self, *, pretend_slept: float = 0) -> dict[str, int]:
        """Take both engine locks, run one tick, and release them."""
        with closing(self._ticks(slept=pretend_slept)) as ticks:
            return next(ticks)

    def run(self, stop: StopEvent | None = None, *, pretend_slept: float = 0) -> int:
        """Hold the engine locks for the loop and release them on shutdown."""
        with closing(self._ticks(slept=pretend_slept)) as ticks:
            while stop is None or not stop.is_set():
                next(ticks)
                if stop is None or not stop.is_set():
                    self.ctx.sleep(_POLL_SECONDS)
        return 0

    def emit(self, req: EmitRequest) -> Event | None:
        """Classify and append a one-off event without taking the service lock."""
        settings = _settings(self.ctx.home)
        pipe = _Pipeline(self, _homes(self.ctx.home), settings)
        raw = vars(req)
        scope, sep, stem = req.source.rpartition(".")
        if sep:
            im(scope)
        event, duplicate = pipe.take(RawPollEvent(_source_name(scope, stem), raw, scope))
        if duplicate:
            with claim_lock(self.folder):
                self._count_duplicates(1, self.ctx.clock())
        return event


def _facts(pairs: list[str]) -> dict[str, FactValue]:
    facts: dict[str, FactValue] = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not key or not sep:
            raise ValueError("--fact needs k=v")
        facts[key] = value
    return facts


def run_cli(args: Namespace, ctx: ServiceEnv, *, stop: StopEvent | None = None) -> int:
    """Run one command against the selected install and report its result."""
    try:
        return _command(args, Service(ctx), stop)
    except (OSError, RuntimeError, SyntaxError, TypeError, ValueError) as exc:
        sys.stderr.write(f"cos-bus: {exc}\n")
        return 1
    except KeyboardInterrupt:
        return 0


def _command(args: Namespace, service: Service, stop: StopEvent | None) -> int:
    settings = _settings(service.ctx.home)
    if args.command == "run":
        return service.run(stop, pretend_slept=args.pretend_slept)
    if args.command == "tick":
        result: object = service.tick(pretend_slept=args.pretend_slept)
    elif args.command == "status":
        result = _read(service.folder / "status.json")
    elif args.command == "emit":
        event = service.emit(
            EmitRequest(
                args.kind,
                args.text,
                action=args.action,
                level=args.level,
                key=args.key,
                source=args.source,
                facts=_facts(args.fact),
            )
        )
        result = {"id": event.id} if event else {"duplicate": True}
    elif args.command == "approve":
        approval = source_spec.approve_program(service.ctx.home, service.folder, args.target, now=service.ctx.clock())
        result = approval._asdict()
    else:
        return _tool(args, service, settings)
    sys.stdout.write(json.dumps(result, sort_keys=True) + "\n")
    return 0


def _load_tree(path: Path) -> tree.Node | tree.Leaf:
    root, problem = tree_loader.load(path)
    if problem:
        raise ValueError(problem)
    return root


def _fixtures(service: Service, root: tree.Node | tree.Leaf, settings: BusSettings) -> int:
    home = service.ctx.home
    known = {MANAGER, *(im(name) for name in _homes(home) if name)}
    results = fixtures.run(root, fixtures.load(home / "signals" / "fixtures"), known_listeners=known, settings=settings)
    for row in results:
        result = "; ".join(row.problems) if row.problems else "ok"
        sys.stdout.write(f"{row.name} ({row.path}): {result}\n")
    sys.stdout.write(f"{len(results)} fixtures\n")
    return int(any(row.problems for row in results))


def _history(service: Service, days: int | None) -> Iterator[dict[str, object]]:
    history = chain(replay.classic_entries(service.ctx.home / ".signals" / "log.jsonl"), service.log.read())
    now = service.ctx.clock()
    start = None if days is None else now - days * 86400
    for row in history:
        ts = row.get("ts")
        if start is None or (isinstance(ts, (int, float)) and start <= ts <= now):
            yield row


def _tree_diagram(root: tree.Tree, ctx: ServiceEnv, *, mermaid: bool) -> str:
    validate = partial(registry.validate_listener, ctx.home, user_home=paths.user_home(ctx.env))
    for problem in tree_loader.check(root, specialist_check=validate):
        sys.stderr.write(f"cos-bus: {problem}\n")
    return diagram.mermaid(root) if mermaid else diagram.outline(root)


def _tool(args: Namespace, service: Service, settings: BusSettings) -> int:
    ctx = service.ctx
    if args.command == "digest":
        day = args.date or (digest.local_day(ctx.clock(), ctx.tz) - timedelta(days=1)).isoformat()
        states = {path.stem: _read(path) for path in (service.folder / "sources").glob("*.json")}
        records = service.log.read()
        counts = cast(dict[str, int], _read(service.folder / "digest_state.json").get("duplicates", {}))
        text = digest.saved_daily(records, day) or digest.daily(
            records, states, day=day, tz=ctx.tz, duplicates=counts.get(day, 0)
        )
    else:
        root, problem = tree_loader.load(ctx.home / "signals" / "tree.py")
        if args.command == "fixtures":
            if problem:
                raise ValueError(problem)
            return _fixtures(service, root, settings)
        if problem:
            sys.stderr.write(f"cos-bus: {problem}; using the manager route\n")
        if args.command == "tree":
            text = _tree_diagram(root, ctx, mermaid=args.mermaid)
        else:
            candidate = _load_tree(args.tree) if args.tree else root
            diff = replay.replay(_history(service, args.days), root, candidate, lookups=service.lookups().ask)
            text = json.dumps(asdict(diff), sort_keys=True)
    sys.stdout.write(text + "\n")
    return 0
