"""Run approved, tool-free specialist jobs away from the interactive tab launcher.

The run uses the owner's own Claude Code login, as their sessions do (12-21: "on my subscription,
not API key"). So it never receives ANTHROPIC_API_KEY, which would switch Claude Code to API
billing, and it runs in --safe-mode rather than --bare: --bare reads only an API key. Safe mode
keeps the login and drops every customization (CLAUDE.md, skills, plugins, hooks, MCP servers),
and the flags below drop the tools, the settings files and the saved session.
"""

from __future__ import annotations

import json
import re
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
# What the run inherits: enough to find Claude Code and the owner's login (HOME, CLAUDE_CONFIG_DIR, or
# a CLAUDE_CODE_OAUTH_TOKEN from `claude setup-token`), never an ANTHROPIC_* variable.
_ENV = ("PATH", "HOME", "CLAUDE_CONFIG_DIR", "CLAUDE_CODE_OAUTH_TOKEN", "SSL_CERT_FILE", "SSL_CERT_DIR", "HTTPS_PROXY")
_QUIET = {"CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}
_LIMIT = re.compile(r"usage limit|hit your (?:usage )?limit|rate.?limit|out of (?:extra )?usage", re.IGNORECASE)
TOO_MANY_REQUESTS = 429
_RESETS = re.compile(r"\|(\d{10})\b")
_SCHEMA_TYPES = {"object": dict, "array": list, "string": str}


class UsageLimitError(ValueError):
    """The owner's subscription refused the run for its usage limit: wait, and count no attempt."""

    def __init__(self, resets_at: float | None) -> None:
        super().__init__("the Claude subscription's usage limit was reached")
        self.resets_at = resets_at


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
        "--safe-mode",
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


def _response(proc: subprocess.Popen[str], packet: str, runtime: Runtime) -> tuple[int, str]:
    end = runtime.clock() + RUN_SECONDS
    data: str | None = packet
    while not runtime.stop.is_set() and runtime.clock() < end:
        with suppress(subprocess.TimeoutExpired):
            stdout, _ = proc.communicate(input=data, timeout=1)
            return proc.returncode, stdout
        data = None
    raise ValueError("the background specialist was stopped or reached its time limit")


def _outcome(code: int, stdout: str) -> dict[str, object]:
    """Return Claude Code's JSON result, or raise why there is none.

    A usage limit is told apart from a failure, so it holds the queue instead of using up an
    attempt. The provider's text is never kept.
    """
    try:
        parsed = json.loads(stdout)
    except ValueError:
        parsed = None
    response: dict[str, object] = parsed if isinstance(parsed, dict) else {"is_error": True}
    if code or response.get("is_error"):
        text = str(response.get("result", ""))
        if response.get("api_error_status") == TOO_MANY_REQUESTS or _LIMIT.search(text):
            reset = _RESETS.search(text)
            raise UsageLimitError(float(reset.group(1)) if reset else None)
        raise ValueError("the background specialist exited without a report")
    return response


def _count(value: object) -> int:
    return value if isinstance(value, int) and value > 0 else 0


def usage_numbers(response: Mapping[str, object]) -> dict[str, object]:
    """The run's token counts by model, from Claude Code's JSON result: numbers only, for `usage`.

    The 5-minute and 1-hour cache writes are split only in the run's total, so they are kept per
    model when the run used one model; with more, a model's cache writes are of unlogged duration.
    """
    per_model = response.get("modelUsage")
    total = response.get("usage")
    if not isinstance(per_model, dict) or not per_model:
        return {}
    split = total.get("cache_creation") if isinstance(total, dict) else None
    models: dict[str, dict[str, int]] = {}
    for model, raw in per_model.items():
        if not isinstance(raw, dict):
            continue
        written = _count(raw.get("cacheCreationInputTokens"))
        w5 = w1 = 0
        if len(per_model) == 1 and isinstance(split, dict):
            w5, w1 = _count(split.get("ephemeral_5m_input_tokens")), _count(split.get("ephemeral_1h_input_tokens"))
        models[str(model)] = {
            "input": _count(raw.get("inputTokens")), "output": _count(raw.get("outputTokens")),
            "write_5m": w5, "write_1h": w1, "write_unknown": max(written - w5 - w1, 0),
            "read": _count(raw.get("cacheReadInputTokens")),
            "calls": _count(response.get("num_turns")) if len(per_model) == 1 else 0,
        }
    return {"models": models}


def environment(env: Mapping[str, str]) -> dict[str, str]:
    """The run's environment: the login it needs, and nothing that would bill an API key."""
    return {**{key: env[key] for key in _ENV if key in env}, **_QUIET}


def _run(worker: Worker, schema: dict[str, object], packet: str, runtime: Runtime) -> dict[str, object]:
    """Run the class headless and return Claude Code's JSON result."""
    with TemporaryDirectory(prefix="cos-specialist-") as cwd:
        env = environment(runtime.env)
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
                return _outcome(*_response(process, packet, runtime))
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
    response = _run(worker, schema, packet, runtime)
    result = response.get("structured_output")
    _validate(result, schema)
    report = cast(dict[str, object], result)
    job.record_background(prepared, report, at=at, class_sha=worker.specialist.class_sha,
                          usage=usage_numbers(response))
    return report
