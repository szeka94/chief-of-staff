"""Read a prepared job and record the launch that opened it."""

from __future__ import annotations

import json
import os
import re
from datetime import date
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple, cast
from urllib.parse import urlsplit

from . import store
from .manifest import JobInput, SpecialistClass


class Job(NamedTuple):
    """The validated brief and the location of its launch record."""

    folder: Path
    brief: Path
    record: Path


def _name(name: str) -> None:
    match = re.fullmatch(r"(\d{4}-\d{2}-\d{2})-[a-z0-9]+(?:-[a-z0-9]+)*", name)
    if match is None:
        raise ValueError("job must be YYYY-MM-DD-<slug>")
    date.fromisoformat(match[1])


def _inputs(path: Path) -> dict[str, object]:
    try:
        data = cast(dict[str, object], import_module("toml_lite").loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return {}
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from None
    values = data.get("inputs", {})
    if not isinstance(values, dict) or data.keys() - {"inputs"}:
        raise ValueError(f"{path}: expected an [inputs] table")
    return cast(dict[str, object], values)


def _valid(value: str, kind: str, folder: Path) -> bool:
    if kind == "text":
        return True
    if kind == "url":
        url = urlsplit(value)
        return url.scheme in {"http", "https"} and bool(url.hostname) and not any(c.isspace() for c in value)
    path = folder / value
    return path.is_file() if kind == "file" else path.is_dir()


def _check_input(spec: JobInput, key: str, value: object, path: Path) -> str:
    if value is None:
        return f"needs input {key!r} ({spec.about}): {path} has none" if spec.required else ""
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        return f"needs input {key!r} ({spec.about}): give a non-empty string in {path}"
    if not _valid(value, spec.kind, path.parent):
        return f"needs input {key!r} ({spec.about}): give a valid {spec.kind} in {path}"
    return ""


def load(home: Path, ref: store.HomeRef, specialist: SpecialistClass, name: str) -> Job:
    """Validate the job brief and inputs; relative input paths start at the job folder."""
    _name(name)
    cls = specialist.name
    folder = store.job_dir(home, ref, cls, name)
    if folder.resolve() != home.resolve() / folder.relative_to(home):
        raise ValueError(f"{folder}: job folders must not be links")
    inputs = store.job_inputs(home, ref, cls, name)
    brief = store.job_brief(home, ref, cls, name)
    record = store.job_record(home, ref, cls, name)
    if any(path.is_symlink() for path in (inputs, brief, record)):
        raise ValueError(f"{folder}: job files must not be links")
    values = _inputs(inputs)
    if extra := values.keys() - dict(specialist.inputs).keys():
        raise ValueError(f"{inputs}: undeclared input {min(extra)!r}")
    for key, spec in specialist.inputs:
        if why := _check_input(spec, key, values.get(key), inputs):
            raise ValueError(f"{cls} {why}. Preparing the inputs is your job.")
    if not brief.is_file() or not brief.read_text(encoding="utf-8").strip():
        raise ValueError(f"{cls} needs a brief at {brief}")
    return Job(folder, brief, record)


def record_open(job: Job, *, opened_by: str, harness: str, at: str, session: str) -> None:
    """Publish job.json after a successful launch, without replacing another launch's record."""
    data = {"state": "open", "opened_by": opened_by, "harness": harness, "session": session, "opened_at": at}
    with TemporaryDirectory(dir=job.folder) as staging:
        record = Path(staging) / job.record.name
        record.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        os.link(record, job.record)
