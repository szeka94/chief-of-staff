"""News: what a release changed in how the agents work, one line per note, once per home.

A default source. It runs in the manager's home and in every initiative manager's home (`core`
links to the same folder), and passes on each note in `core/news/` that is for this kind of home
(`for`) and that this home hasn't had yet:

    INFO news: Attention is new → read /…/core/news/2026-12-06-attention.md and follow it

The manager and the initiative managers run all day; a changed skill reaches them only at their
next start, and a new hub tool only after a restart. The watch is a fresh process on every wake, so
after a pull this source runs in every home without a restart, and tells each one.

- **Once.** `memory["had"]` keeps the ids passed on (and those counted as had), only of notes
  still in the folder, so it never outgrows it. File-name order, so notes arrive as they shipped.
- **The baseline.** On the first poll, a note dated on or before the day the home was made is
  counted as had and not sent: a fresh install starts with the skills those notes describe. That
  day is when the home's `mission.md` was first committed, or the stamp's install day for a
  non-git home (today if neither applies). A home made earlier that pulls several releases at
  once gets every note it hasn't had, one line each. The signals-bus note is sent on the first
  poll in bus mode regardless of install date: its advice is not in the default skills. Notes in
  BUS_ONLY wait for bus mode.
- **Fail loudly.** A broken note raises: it shipped with core, so it is fixed, not skipped.

The format of a note: core/news/README.md.
"""

from __future__ import annotations

import datetime
import re
import subprocess
from pathlib import Path
from typing import Dict, List, Optional

import backup_ask
import instance
from release.version import read_stamp
from watch import INFO, Signal, Source

BUS_ONLY = ("signals-bus", "bus-signals-tool")  # notes for homes on the signals bus only

FOR = {"manager": ("manager", "both"), "initiative": ("initiative-manager", "both")}
NAME = re.compile(r"(\d{4}-\d{2}-\d{2})-([a-z0-9]+(?:-[a-z0-9]+)*)\.md")


def read_note(path: Path) -> Dict[str, str]:
    """A note's front matter, with its date; raises ValueError saying what is wrong."""
    m = NAME.fullmatch(path.name)
    if not m:
        raise ValueError(f"{path.name}: name it YYYY-MM-DD-<id>.md (lowercase-with-dashes id)")
    lines = path.read_text(encoding="utf-8").splitlines()
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if not lines or lines[0].strip() != "---" or end is None:
        raise ValueError(f"{path.name}: no front matter between --- lines")
    meta: Dict[str, str] = {}
    for line in lines[1:end]:
        key, sep, value = line.partition(":")
        key, value = key.strip(), value.strip()
        if not key or key.startswith("#"):
            continue
        if not sep:
            raise ValueError(f"{path.name}: not `key: value`: {line.strip()!r}")
        if key != "title":
            value = re.sub(r"\s+#.*", "", value)          # a comment after the value
        meta[key] = value.strip("\"'")
    if meta.get("id") != m.group(2):
        raise ValueError(f"{path.name}: id is {meta.get('id')!r}, but the name says {m.group(2)!r}")
    if meta.get("for") not in ("manager", "initiative-manager", "both"):
        raise ValueError(f"{path.name}: for must be manager, initiative-manager or both")
    if meta.setdefault("restart", "false") not in ("true", "false"):
        raise ValueError(f"{path.name}: restart must be true or false")
    if not meta.get("title"):
        raise ValueError(f"{path.name}: title is missing")
    if not "".join(lines[end + 1:]).strip():
        raise ValueError(f"{path.name}: the note has no body")
    meta["date"] = m.group(1)
    return meta


def _git(home: Path, *args: str) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(
            ["git", "-C", str(home), *args], capture_output=True, text=True, timeout=15, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def made_on(home: Path) -> str:
    """Use the first mission commit, or the install stamp for a non-git home."""
    log = _git(home, "log", "--diff-filter=A", "--date=short", "--format=%ad", "--", "mission.md")
    out = log.stdout.split() if log is not None else []
    if not out and (log is None or log.returncode) and (home / ".cos").is_dir():
        repo = _git(home, "rev-parse", "--git-dir")
        if repo is None or repo.returncode:
            stamp = read_stamp(home)
            if stamp is not None:
                return stamp.installed
    return out[-1] if out else datetime.date.today().isoformat()


class News(Source):
    every = 600
    home: Optional[Path] = None    # default: $MANAGER_HOME or this repo
    folder: Path = Path(__file__).resolve().parents[1] / "news"     # core/news

    def poll(self, memory: dict) -> List[Signal]:
        inst = instance.load(self.home)
        bus_enabled = getattr(inst.signals, "engine", "watch") == "bus"
        notes = {p: read_note(p) for p in sorted(self.folder.glob("*.md")) if p.name != "README.md"}
        first = "had" not in memory
        since = made_on(inst.home) if first else ""
        had = set(memory.get("had", []))
        signals: List[Signal] = []
        for path, meta in notes.items():
            if meta["id"] in BUS_ONLY and not bus_enabled:
                continue
            if meta["id"] == "backup-ask" and (
                inst.kind != "manager" or not backup_ask.needs_backup_reminder(inst.home)
            ):
                continue
            if meta["id"] in had or meta["for"] not in FOR[inst.kind]:
                continue
            had.add(meta["id"])
            if first and meta["date"] <= since and meta["id"] not in ("signals-bus", "backup-ask"):
                continue                       # older than the home: it starts with this already
            restart = " (it brings a hub tool: you have it after a restart, the note says how)" \
                if meta["restart"] == "true" else ""
            signals.append(Signal("news", meta["title"] + restart,
                                  f"read {path} and follow it", level=INFO))
        ids = {meta["id"] for meta in notes.values()}
        memory["had"] = sorted(i for i in had if i in ids)
        return signals
