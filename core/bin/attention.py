#!/usr/bin/env python3
"""Attention from a shell: what the Herdr panel (core/herdr/attention/) calls, and a way to try it.

    attention.py list [--json]              the open items, newest first
    attention.py show <id> [--json]         one item, with its file as the panel shows it
    attention.py answer <id> [--data JSON]  the answer, {choice, answers, note} (default: JSON on stdin)
    attention.py drop <id> [--note TEXT]
    attention.py discuss <id>               show the agent that raised it, or resume it (JSON out)
    attention.py raise [--data JSON]        an item (the hub's `raise` fields; default: JSON on stdin)
    attention.py install-mod                link the panel into Herdr (bin/manager does it on every run)

`--queue <folder>` (before the command) reads another queue: the tests, and trying the panel. The
default is the manager home's attention/. With --json, a failure is {"error": "..."} and exit 1.
docs/design/attention.md has the design; core/lib/attention.py the item format.

Python 3.9+, standard library only.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import List, Optional

CODE = Path(os.path.abspath(__file__)).resolve().parents[2]
sys.path.insert(0, str(CODE / "core" / "lib"))

import attention  # noqa: E402
import instance  # noqa: E402

MOD = CODE / "core" / "herdr" / "attention"


def herdr_home() -> Path:
    return Path(os.environ.get("HERDR_APP_HOME") or Path.home() / ".config" / "herdr-app")


def install_mod(target: Optional[Path] = None) -> str:
    """Link mods/attention to this home's core/herdr/attention: never over a folder, or a link to
    anything but an attention mod (another clone's is repointed)."""
    target = target or herdr_home() / "mods" / "attention"
    if not target.parent.parent.is_dir():
        return f"no Herdr home at {target.parent.parent}: nothing to do"
    if target.is_symlink():
        current = os.readlink(target)
        if Path(current) == MOD:
            return f"{target} -> {MOD} already"
        if not current.rstrip("/").endswith("core/herdr/attention"):
            raise SystemExit(f"attention: {target} links to {current}, not an attention mod; left it alone")
        target.unlink()
    elif target.exists():
        raise SystemExit(f"attention: {target} is a folder of its own; left it alone")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.symlink_to(MOD)
    return f"linked {target} -> {MOD}"


def ago(stamp: str) -> str:
    import datetime
    try:
        secs = (datetime.datetime.now() - datetime.datetime.fromisoformat(stamp)).total_seconds()
    except (TypeError, ValueError):
        return "?"
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
        if secs >= size:
            return f"{int(secs // size)}{unit}"
    return "now"


def hub_parts():
    import hub
    from herdr import Herdr
    return Herdr(), hub.Spool(hub.default_spool())


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="attention.py", description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--queue", help="the queue folder (default: <home>/attention)")
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("list")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("show")
    p.add_argument("id")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("answer")
    p.add_argument("id")
    p.add_argument("--data", help="the answer as JSON (default: read from stdin)")
    p = sub.add_parser("drop")
    p.add_argument("id")
    p.add_argument("--note", default="")
    p = sub.add_parser("discuss")
    p.add_argument("id")
    p = sub.add_parser("raise")
    p.add_argument("--data", help="the item as JSON (default: read from stdin)")
    sub.add_parser("install-mod")
    args = ap.parse_args(argv)
    home = instance.default_home()
    queue = Path(os.path.expanduser(args.queue)).resolve() if args.queue else attention.queue_dir(home)
    as_json = getattr(args, "json", False) or args.command in ("answer", "drop", "discuss", "raise")

    def fail(why: str) -> int:
        if as_json:
            print(json.dumps({"error": why}, ensure_ascii=False))
        else:
            print(f"attention: {why}", file=sys.stderr)
        return 1

    try:
        if args.command == "install-mod":
            print(install_mod())
            return 0
        if args.command == "list":
            found = attention.items(queue)
            if args.json:
                queue.mkdir(parents=True, exist_ok=True)     # the panel watches it
            if args.json:
                print(json.dumps({"queue": str(queue), "items": found}, ensure_ascii=False))
            elif not found:
                print(f"nothing needs you ({queue})")
            else:
                for i in found:
                    where = i.get("initiative") or ("manager" if i.get("role") == "manager" else "")
                    print(f"{i['id']:<36} {i.get('kind', '?'):<9} {where:<14} {ago(i.get('updated', '')):>4}  "
                          + (f"UNREADABLE: {i['error']}" if i.get("error") else i.get("title", "")))
            return 0
        if args.command == "show":
            item, body = attention.load(queue, args.id)
            item["body"] = body
            item["preview"] = attention.preview(item.get("file", ""))
            if args.json:
                print(json.dumps(item, ensure_ascii=False))
            else:
                print(Path(item["path"]).read_text(encoding="utf-8"))
            return 0
        if args.command == "raise":
            fields = json.loads(args.data if args.data is not None else sys.stdin.read() or "{}")
            raiser = {"raised_by": os.environ.get("HC_TERMINAL_ID", ""), "role": "other",
                      "raised_by_desc": "a shell", "folder": os.getcwd(),
                      "initiative": fields.pop("initiative", "") if isinstance(fields, dict) else ""}
            id, new = attention.raise_item(queue, fields, raiser)
            print(json.dumps({"id": id, "new": new}))
            return 0
        herdr, spool = hub_parts()
        if args.command == "discuss":
            out = attention.discuss(home, queue, args.id, herdr, spool)
            print(json.dumps(out, ensure_ascii=False))
            return 1 if "error" in out else 0
        if args.command == "answer":
            payload = json.loads(args.data if args.data is not None else sys.stdin.read() or "{}")
            text = attention.respond(home, queue, args.id, payload, False, "panel", herdr, spool)
        else:
            text = attention.respond(home, queue, args.id, {"note": args.note}, True, "panel", herdr, spool)
        print(json.dumps({"ok": text}, ensure_ascii=False))
        return 0
    except (ValueError, OSError, UnicodeDecodeError) as exc:
        return fail(str(exc))


if __name__ == "__main__":
    sys.exit(main())
