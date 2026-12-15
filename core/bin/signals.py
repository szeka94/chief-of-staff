#!/usr/bin/env python3
"""The manager's signal watch (the engine is core/lib/watch.py; how it works is in its docstring).

    signals.py --wait          poll the sources (core/sources/, then the fork's sources/, where a file
                               of the same name replaces core's) until a pending signal is due, then print
                               every pending line (urgent first) and exit 0. Run it in the background:
                               it prints nothing and costs nothing while quiet. Exit 3: another watch
                               is already running for this repo (nothing to do).
    signals.py --flush         print every pending line now and empty the queue (at a briefing, so
                               what was waiting rides along). Polls due sources first.
    signals.py --try <name>    poll one source once, print what it would send, save nothing. For
                               writing and testing a source.
    signals.py --list          the sources found, with their interval and health.
    signals.py --tags          tag counts in the last 30 days, marking unknown initiatives.
    signals.py --classify [N]  show how the manager tree would classify the last N signals (default 20).

The repo is found from this file's place (or $MANAGER_HOME). State: <repo>/.signals/ (git-ignored).
In an initiative manager's home (manager.toml [instance] kind = "initiative"), only lines for its
initiative, or untagged ones, are kept (core/lib/instance.py).
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
import time
from collections import deque
from collections.abc import Iterable, Iterator
from importlib import import_module
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import instance  # noqa: E402
import paths
from watch import Watch, load_sources, render  # noqa: E402

try:
    from bus import tags
except ModuleNotFoundError as exc:
    if exc.name != "bus":
        raise
    tags = None

HOME = paths.home(called=__file__)


def main() -> int:
    """Parse one watch command and run it."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--wait", action="store_true")
    mode.add_argument("--flush", action="store_true")
    mode.add_argument("--try", dest="try_name", metavar="NAME")
    mode.add_argument("--list", action="store_true")
    mode.add_argument("--tags", action="store_true")
    mode.add_argument("--classify", nargs="?", const=20, type=int, metavar="N")
    args = ap.parse_args()
    if args.classify is not None:
        if args.classify < 0:
            ap.error("--classify needs a non-negative count")
        return _run_classify(args.classify)
    return _run_tags() if args.tags else _run_watch(args)


def _run_tags() -> int:
    if tags is None:
        print("signals: --tags requires the bus package", file=sys.stderr)
        return 2
    hub = import_module("hub")
    manager_home = instance.load(HOME).parent or HOME
    for line in tags.report(HOME / ".signals" / "log.jsonl", set(hub.known(manager_home)), time.time()):
        print(line)
    return 0


def _records(lines: Iterable[str]) -> Iterator[dict[str, object]]:
    for line in lines:
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue  # A live watch may not have finished the last line.
        if isinstance(record, dict):
            yield record


def _run_classify(count: int) -> int:
    try:
        event = import_module("bus.event")
        tree = import_module("bus.tree")
        loader = import_module("bus.tree_loader")
    except ModuleNotFoundError as exc:
        if exc.name != "bus":
            raise
        print("signals: --classify requires the bus package", file=sys.stderr)
        return 2
    manager_home = instance.load(HOME).parent or HOME
    root, problem = loader.load(manager_home / "signals" / "tree.py")
    if problem:
        print(f"signals: {problem}; using the manager route", file=sys.stderr)
    try:
        with (HOME / ".signals" / "log.jsonl").open(encoding="utf-8") as journal:
            recent = deque(_records(journal), maxlen=count)
    except FileNotFoundError:
        return 0
    for record in recent:
        try:
            item = event.from_record(record)
        except (TypeError, ValueError):
            continue
        decision = tree.classify(item, root)
        label = "/".join(decision.path) or "ROOT"
        leaf = "no branch" if decision.leaf is None else repr(decision.leaf)
        print(f"{item.id or item.kind}: {label} → {leaf}")
    return 0


def _list_sources(watch: Watch) -> int:
    for s in watch.sources:
        e = watch.data["sources"].get(s.name, {})
        health = "down" if e.get("down") else f"{e.get('failures', 0)} failure(s)" if e.get("failures") else "ok"
        print(f"{s.name:24} every {int(s.every):>6} s · {health}")
    print(f"pending: {len(watch.data['pending'])}")
    return 0


def _run_watch(args: argparse.Namespace) -> int:
    folders = (paths.ROOT / "core" / "sources", HOME / "sources")
    sources = load_sources(*folders, home=None if HOME == paths.ROOT else HOME)
    state = HOME / ".signals"
    scope = instance.load(HOME).scope

    if args.try_name:
        chosen = [s for s in sources if s.name == args.try_name]
        if not chosen:
            print(f"signals: no source named {args.try_name!r} in {' or '.join(map(str, folders))} "
                  f"(found: {', '.join(s.name for s in sources) or 'none'})", file=sys.stderr)
            return 2
        chosen[0].dry_run = True
        watch = Watch(chosen, state, scope=scope)
        memory = copy.deepcopy(watch.data["sources"].get(args.try_name, {}).get("memory", {}))
        signals = chosen[0].poll(memory) or []
        for signal in signals:
            dropped = scope and signal.tag not in ("", scope)
            note = f"dropped: this instance is scoped to {scope}" if dropped else f"may wait {int(signal.wait)} s"
            print(f"{render(signal.record(0, args.try_name))}   ({note})")
        print(f"signals: {len(signals)} signal(s); nothing saved", file=sys.stderr)
        return 0

    if args.list:
        watch = Watch(sources, state, scope=scope)
        return _list_sources(watch)

    watch = Watch(sources, state, scope=scope)
    if args.flush:  # safe beside a running --wait: every state change is locked and reloaded
        watch.poll()
        for line in watch.flush():
            print(line, flush=True)
        return 0

    def emit(lines):
        for line in lines:
            print(line, flush=True)

    if watch.wait(emit):
        return 0
    print("signals: a watch is already running for this repo; nothing to do", file=sys.stderr)
    return 3


if __name__ == "__main__":
    sys.exit(main())
