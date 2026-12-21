"""Private feedback history and delivery receipts for one installation."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import tempfile
import uuid
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, cast

from bus.connector import claim_lock

Record = dict[str, Any]
STARTUP = "At session start, load the shared feedback skill with the cos feedback_guide tool."
MAX_TEXT = 64_000
MAX_ITEMS = 20
MAX_ATTEMPTS = 3  # a failed investigation is retried this many times in all, then waits for a person
MAX_PAGE = 50
ID = re.compile(r"fb-[0-9a-f]{32}")


def _text(value: str, field: str, maximum: int = 4000, *, needed: bool = False) -> str:
    if not isinstance(value, str) or len(value) > maximum or (needed and not value.strip()):
        raise ValueError(f"{field} must be {'nonempty ' if needed else ''}text up to {maximum} characters")
    return value.strip()


def _items(value: list[str], field: str) -> list[str]:
    if not isinstance(value, list) or len(value) > MAX_ITEMS:
        raise ValueError(f"{field} must be a list of at most 20 entries")
    return list(dict.fromkeys(_text(item, field, 1000, needed=True) for item in value))


def _write(path: Path, record: Record) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as out:
        temporary = Path(out.name)
        try:
            json.dump(record, out, ensure_ascii=False, indent=2)
            out.write("\n")
            out.flush()
            os.fsync(out.fileno())
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def _read_record(path: Path, kind: str) -> Record | None:
    try:
        row = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(row, dict) or row.get("id") != path.stem or not isinstance(row.get("created"), str):
        return None
    if kind in ("investigations", "direct") and not isinstance(row.get("report"), dict):
        return None
    return row


class History:
    """Original observations and separate, append-only triage entries."""

    def __init__(self, home: Path, now: Callable[[], float]) -> None:
        self.folder = home / ".signals" / "feedback"
        self.now = now

    def timestamp(self) -> str:
        """Return the installation clock in UTC."""
        return dt.datetime.fromtimestamp(self.now(), dt.timezone.utc).isoformat()

    def path(self, report_id: str) -> Path:
        """Return the private pointer for a valid feedback ID."""
        if not isinstance(report_id, str) or not ID.fullmatch(report_id):
            raise ValueError("use a feedback ID returned by feedback")
        return self.folder / "reports" / f"{report_id}.json"

    def report(self, report_id: str) -> Record:
        """Read a single original report."""
        path = self.path(report_id)
        try:
            return cast(Record, json.loads(path.read_text(encoding="utf-8")))
        except FileNotFoundError:
            raise ValueError(f"unknown feedback ID {report_id}") from None

    def _records(self, kind: str, *, pending: bool = False) -> list[Record]:
        receipts = self.folder / "receipts"
        rows = [
            row
            for path in (self.folder / kind).glob("*.json")
            if (not pending or not (receipts / path.name).exists()) and (row := _read_record(path, kind)) is not None
        ]
        return sorted(rows, key=lambda row: (row["created"], row["id"]))

    def capture(
        self,
        reporter: Record,
        wording: str,
        *,
        related: list[str],
        references: list[str],
        relayed_by: Record | None = None,
    ) -> Record:
        """Save the words as supplied and leave the observation pending for Doctor.

        `relayed_by` is the manager or initiative manager that filed it for `reporter`.
        """
        if not isinstance(wording, str) or not wording.strip() or len(wording) > MAX_TEXT:
            raise ValueError(f"text must contain a real observation of at most {MAX_TEXT} characters")
        links = _items(related, "related feedback")
        for report_id in links:
            self.report(report_id)
        report_id = f"fb-{uuid.uuid4().hex}"
        title = next(line.strip() for line in wording.splitlines() if line.strip())[:120]
        row: Record = {
            "id": report_id,
            "created": self.timestamp(),
            "title": title,
            "reporter": reporter,
            "text": wording,
            "related": links,
            "references": _items(references, "references"),
        }
        if relayed_by is not None:
            row["relayed_by"] = relayed_by
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        _write(self.path(report_id), row)
        return row

    def investigation_path(self, report_id: str) -> Path:
        """Point to Doctor's immutable report for this submission."""
        return self.path(report_id).parent.parent / "investigations" / f"{report_id}.json"

    def pending(self) -> list[Record]:
        """Keep submissions pending across restarts until their investigation is published."""
        return [row for row in self._records("reports") if not self.investigation_path(row["id"]).is_file()]

    def latest_investigation(self) -> str:
        """When the last investigation was published (ISO, UTC), or "" when none has been."""
        rows = self._records("investigations")
        return rows[-1]["created"] if rows else ""

    def investigation(self, report_id: str) -> Record | None:
        """Return the matching investigation, or None while it is pending."""
        try:
            return cast(Record, json.loads(self.investigation_path(report_id).read_text(encoding="utf-8")))
        except FileNotFoundError:
            return None

    def complete(self, report_id: str, result: dict[str, object], job: Path) -> None:
        """Publish the report so it becomes visible and eligible for manager delivery."""
        self.report(report_id)
        _write(
            self.investigation_path(report_id),
            {"id": report_id, "created": self.timestamp(), "job": str(job), "report": result},
        )

    def _retry_path(self, key: str) -> Path:
        name = hashlib.sha256(key.encode()).hexdigest()
        return self.folder / "attempts" / f"{name}.json"

    def attempts(self, key: str) -> Record:
        """Read the durable attempt count and next retry time for a queue item."""
        try:
            record = json.loads(self._retry_path(key).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return record if isinstance(record, dict) else {}

    def record_failure(self, key: str, *, delay: int) -> None:
        """Schedule a bounded retry without retaining credentials or provider error output."""
        count = self.attempts(key).get("count", 0) + 1
        _write(
            self._retry_path(key),
            {"key": key, "count": count, "retry_at": self.now() + delay, "last_failure": self.timestamp()},
        )

    def direct_ready(self, job: Path, result: dict[str, object]) -> None:
        """Queue a completion notice for a direct job, whose record already holds the report."""
        key = f"job-{job.parent.parent.parent.name}-{job.parent.name}"
        path = self.folder / "direct" / f"{key}.json"
        if not path.exists():
            _write(path, {"id": key, "created": self.timestamp(), "job": str(job), "report": result})

    def triage(self, sources: list[str], action: str, summary: str, reference: str) -> Record:
        """Append a grouping, task or outcome without editing its source reports."""
        links = _items(sources, "source feedback")
        if not links or action not in ("group", "task", "outcome"):
            raise ValueError("give source feedback IDs and an action of group, task or outcome")
        for report_id in links:
            self.report(report_id)
        ref = _text(reference, "reference", 1000, needed=action != "group")
        row = {
            "id": f"ft-{uuid.uuid4().hex}",
            "created": self.timestamp(),
            "sources": links,
            "action": action,
            "summary": _text(summary, "summary", needed=True),
            "reference": ref,
        }
        _write(self.folder / "triage" / f"{row['id']}.json", row)
        return row

    def detail(self, report_id: str) -> Record:
        """Read the original and its incoming follow-up and triage links."""
        return {
            "report": self.report(report_id),
            "investigation": self.investigation(report_id),
            "attempts": self.attempts(report_id),
            "follow_ups": [row["id"] for row in self._records("reports") if report_id in row["related"]],
            "triage": [row for row in self._records("triage") if report_id in row["sources"]],
        }

    def search(self, query: str, limit: int, before: str) -> Record:
        """Browse reports newest first with optional search and a stable page cursor."""
        if type(limit) is not int or not 1 <= limit <= MAX_PAGE:
            raise ValueError("limit must be an integer from 1 to 50")
        words = _text(query, "query", 500).casefold().split()
        rows = list(reversed(self._records("reports")))
        if before:
            self.report(before)
            rows = rows[next(i for i, row in enumerate(rows) if row["id"] == before) + 1 :]
        matches = [row for row in rows if not words or self._matches(row, words)]
        return {
            "reports": [
                {key: row[key] for key in ("id", "created", "title", "reporter", "related", "relayed_by") if key in row}
                for row in matches[:limit]
            ],
            "next_before": matches[limit - 1]["id"] if len(matches) > limit else "",
        }

    def _matches(self, row: Record, words: list[str]) -> bool:
        searchable = json.dumps([row, self.investigation(row["id"])], ensure_ascii=False).casefold()
        return all(word in searchable for word in words)

    def notify(self, send: Callable[[Iterable[Record]], bool]) -> None:
        """Hold the same delivery lock through transport and receipt, across hub processes."""
        receipts = self.folder / "receipts"
        if not self.folder.is_dir():
            return
        with claim_lock(self.folder):
            waiting = self._records("investigations", pending=True) + self._records("direct", pending=True)
            batch = sorted(waiting, key=lambda row: (row["created"], row["id"]))[:8]
            if batch and send(batch):
                for row in batch:
                    _write(receipts / f"{row['id']}.json", {"delivered": self.timestamp()})
