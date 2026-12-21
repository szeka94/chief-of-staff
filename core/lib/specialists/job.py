"""Read a prepared job and record the launch that opened it."""

from __future__ import annotations

import json
import os
import re
import shutil
from collections.abc import Callable
from contextlib import suppress
from datetime import date
from importlib import import_module
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple, cast
from urllib.parse import urlsplit

from agent_read import record_path
from agent_record import AgentRecord, valid_session

from . import store
from .manifest import JobInput, SpecialistClass


class Job(NamedTuple):
    """The validated brief and the location of its launch record."""

    folder: Path
    brief: Path
    record: Path


class Launch(NamedTuple):
    """The tab and the manifest produced by the checked launch."""

    tab: str
    manifest: str

    def metadata(self) -> dict[str, str]:
        """Pin the manifest before another launch can reuse the runtime assembly."""
        return {"tab": self.tab, "manifest": self.manifest}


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


def locate(home: Path, ref: store.HomeRef, cls: str, name: str) -> Job:
    """Find a job without reading its brief, inputs, or transcript."""
    _name(name)
    folder = store.job_dir(home, ref, cls, name)
    if folder.resolve() != home.resolve() / folder.relative_to(home):
        raise ValueError(f"{folder}: job folders must not be links")
    brief = store.job_brief(home, ref, cls, name)
    record = store.job_record(home, ref, cls, name)
    if record.is_symlink():
        raise ValueError(f"{record}: job records must not be links")
    return Job(folder, brief, record)


def create(home: Path, ref: store.HomeRef, specialist: SpecialistClass, day: str, brief: str) -> Job:
    """Make a new job folder named for the class and the day, with a brief and no inputs.

    Its inputs come in the conversation: the brief says which the class declares.
    """
    slug = re.sub(r"[^a-z0-9]+", "-", specialist.name.lower()).strip("-") or "job"
    for number in range(1, 1000):
        name = f"{day}-{slug}" + (f"-{number}" if number > 1 else "")
        _name(name)
        folder = store.job_dir(home, ref, specialist.name, name)
        folder.parent.mkdir(parents=True, exist_ok=True)
        try:
            folder.mkdir()
        except FileExistsError:
            continue
        store.job_brief(home, ref, specialist.name, name).write_text(brief, encoding="utf-8")
        return load(home, ref, specialist, name, asked=True)
    raise ValueError(f"{specialist.name}: too many jobs on {day}")


def discard(job: Job) -> None:
    """Take back a job made for a launch that did not happen (one with no launch record)."""
    if job.record.exists() or job.folder.is_symlink():
        return
    job.brief.unlink(missing_ok=True)
    with suppress(OSError):
        job.folder.rmdir()


def load(home: Path, ref: store.HomeRef, specialist: SpecialistClass, name: str, *, asked: bool = False) -> Job:
    """Validate the job brief and inputs; relative input paths start at the job folder.

    `asked`: the brief asks for the inputs in the conversation, so a missing one is not refused.
    """
    prepared = locate(home, ref, specialist.name, name)
    folder, brief, _ = prepared
    inputs = store.job_inputs(home, ref, specialist.name, name)
    if inputs.is_symlink() or brief.is_symlink():
        raise ValueError(f"{folder}: job files must not be links")
    values = _inputs(inputs)
    if extra := values.keys() - dict(specialist.inputs).keys():
        raise ValueError(f"{inputs}: undeclared input {min(extra)!r}")
    for key, spec in specialist.inputs:
        if asked and key not in values:
            continue
        if why := _check_input(spec, key, values.get(key), inputs):
            raise ValueError(f"{specialist.name} {why}. Preparing the inputs is your job.")
    if not brief.is_file() or not brief.read_text(encoding="utf-8").strip():
        raise ValueError(f"{specialist.name} needs a brief at {brief}")
    return prepared


def _write(job: Job, data: dict[str, object], *, first: bool = False) -> None:
    with TemporaryDirectory(dir=job.folder) as staging:
        record = Path(staging) / job.record.name
        record.touch(mode=0o600)
        record.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        if first:
            os.link(record, job.record)
        else:
            record.replace(job.record)


def record_open(job: Job, *, opened_by: str, harness: str, at: str, session: str, launch: Launch | None = None) -> None:
    """Publish job.json after a successful launch, without replacing another launch's record."""
    data: dict[str, object] = {
        "state": "open",
        "opened_by": opened_by,
        "harness": harness,
        "session": session,
        "opened_at": at,
        **(launch.metadata() if launch is not None else {}),
    }
    _write(job, data, first=True)


def _record(job: Job, state: str) -> dict[str, object]:
    data: object = json.loads(job.record.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("state") != state:
        raise ValueError(f"job {job.folder.name} is not {state}")
    return cast(dict[str, object], data)


def closed(job: Job) -> AgentRecord:
    """Load the metadata of a closed job, not its archive."""
    data = _record(job, "closed").get("conversation")
    if not isinstance(data, dict) or type(data.get("position")) is not int or data["position"] < 1:
        raise ValueError("invalid closed job record")
    fields = ("session", "folder", "tab", "tab_id", "harness", "opened_by", "initiative")
    if not all(isinstance(data.get(key), str) for key in fields):
        raise ValueError("invalid closed job conversation")
    return cast(AgentRecord, data)


def record_reopen(job: Job, launch: Launch) -> None:
    """Mark the same job open again after restarting its conversation."""
    data = _record(job, "closed")
    _write(job, {**data, **launch.metadata(), "state": "open"})


def pi_sessions(job: Job) -> Path:
    """Resolve the live Pi session directory, not the archive."""
    folder = job.folder / "sessions"
    if folder.is_symlink():
        raise ValueError("the job session directory must not be a link")
    return folder


def conversation(job: Job, live: AgentRecord, user_home: Path) -> Path:
    """Find just the original native session file, without opening it."""
    session, folder, app = live["session"], live["folder"], live["harness"]
    if not valid_session(session) or not Path(folder).is_absolute():
        raise ValueError("the job needs a known session id and working folder")
    if app == "pi" and (sessions := pi_sessions(job)).is_dir():
        matches = list(sessions.glob(f"*_{session}.jsonl"))
        path = matches[0] if len(matches) == 1 else None
    else:
        path = record_path(user_home, app, folder, session)
    if path is None or path.resolve() != path or not path.is_file():
        raise ValueError("the job's original conversation was not found")
    return path


def _archive_dir(archive: Path) -> Path:
    if archive.resolve() != archive:
        raise ValueError("transcript folders must not be links")
    archive.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    for index in count(1):
        destination = archive if index == 1 else archive / f"close-{index}"
        try:
            destination.mkdir(mode=0o700)
        except FileExistsError:
            continue
        return destination
    raise AssertionError("unreachable")


def record_close(
    job: Job, live: AgentRecord, archive: Path, *, hub_dir: Path, user_home: Path, close_tab: Callable[[], object]
) -> None:
    """File copies of the native conversation and launch manifest, then mark the job closed."""
    data = _record(job, "open")
    app = {"claude": "claude-code", "pi": "pi"}.get(str(data.get("harness")))
    if app != live["harness"] or data.get("session") not in ("", live["session"]):
        raise ValueError("the live conversation does not match the job launch")
    transcript = conversation(job, live, user_home)
    manifest = _manifest(data, live, hub_dir)
    destination = _archive_dir(archive)
    copied = False
    try:
        (destination / "manifest.json").write_text(manifest, encoding="utf-8")
        close_tab()
        shutil.copyfile(transcript, destination / transcript.name)
        copied = True
    finally:
        if not copied:
            shutil.rmtree(destination)
    _write(
        job,
        {**data, "state": "closed", "session": live["session"], "closed_at": live["closed_at"], "conversation": live},
    )


def _manifest(data: dict[str, object], live: AgentRecord, hub_dir: Path) -> str:
    pinned = data.get("manifest")
    if isinstance(pinned, str):
        return pinned
    # Jobs opened before close support only have the runtime assembly.
    tab = data.get("tab") or live["tab"]
    if not isinstance(tab, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", tab):
        raise ValueError("invalid job launch tab")
    path = hub_dir / "assembly" / f"{live['initiative'] or 'owner'}--{tab}" / "manifest.json"
    if path.resolve() != path or not path.is_file():
        raise ValueError("the job's launch manifest was not found")
    return path.read_text(encoding="utf-8")


def background_result(prepared: Job) -> dict[str, object] | None:
    """Read the result of a completed background job, if it has one."""
    if not prepared.record.is_file():
        return None
    data = _record(prepared, "closed")
    result = data.get("result")
    if data.get("execution") != "background" or not isinstance(result, dict):
        raise ValueError("job has a different execution record")
    return cast(dict[str, object], result)


def record_background(prepared: Job, result: dict[str, object], *, at: str, class_sha: str,
                      usage: dict[str, object] | None = None) -> None:
    """Publish a completed headless job atomically, alongside its original brief and inputs.

    `usage` is the run's token counts (background.usage_numbers), which `usage` reads: the run keeps
    no transcript.
    """
    record: dict[str, object] = {"state": "closed", "execution": "background", "closed_at": at,
                                 "class_sha": class_sha, "result": result}
    if usage:
        record["usage"] = usage
    _write(prepared, record, first=True)


def background_input(prepared: Job, maximum: int) -> tuple[str, str]:
    """Read only the brief and a bounded, real job-local evidence file."""
    values = _inputs(prepared.folder / "inputs.toml")
    value = values.get("evidence")
    if not isinstance(value, str):
        raise TypeError("background jobs need an evidence file")
    path = prepared.folder / value
    if path.resolve() != path or prepared.folder not in path.parents or not path.is_file():
        raise ValueError("evidence must be a regular file inside the job")
    data = []
    for source in (prepared.brief, path):
        with source.open(encoding="utf-8") as stream:
            data.append(stream.read(maximum + 1))
        if len(data[-1]) > maximum:
            raise ValueError("the background job input is too large")
    return data[0], data[1]
