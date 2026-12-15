"""Read the owner-facing notes shipped with framework releases."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .version import parse

_KINDS = ("feature", "fix", "security", "breaking")
_ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


@dataclass(frozen=True)
class Release:
    """A release's identity, references and plain-language Markdown."""

    version: str
    date: str
    kind: str
    summary: str
    news: tuple[str, ...]
    migrations: tuple[str, ...]
    body: str


def _front_matter(text: str) -> tuple[dict[str, str], str]:
    first, _, rest = text.partition("\n")
    header, end, body = ("\n" + rest).partition("\n---\n")
    if first != "---" or not end:
        raise ValueError("expected front matter between --- lines")
    fields: dict[str, str] = {}
    for raw in header.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition(":")
        if not sep or key in fields:
            raise ValueError(f"invalid or repeated field: {line!r}")
        fields[key] = value.strip() if key == "summary" else re.sub(r"(^|\s+)#.*", "", value).strip()
    return fields, body.strip()


def _ids(text: str) -> tuple[str, ...]:
    ids = tuple(part.strip() for part in text.split(",")) if text else ()
    if len(set(ids)) != len(ids) or any(not _ID.fullmatch(item) for item in ids):
        raise ValueError(f"expected distinct lowercase ids, got {text!r}")
    return ids


def _decode(path: Path) -> Release:
    fields, body = _front_matter(path.read_text(encoding="utf-8"))
    number, day, kind, summary = (fields[key] for key in ("version", "date", "kind", "summary"))
    parse(number)
    if path.name != f"{number}.md":
        raise ValueError(f"version {number} does not match the file name")
    if date.fromisoformat(day).isoformat() != day:
        raise ValueError("expected a date YYYY-MM-DD")
    if kind not in _KINDS or not summary or not body:
        raise ValueError("expected a release kind, summary and body")
    return Release(number, day, kind, summary, _ids(fields["news"]), _ids(fields["migrations"]), body)


def read(path: Path) -> Release:
    """Read a single note, naming the file if it is malformed."""
    try:
        return _decode(path)
    except KeyError as exc:
        raise ValueError(f"{path}: missing {exc.args[0]}") from exc
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from exc


def between(folder: Path, after: str, upto: str) -> list[Release]:
    """Read notes after one version up to and including another, in numeric order."""
    lower, upper = parse(after), parse(upto)
    return sorted(
        (read(path) for path in folder.glob("*.md") if path.name != "README.md" and lower < parse(path.stem) <= upper),
        key=lambda note: parse(note.version),
    )


def render(releases: Iterable[Release]) -> str:
    """Show each version, its kind, its summary and the instructions for the owner."""
    return "\n\n".join(f"# {note.version} ({note.kind}) — {note.summary}\n\n{note.body}" for note in releases)
