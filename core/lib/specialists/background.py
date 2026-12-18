"""Run approved, tool-free specialist jobs away from the interactive tab launcher."""

from __future__ import annotations

import json
import subprocess
import threading
from collections.abc import Callable, Mapping
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple, cast

import flat_toml

from . import job, manifest, registry, store

INPUT_LIMIT = 256_000
RUN_SECONDS = 180
_ENV = ("PATH", "ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "SSL_CERT_FILE", "SSL_CERT_DIR", "HTTPS_PROXY")
_SCHEMA_TYPES = {"object": dict, "array": list, "string": str}


class Worker(NamedTuple):
    """The validated specialist and its owner-configured Claude Code executable."""

    folder: Path
    specialist: manifest.SpecialistClass
    executable: str


class Runtime(NamedTuple):
    """The background worker's clock, environment and shutdown signal."""

    clock: Callable[[], float]
    env: Mapping[str, str]
    stop: threading.Event


def executable(home: Path) -> str:
    """Return the owner's trusted, opt-in background launcher."""
    config = flat_toml.loads((home / "manager.toml").read_text(encoding="utf-8")).get("specialists", {})
    command = config.get("background_claude", "") if isinstance(config, dict) else ""
    return command.strip() if isinstance(command, str) else ""


def configured(home: Path, name: str, command: str) -> Worker | None:
    """Load an owner-approved background class."""
    folder = store.class_dir(home, name)
    cls = manifest.load(folder).specialist
    if cls is None or not cls.output_schema or cls.lifetime != "on-demand" or cls.harness != "claude":
        return None
    if not registry.availability(home, store.HomeRef.owner(), name).ok:
        return None
    if manifest.load(folder).specialist != cls:
        return None
    return Worker(folder, cls, command)


def enqueue(prepared: job.Job) -> None:
    """Mark a prepared normal specialist job as ready for the background runner."""
    queued = prepared.folder / "queued"
    if queued.is_symlink() or prepared.record.exists():
        raise ValueError("the background job is already complete or has an invalid queue marker")
    queued.touch(mode=0o600, exist_ok=True)


def _argv(worker: Worker, schema: dict[str, object]) -> list[str]:
    cls = worker.specialist
    mission = (worker.folder / cls.mission).read_text(encoding="utf-8")
    skills = [(worker.folder / "skills" / name / "SKILL.md").read_text(encoding="utf-8") for name in cls.skills]
    return [
        worker.executable,
        "--bare",
        "--print",
        "--no-session-persistence",
        "--tools",
        "",
        "--setting-sources",
        "",
        "--strict-mcp-config",
        "--mcp-config",
        '{"mcpServers":{}}',
        "--permission-mode",
        "dontAsk",
        "--disable-slash-commands",
        "--output-format",
        "json",
        "--json-schema",
        json.dumps(schema),
        "--system-prompt",
        "\n\n".join([mission, *skills]),
    ]


def _response(proc: subprocess.Popen[str], packet: str, runtime: Runtime) -> str:
    end = runtime.clock() + RUN_SECONDS
    data: str | None = packet
    while not runtime.stop.is_set() and runtime.clock() < end:
        with suppress(subprocess.TimeoutExpired):
            stdout, _ = proc.communicate(input=data, timeout=1)
            if proc.returncode:
                raise ValueError("the background specialist exited without a report")
            return stdout
        data = None
    raise ValueError("the background specialist was stopped or reached its time limit")


def _run(worker: Worker, schema: dict[str, object], packet: str, runtime: Runtime) -> str:
    with TemporaryDirectory(prefix="cos-specialist-") as cwd:
        env = {key: runtime.env[key] for key in _ENV if key in runtime.env}
        env.update(HOME=cwd, CLAUDE_CONFIG_DIR=cwd, CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1")
        with subprocess.Popen(
            _argv(worker, schema),
            cwd=cwd,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        ) as process:
            try:
                return _response(process, packet, runtime)
            finally:
                if process.poll() is None:
                    process.kill()


def _validate(value: object, schema: dict[str, object]) -> None:
    kind = schema.get("type")
    if kind not in _SCHEMA_TYPES or not isinstance(value, _SCHEMA_TYPES[cast(str, kind)]):
        raise ValueError("the specialist output has the wrong type")
    if isinstance(value, dict):
        properties = cast(dict[str, dict[str, object]], schema["properties"])
        if value.keys() - properties.keys() or set(cast(list[str], schema.get("required", []))) - value.keys():
            raise ValueError("the specialist output has missing or unknown properties")
        for key, item in value.items():
            _validate(item, properties[key])
    elif isinstance(value, list):
        for item in value:
            _validate(item, cast(dict[str, object], schema["items"]))
    elif not str(value).strip() or ("enum" in schema and value not in cast(list[str], schema["enum"])):
        raise ValueError("the specialist output has an empty or invalid field")


def run(worker: Worker, prepared: job.Job, *, at: str, runtime: Runtime) -> dict[str, object]:
    """Run the immutable evidence packet through the approved class or recover its saved result."""
    if saved := job.background_result(prepared):
        return saved
    if manifest.load(worker.folder).specialist != worker.specialist:
        raise ValueError("the specialist changed after validation")
    schema = cast(
        dict[str, object], json.loads((worker.folder / worker.specialist.output_schema).read_text(encoding="utf-8"))
    )
    brief, evidence = job.background_input(prepared, INPUT_LIMIT)
    packet = json.dumps({"brief": brief, "evidence_packet": evidence}, ensure_ascii=False)
    response = json.loads(_run(worker, schema, packet, runtime))
    result = response.get("structured_output") if isinstance(response, dict) else None
    _validate(result, schema)
    report = cast(dict[str, object], result)
    job.record_background(prepared, report, at=at, class_sha=worker.specialist.class_sha)
    return report
