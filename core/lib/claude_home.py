"""What Claude Code keeps for the user that cos reads or writes: folder trust, and transcripts.

Folder trust: Claude Code asks before it works in a folder nobody trusted, and before it adds one
with `--add-dir` ("Adding a new directory: … trust?"). A trusted folder covers the folders below it,
except one that is a repository of its own (it holds `.git`, even an empty one). An initiative
manager's home is passed with `--add-dir`, and the owner never sees the question when it starts in a
tab nobody watches: it sits there, or answers "No". So cos records the trust Claude Code would record
for that answer, `projects[<folder>].hasTrustDialogAccepted = true` in its global config: the
supported way, which Claude Code's own error message names.

Transcripts: one `<session id>.jsonl` per conversation, in `projects/<the folder, every character
but letters and digits turned into ->/`. The newest one whose first prompt is a manager's first
message is that manager's last conversation, when nothing else recorded it.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterable, Mapping
from pathlib import Path

import paths

TRUST_KEY = "hasTrustDialogAccepted"
HEAD_LINES = 40  # a transcript's first prompt is in its first lines (summaries and hooks come first)
UUID_NAME = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")


def config_dir(env: Mapping[str, str]) -> Path:
    """Claude Code's own folder: CLAUDE_CONFIG_DIR, else ~/.claude."""
    return Path(env["CLAUDE_CONFIG_DIR"]) if env.get("CLAUDE_CONFIG_DIR") else paths.user_home(env) / ".claude"


def global_config(env: Mapping[str, str]) -> Path:
    """The file its trust records are in: $CLAUDE_CONFIG_DIR/.claude.json, else ~/.claude.json."""
    if env.get("CLAUDE_CONFIG_DIR"):
        return Path(env["CLAUDE_CONFIG_DIR"]) / ".claude.json"
    return paths.user_home(env) / ".claude.json"


def _keys(folder: Path) -> list[str]:
    """The folder as given and as it really is: Claude Code keys the record by the path it was given."""
    given = str(paths.absolute(folder))
    real = str(Path(given).resolve())
    return [given] if real == given else [given, real]


def _read(path: Path) -> dict[str, object] | None:
    """The config ({} when there is none yet), or None when it isn't one readable JSON object."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def untrusted(folders: Iterable[Path], env: Mapping[str, str]) -> list[Path]:
    """The folders with no trust record of their own."""
    data = _read(global_config(env)) or {}
    projects = data.get("projects")
    projects = projects if isinstance(projects, dict) else {}

    def has(key: str) -> bool:
        entry = projects.get(key)
        return isinstance(entry, dict) and entry.get(TRUST_KEY) is True

    return [f for f in folders if not all(has(k) for k in _keys(f))]


def trust(folders: Iterable[Path], env: Mapping[str, str]) -> list[Path]:
    """Record each folder as trusted, as answering yes in Claude Code would; the folders it added.

    The rest of the config is kept as it is; it is replaced whole (written beside it, then renamed),
    so a session that reads it never sees half a file. A config it can't read is left alone
    (OSError): the owner then sees Claude Code's question, and cos says so.
    """
    wanted = list(folders)
    if not untrusted(wanted, env):
        return []
    path = global_config(env)
    data = _read(path)
    if data is None:
        raise OSError(f"{path} isn't readable JSON just now; folder trust not recorded")
    projects = data.setdefault("projects", {})
    if not isinstance(projects, dict):
        raise OSError(f"{path}: 'projects' isn't an object; folder trust not recorded")
    added: list[Path] = []
    for folder in wanted:
        for key in _keys(folder):
            entry = projects.setdefault(key, {})
            if isinstance(entry, dict) and entry.get(TRUST_KEY) is not True:
                entry[TRUST_KEY] = True
                if folder not in added:
                    added.append(folder)
    if not added:
        return []
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.cos-{os.getpid()}")
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(data, out, indent=2)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    return added


def transcripts(folder: Path, env: Mapping[str, str]) -> Path:
    """Where Claude Code keeps the transcripts of sessions started in `folder`."""
    real = str(Path(folder).resolve())
    return config_dir(env) / "projects" / re.sub(r"[^A-Za-z0-9]", "-", real)


def first_prompt(transcript: Path) -> str:
    """The text of a transcript's first prompt from a person (or a launcher's first message)."""
    try:
        with transcript.open(encoding="utf-8", errors="replace") as lines:
            for _, line in zip(range(HEAD_LINES), lines):
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(entry, dict) or entry.get("type") != "user" or entry.get("isMeta"):
                    continue
                content = (entry.get("message") or {}).get("content")
                if isinstance(content, list):
                    content = " ".join(
                        str(c.get("text", "")) for c in content if isinstance(c, dict) and c.get("type") == "text"
                    )
                if isinstance(content, str) and content.strip():
                    return content.strip()
    except OSError:
        pass
    return ""


def last_session(folder: Path, first_message: str, env: Mapping[str, str]) -> str:
    """The newest conversation started in `folder` with `first_message` as its first prompt; "" if none.

    Workers and other sessions in the same folder start with their own briefs, so the first prompt
    tells a manager's conversations from theirs.
    """
    wanted = first_message.strip()
    where = transcripts(folder, env)
    if not wanted or not where.is_dir():
        return ""
    found = []
    for path in where.glob("*.jsonl"):
        if UUID_NAME.fullmatch(path.stem):
            try:
                found.append((path.stat().st_mtime, path))
            except OSError:
                continue
    for _, path in sorted(found, reverse=True):
        if first_prompt(path).startswith(wanted):
            return path.stem
    return ""


def has_transcript(folder: Path, session: str, env: Mapping[str, str]) -> bool:
    """Whether a conversation of that id was held in `folder` (so `--resume` there finds it)."""
    return bool(UUID_NAME.fullmatch(session)) and (transcripts(folder, env) / f"{session}.jsonl").is_file()
