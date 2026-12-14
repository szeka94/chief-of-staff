"""Keep the metadata a closed worker needs to resume its conversation."""

from __future__ import annotations

import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TypedDict, cast
from uuid import UUID


class AgentRecord(TypedDict):
    """The session and its last tab, with a one-based tab position and Unix time closed."""

    session: str
    harness: str
    initiative: str
    role: str
    tab: str
    space: str
    folder: str
    opened_by: str
    tab_id: str
    position: int
    closed_at: float


def valid_session(session: str) -> bool:
    """Whether this is a UUID in the form used for conversation files."""
    try:
        return str(UUID(session)) == session.lower()
    except ValueError:
        return False


def _path(home: Path, session: str) -> Path:
    if not valid_session(session):
        raise ValueError("resume needs a UUID session id")
    return home / ".signals" / "bus" / "agents" / f"{session}.json"


def save(home: Path, record: AgentRecord) -> None:
    """Replace a session's record with the details of its latest close."""
    path = _path(home, record["session"])
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as out:
        temporary = Path(out.name)
        try:
            json.dump(record, out)
            out.write("\n")
            out.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def load(home: Path, session: str) -> AgentRecord:
    """Read and validate the record named by this session id."""
    path = _path(home, session)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ValueError(f"no closed agent record for session {session}") from None
    except ValueError:
        raise ValueError(f"invalid closed agent record for session {session}") from None
    if not _valid(data, session):
        raise ValueError(f"invalid closed agent record for session {session}")
    return cast(AgentRecord, data)


def _valid(data: object, session: str) -> bool:
    text_fields = ("harness", "initiative", "role", "tab", "space", "folder", "opened_by", "tab_id")
    return (
        isinstance(data, dict)
        and data.get("session") == session
        and all(isinstance(data.get(key), str) for key in text_fields)
        and bool(data["tab_id"])
        and type(data.get("position")) is int
        and data["position"] > 0
        and type(data.get("closed_at")) in (int, float)
    )
