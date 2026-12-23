"""Register `journal`: append a stamped line to the caller's own journal and commit it."""

from __future__ import annotations

import os
import re
import subprocess
import time
from collections.abc import Callable, Sequence
from datetime import datetime
from functools import partial
from importlib import import_module
from pathlib import Path
from typing import Any, Protocol, cast

import worker_reports

from .catalog import ToolSpec

TAG = re.compile(r"[a-z0-9][a-z0-9_.-]*")
WAITS, WAIT = 15, 0.2  # looks, and seconds between them, for a `.git` that a running sandbox put there
SUBJECT = 72  # characters of the entry kept in the commit subject
_HEADER = (
    "# Journal\n\nToday only; earlier days are in `archive/journal/YYYY-MM-DD.md`.\n"
    "Append only, newest at the bottom, under today's heading:\n"
    "`HH:MM [tag] what happened, what was decided, what to check next`.\n"
)

DESCRIPTION = (
    "Append one line to your own journal.md, under today's heading, stamped with the time from the "
    "clock: HH:MM [tag] text. Then commit journal.md and the files you changed with it, by explicit "
    "path, in one commit that leaves anything else staged in the repo alone. Use it for every journal "
    "entry instead of date and echo >> journal.md. It never pushes."
)


class _Instance(Protocol):
    home: Path
    kind: str
    initiative: str


class _Session(Protocol):
    manager_home: Path | None
    now: Callable[[], float]

    directory: Callable[[], Any]

    @property
    def inst(self) -> _Instance: ...

    @property
    def manages(self) -> bool: ...


def _refused(text: str) -> Exception:
    return cast(Callable[[str], Exception], import_module("hubtools.base").Refused)(text)


def _others(session: _Session) -> list[Path]:
    """The homes inside the caller's that belong to an initiative manager, not to the caller."""
    if session.inst.kind != "manager":
        return []
    return [p.resolve() for p in import_module("instance").initiative_managers(session.inst.home).values()]


def _inside(home: Path, path: Path) -> list[Path]:
    """The folders between the home and this path."""
    return [folder for folder in path.parents if folder != home and folder.is_relative_to(home)]


def _repository(home: Path, path: Path) -> str:
    """Why git must not touch this file: it is in a repository inside the home, whose settings git would follow.

    An empty `.git` counts too: a worker could fill it before the commit.
    """
    for folder in _inside(home, path):
        git = folder / ".git"
        if worker_reports.empty(git):
            return (
                f"{folder} holds an empty .git. A Codex worker's sandbox puts one there while a command of the "
                "worker runs, and takes it away after. Try again in a minute, and leave the folder be"
            )
        if git.exists() or git.is_symlink():
            return (
                f"it is in a repository inside your home ({folder}), whose settings can run code. "
                "Don't delete or move its .git, it may be somebody's work: the owner decides what becomes of it"
            )
    own = worker_reports.holding(path)
    return worker_reports.warning(own) if own else ""


def _working(session: _Session, own: Path) -> bool:
    """Whether a Codex worker may still be running that has this folder."""
    try:
        agents = session.directory().agents.values()
    except import_module("hubtools.base").Refused:  # Herdr can't say
        return True
    return any(a.app == "codex" and own.name == worker_reports.PREFIX + Path(a.cwd).name for a in agents)


def _wait_for_sandboxes(session: _Session, home: Path, paths: Sequence[Path]) -> None:
    """Wait for the empty `.git` of a running command to go; take away the one a killed worker left."""
    folders = {folder for path in paths for folder in _inside(home, path)}
    for _ in range(WAITS):
        held = [folder for folder in folders if worker_reports.empty(folder / ".git")]
        if not held:
            return
        time.sleep(WAIT)
    for folder in held:
        if worker_reports.holding(folder) == folder and not _working(session, folder):
            worker_reports.tidy(folder)


def _own_paths(session: _Session, files: Sequence[object]) -> list[Path]:
    home = session.inst.home.resolve()
    others = _others(session)
    out: list[Path] = []
    for raw in files:
        if not isinstance(raw, str) or not raw.strip():
            raise _refused("files: each one a path in your home")
        given = Path(raw.strip())
        path = Path(os.path.normpath(given if given.is_absolute() else home / given))
        resolved = path.resolve()
        if not resolved.is_relative_to(home) or ".git" in resolved.relative_to(home).parts:
            raise _refused(f"{raw}: not in your home ({home}): you commit only your own records")
        if resolved.is_dir():
            raise _refused(f"{raw}: a folder: name the files")
        owner = next((o for o in others if resolved.is_relative_to(o)), None)
        if owner is not None:
            raise _refused(f"{raw}: that is {owner.name}'s initiative manager's home: it commits its own files")
        if resolved not in out:
            out.append(resolved)
    _wait_for_sandboxes(session, home, out)
    for path in out:
        if why := _repository(home, path):
            raise _refused(f"{path.relative_to(home)}: {why}. Nothing was written")
    return out


def entry_line(stamp: datetime, tag: str, text: str) -> str:
    """The journal line, on one line whatever the text held."""
    return f"{stamp:%H:%M} [{tag}] {' '.join(text.split())}"


def append(journal: Path, day: str, line: str) -> None:
    """Add the line under today's heading, adding the heading (or the file) when missing."""
    text = journal.read_text(encoding="utf-8") if journal.exists() else ""
    add = "" if text else _HEADER
    if text and not text.endswith("\n"):
        add += "\n"
    if not re.search(rf"^## {re.escape(day)}[ \t]*$", text, re.MULTILINE):
        add += ("" if (text + add).endswith("\n\n") else "\n") + f"## {day}\n\n"
    with journal.open("a", encoding="utf-8") as fh:
        fh.write(add + line + "\n")


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=60, check=False)


def commit(home: Path, paths: Sequence[Path], subject: str) -> str:
    """Commit exactly these paths; what others staged stays staged. Returns what happened."""
    top = _git(home, "rev-parse", "--show-toplevel")
    if top.returncode != 0:
        return "not committed: your home isn't in a git repo"
    repo = Path(top.stdout.strip()).resolve()
    names = [str(p.relative_to(repo)) for p in paths]
    for path in paths:  # again, for all: one may have come while another was waited for
        if stop := _repository(home, path):
            return f"not committed: {path.relative_to(home)}: {stop}"
    added = _git(repo, "add", "--", *names)
    if added.returncode != 0:
        return "not committed: git add: " + (added.stderr.strip().splitlines() or ["failed"])[-1]
    done = _git(repo, "commit", "--quiet", "-m", subject, "--only", "--", *names)
    if done.returncode != 0:
        why = (done.stderr.strip() or done.stdout.strip()).splitlines() or ["failed"]
        return "not committed: git commit: " + why[-1]
    head = _git(repo, "rev-parse", "--short", "HEAD").stdout.strip()
    return f"committed {head} ({', '.join(names)})"


def journal(session: _Session, text: str, tag: str = "", files: list[str] | None = None) -> str:
    """Append the stamped line to the caller's own journal, then commit it with the named files."""
    if not session.manages:
        raise _refused("only the manager and initiative managers keep a journal")
    if not isinstance(text, str) or not text.strip():
        raise _refused("text is empty")
    inst = session.inst
    tag = (tag or (inst.initiative if inst.kind == "initiative" else "global")).strip().lower()
    if not TAG.fullmatch(tag):
        raise _refused(f"{tag!r}: a tag is global or an initiative's folder name")
    if files is not None and not isinstance(files, list):
        raise _refused("files: a list of paths in your home")
    home = inst.home.resolve()
    journal_file = home / "journal.md"
    paths = [journal_file, *(p for p in _own_paths(session, files or []) if p != journal_file)]
    stamp = datetime.fromtimestamp(session.now()).astimezone()
    line = entry_line(stamp, tag, text)
    append(journal_file, stamp.date().isoformat(), line)
    subject = f"{tag}: {' '.join(text.split())}"
    if len(subject) > SUBJECT:
        subject = subject[: SUBJECT - 1].rstrip() + "…"
    return f"journal: {line}\n{commit(home, paths, subject)}"


def specs(session: _Session) -> dict[str, ToolSpec]:
    """Offer `journal` to the manager and initiative managers, in their own home."""
    if not session.manages:
        return {}
    schema: dict[str, object] = {
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "what happened, what was decided, what to check next"},
            "tag": {
                "type": "string",
                "description": (
                    "global, or an initiative's folder name; none: "
                    + ("yours" if session.inst.kind == "initiative" else "global")
                ),
            },
            "files": {
                "type": "array",
                "items": {"type": "string"},
                "description": (
                    "other files in your home you changed with this entry (state.md, TODO.md, a report), "
                    "relative to your home: committed with it"
                ),
            },
        },
        "required": ["text"],
        "additionalProperties": False,
    }
    return {
        "journal": {
            "name": "journal",
            "description": DESCRIPTION,
            "inputSchema": schema,
            "handler": partial(journal, session),
        }
    }
