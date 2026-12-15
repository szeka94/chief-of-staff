#!/usr/bin/env python3
"""The manager's daily tidy: TODO.md and journal.md keep only today; earlier days go to archive/.

    archive.py [--home PATH] [--settle SECONDS]

TODO.md
  - An item ticked today (anywhere in the file) moves under `## Done today`, stamped
    ` ✅ <today>` if it carries no date.
  - An item done on an earlier day moves to `archive/todos/<that day>.md`.
journal.md
  - Keeps its header and today's `## YYYY-MM-DD` section; earlier days move to
    `archive/journal/<day>.md`. Today's heading is added when missing.

Run it on every TODO.md change and daily just after midnight (examples in core/scheduling/).
Safe to run by hand, any number of times: it writes only when something moves, and replaces
files atomically. The repo is found from this file's place (or $MANAGER_HOME, or --home).
Written for the Python that ships with macOS (3.9) as well as newer ones.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import paths

TICKED = re.compile(r"^\s*- \[[xX]\] ")
DONE_DATE = re.compile(r"✅ (\d{4}-\d{2}-\d{2})")
DONE_HEADING = "## Done today"
DAY_HEADING = re.compile(r"^## (\d{4}-\d{2}-\d{2})")


def write_atomic(path: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def append_day(folder: Path, day: str, header: str, text: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    f = folder / f"{day}.md"
    if not f.exists():
        f.write_text(header, encoding="utf-8")
    with open(f, "a", encoding="utf-8") as fh:
        fh.write(text)


def tidy_todo(home: Path, today: str) -> None:
    todo = home / "TODO.md"
    if not todo.exists():
        return
    original = todo.read_text(encoding="utf-8")
    body: list[str] = []
    today_done: list[str] = []
    earlier: dict[str, list[str]] = {}
    in_done = False
    for line in original.splitlines():
        if line.startswith("## "):
            in_done = line.strip() == DONE_HEADING
            if in_done:
                continue
        if not TICKED.match(line):
            if not (in_done and not line.strip()):
                body.append(line)
            continue
        item = line.strip()
        m = DONE_DATE.search(item)
        if not m:
            item += f" ✅ {today}"
        day = m.group(1) if m else today
        (today_done if day >= today else earlier.setdefault(day, [])).append(item)
    while body and not body[-1].strip():
        body.pop()
    text = "\n".join(body) + "\n"
    if today_done:
        text += f"\n{DONE_HEADING}\n" + "\n".join(today_done) + "\n"
    for day, items in sorted(earlier.items()):
        header = (
            f"# Done and dropped on {day}\n\n"
            "From TODO.md. ✅ = done, ✖ = dropped (with why).\n\n"
        )
        append_day(home / "archive" / "todos", day, header, "\n".join(items) + "\n")
    if text != original:
        write_atomic(todo, text)


def roll_journal(home: Path, today: str) -> None:
    journal = home / "journal.md"
    if not journal.exists():
        return
    original = journal.read_text(encoding="utf-8")
    header: list[str] = []
    sections: list[tuple[str, list[str]]] = []
    for line in original.splitlines():
        m = DAY_HEADING.match(line)
        if m:
            sections.append((m.group(1), [line]))
        elif sections:
            sections[-1][1].append(line)
        else:
            header.append(line)
    keep = [s for s in sections if s[0] >= today]
    old = [s for s in sections if s[0] < today]
    if not any(day == today for day, _ in keep):
        keep.append((today, [f"## {today}", ""]))
    text = "\n".join(header).rstrip() + "\n\n"
    text += "\n".join("\n".join(lines).rstrip() + "\n" for _, lines in keep)
    for day, lines in old:
        head = f"# Journal: {day}\n\nToday's journal: journal.md. Earlier days: archive/journal/.\n\n"
        append_day(home / "archive" / "journal", day, head, "\n".join(lines).rstrip() + "\n\n")
    if text != original:
        write_atomic(journal, text)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--home", help="the manager's repo (default: $MANAGER_HOME, else the home this file was called through)")
    ap.add_argument("--settle", type=float, default=0.0,
                    help="seconds to wait first, so an editor finishes saving (the file watchers use 2)")
    args = ap.parse_args()
    home = paths.home(explicit=args.home, called=__file__)
    if args.settle:
        time.sleep(args.settle)
    today = date.today().isoformat()
    tidy_todo(home, today)
    roll_journal(home, today)


if __name__ == "__main__":
    main()
