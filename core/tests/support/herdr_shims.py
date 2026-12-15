#!/usr/bin/env python3
"""Serve the smoke test's Herdr and core commands out of a JSON file."""

from __future__ import annotations

import fcntl
import json
import os
import sys
from pathlib import Path


def install(bin_dir: Path) -> None:
    for name in ("hc", "herdr-app"):
        (bin_dir / name).symlink_to(Path(__file__).resolve())


def _labels(row, entries):
    for entry in entries:
        key, value = entry.split("=", 1)
        if value:
            row[key] = value
        else:
            row.pop(key, None)


def hc(state, args):
    op = args[0]
    if op == "ls":
        terms = state["terminals"]
        if "--label" in args:
            key, value = args[args.index("--label") + 1].split("=", 1)
            terms = [t for t in terms if state["labels"].get(t["address"], {}).get(key) == value]
        return {"terminals": terms}
    if op == "label":
        row = state["labels"].setdefault(args[1], {})
        _labels(row, (arg for arg in args[2:] if not arg.startswith("--")))
        state["registrations"].append(dict(row))
        return {"ok": True}
    if op == "get":
        return {"labels": state["labels"].get(args[1], {})}
    if op == "read":
        return {"text": state.get("screens", {}).get(args[1], "")}
    if op == "send":
        state.setdefault("sent", []).append(args[1:3])
        return {"ok": True}
    raise ValueError(f"unsupported hc command: {args}")


def window(state, args):
    if args == ["ls"]:
        return {"spaces": state["spaces"]}
    if args[:2] == ["do", "tab.close"]:
        tab_id = json.loads(args[2])["id"]
        for space in state["spaces"]:
            gone = {t["terminal"] for tab in space["tabs"] if tab["id"] == tab_id for t in tab["terminals"]}
            space["tabs"] = [tab for tab in space["tabs"] if tab["id"] != tab_id]
            state["terminals"] = [t for t in state["terminals"] if t["address"] not in gone]
        state["spaces"] = [space for space in state["spaces"] if space["tabs"]]
        return {"ok": True}
    raise ValueError(f"unsupported herdr-app command: {args}")


def _run(path: Path, tool: str, args: list[str]) -> dict:
    state = json.loads(path.read_text(encoding="utf-8"))
    if os.environ["HC_SESSION"] != state["session"] or os.environ["HERDR_APP_HOME"] != state["herdr_home"]:
        raise ValueError("the command left the demo place")
    state["calls"].append([tool, *args])
    result = (hc if tool == "hc" else window)(state, args)
    draft = path.with_suffix(".tmp")
    draft.write_text(json.dumps(state), encoding="utf-8")
    draft.replace(path)
    return result


def main() -> int:
    path = Path(os.environ["COS_DEMO_SHIM_STATE"])
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        result = _run(path, Path(sys.argv[0]).name, sys.argv[1:])
    sys.stdout.write(json.dumps(result) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
