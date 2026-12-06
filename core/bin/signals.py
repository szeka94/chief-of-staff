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

The repo is found from this file's place (or $MANAGER_HOME). State: <repo>/.signals/ (git-ignored).
In an initiative manager's home (manager.toml [instance] kind = "initiative"), only lines for its
initiative, or untagged ones, are kept (core/lib/instance.py).
"""

from __future__ import annotations

import argparse
import copy
import fcntl
import os
import sys
import time
from pathlib import Path

HOME = Path(os.environ.get("MANAGER_HOME") or Path(os.path.abspath(__file__)).parents[2])
sys.path.insert(0, str(HOME / "core" / "lib"))

import instance  # noqa: E402
from watch import Watch, load_sources, render  # noqa: E402

MAX_SLEEP = 60


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--wait", action="store_true")
    mode.add_argument("--flush", action="store_true")
    mode.add_argument("--try", dest="try_name", metavar="NAME")
    mode.add_argument("--list", action="store_true")
    args = ap.parse_args()

    folders = (HOME / "core" / "sources", HOME / "sources")
    sources = load_sources(*folders)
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
        for s in sources:
            e = watch.data["sources"].get(s.name, {})
            health = "down" if e.get("down") else f"{e.get('failures', 0)} failure(s)" if e.get("failures") else "ok"
            print(f"{s.name:24} every {int(s.every):>6} s · {health}")
        print(f"pending: {len(watch.data['pending'])}")
        return 0

    watch = Watch(sources, state, scope=scope)
    if args.flush:  # safe beside a running --wait: every state change is locked and reloaded
        watch.poll()
        for line in watch.flush():
            print(line, flush=True)
        return 0

    state.mkdir(parents=True, exist_ok=True)
    lock = open(state / "watch.lock", "a+")       # not "w": a second watch must not empty the holder's pid
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("signals: a watch is already running for this repo; nothing to do", file=sys.stderr)
        return 3
    lock.truncate(0)
    lock.write(f"{os.getpid()}\n")                # whose watch it is: `cos restart` ends one a closed session left
    lock.flush()

    while True:
        watch.poll()
        if watch.due():
            for line in watch.flush():
                print(line, flush=True)
            return 0
        time.sleep(max(1.0, min(MAX_SLEEP, watch.next_event() - time.time())))


if __name__ == "__main__":
    sys.exit(main())
