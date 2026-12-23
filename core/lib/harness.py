"""Choose an agent's harness and prepare its launch."""

from __future__ import annotations

import json
import re
import shutil
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import NamedTuple, Protocol

WRAPPER = str(Path(__file__).resolve().parents[1] / "bin" / "cos-harness.py")

AGENT_NAMES = {"claude": "claude-code", "pi": "pi"}


# Codex uses a native terminal for explicit worker requests. Claude and Pi
# also support the legacy project-launcher wrapper and specialist jobs.
CODEX_MAY = "unattended: its folder, its reports, package sites and hub tools; nothing asks"  # codex_access.py
WORKER_NAMES = {**AGENT_NAMES, "codex": "codex"}


def is_agent(name: object) -> bool:
    return name in WORKER_NAMES.values()


class Choice(NamedTuple):
    name: str
    role: str
    model: str = ""
    adapter: str = ""
    user_skills: bool = True


def _name(value, where: str) -> str:
    if value not in ("claude", "pi"):
        raise ValueError(f'{where} is {value!r}; set it to "claude" or "pi"')
    return value


def _text(value, where: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{where} must be a quoted string")
    return value.strip()


class _HarnessHome(Protocol):
    home: Path
    harness: object
    pi: object


class _Scope(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def harness(self) -> str | None: ...

    @property
    def model(self) -> str | None: ...


def _harness_config(instance: _HarnessHome) -> dict[str, str]:
    config = instance.harness
    if not isinstance(config, dict):
        raise ValueError("manager.toml: put harness settings under [harness]")
    for key, value in config.items():
        if key == "manager" and value != "claude":
            raise ValueError('manager.toml [harness] manager: the manager always runs Claude Code; '
                             'remove this key or set "claude"')
        if key not in ("manager", "initiative_manager", "agent"):
            raise ValueError(f"manager.toml [harness]: unknown key {key!r}; use initiative_manager or agent")
        _name(value, f"manager.toml [harness] {key}")
    return config


def _pi_settings(instance: _HarnessHome) -> tuple[dict[str, str], str, bool]:
    settings = instance.pi
    if not isinstance(settings, dict):
        raise ValueError("manager.toml: put pi settings under [pi]")
    models = {key: _text(settings.get(key, ""), f"manager.toml [pi] {key}") for key in
              ("model_initiative_manager", "model_agent", "model_light")}
    adapter = _text(settings.get("adapter", ""), "manager.toml [pi] adapter")
    if adapter and not Path(adapter).is_absolute() and not adapter.startswith("~/"):
        adapter = str(instance.home / adapter)
    user_skills = settings.get("user_skills", True)
    if not isinstance(user_skills, bool):
        raise ValueError("manager.toml [pi] user_skills must be true or false")
    return models, adapter, user_skills


def resolve(
    instance: _HarnessHome, initiative: _Scope | None, part_or_role: _Scope | str, *,
    override: str | None = None, light: bool = False, model_override: str = "",
) -> Choice:
    """The part, then the initiative, then the manager's setting for the role."""
    part = None if isinstance(part_or_role, str) else part_or_role
    role = ("initiative-manager" if part.name == "manager" else "agent") if part else str(part_or_role)
    slot = ("model_light" if light else
            "model_initiative_manager" if role == "initiative-manager" else "model_agent")
    config = _harness_config(instance)
    models, adapter, user_skills = _pi_settings(instance)
    name = config.get("initiative_manager" if role == "initiative-manager" else "agent", "claude")
    model = models[slot]
    for scope, where in ((initiative, "initiative.toml"),
                         (part, f"parts.{part.name}" if part else "")):
        if scope is None:
            continue
        if scope.harness is not None:
            name = _name(scope.harness, f"{where} harness")
        if scope.model is not None:
            model = _text(scope.model, f"{where} model") or model
    if override is not None:
        name = _name(override, "open_agent harness")
    if role in ("agent", "specialist") and model_override:
        model = model_override
    if role not in ("initiative-manager", "agent", "ticket-agent", "specialist") or name == "claude":
        return Choice("claude", role)
    if not model:
        raise ValueError(f'{role} uses pi but has no model; set [pi] {slot} in manager.toml '
                         'to "provider/model", set model in initiative.toml, or choose "claude"')
    return Choice(name, role, model, adapter, user_skills)


class WorkerPlan(NamedTuple):
    """Transport and permissions follow the harness, never the model provider."""

    choice: Choice
    transport: str
    permissions: str
    binding: str
    model_source: str
    effort: str = ""

    def describe(self) -> str:
        """Preview the selected adapter without launching a process."""
        model = f"{self.choice.model} ({self.model_source})" if self.choice.model else "launcher default"
        effort = f"effort: {self.effort}, " if self.effort else ""
        tools = "worker hub and request_permission" if self.choice.name == "pi" else "worker hub"
        return (
            f"{self.choice.name} worker, model: {model}, {effort}delivery: {self.transport}, "
            f"permissions: {self.permissions}, session: {self.binding}, tools: {tools}. "
            "Resume with the same harness and saved session id."
        )


def worker_plan(
    instance: _HarnessHome, initiative: _Scope, override: str | None, model: str = "", *, effort: str = "",
) -> WorkerPlan:
    """Resolve a fresh worker before building any launcher-specific arguments."""
    if not isinstance(model, str) or (model and not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._+/:@-]{0,199}", model)):
        raise ValueError("model must be one model identifier")
    if override == "codex":
        return WorkerPlan(Choice("codex", "agent", model), "terminal", CODEX_MAY, "rollout marker", "override", effort)
    if effort:
        raise ValueError('effort is for Codex workers (harness "codex")')
    choice = resolve(instance, initiative, "agent", override=override, model_override=model)
    if choice.name == "pi":
        source = "override" if model else ("initiative.toml" if (initiative.model or "").strip() else "manager.toml")
        return WorkerPlan(choice, "bridge channel", "Pi gate", "branch", source)
    return WorkerPlan(choice._replace(model=model), "channel", "Claude settings", "Claude session", "override")


def adapter_path(configured: str, home: Path, env: Mapping[str, str]) -> Path:
    """An explicit extension path, or pi's usual per-user npm package."""
    def under_home(path: str) -> Path:
        return home / path[2:] if path.startswith("~/") else Path(path)

    if configured:
        path = under_home(configured)
    else:
        agent_dir = env.get("PI_CODING_AGENT_DIR")
        root = under_home(agent_dir) if agent_dir else home / ".pi" / "agent"
        path = root / "npm" / "node_modules" / "pi-mcp-adapter"
    if not path.is_file() and not (path.is_dir() and _adapter_package(path)):
        raise ValueError("pi-mcp-adapter is missing; install it in pi's agent directory or set [pi] adapter to its path")
    return path.resolve()


def _adapter_package(path: Path) -> bool:
    if any((path / name).is_file() for name in ("index.ts", "index.js")):
        return True
    try:
        manifest = json.loads((path / "package.json").read_text(encoding="utf-8"))
        entries = manifest.get("pi", {}).get("extensions", [])
        return isinstance(entries, list) and bool(entries) and all(
            isinstance(entry, str) and (path / entry).is_file() for entry in entries)
    except (OSError, ValueError, AttributeError):
        return False


def check(choice: Choice, home: Path, env: Mapping[str, str]) -> None:
    """Check what a selected pi session needs, without running any program."""
    if choice.name != "pi":
        return
    if not shutil.which("pi", path=env.get("PATH", "")):
        raise ValueError("pi is not on PATH; put pi on the tab's PATH or choose Claude Code")
    adapter_path(choice.adapter, home, env)
    if choice.user_skills:
        problems = []
        for path in sorted((home / ".claude" / "skills").glob("*/SKILL.md")):
            try:
                check_skill(path)
            except (OSError, ValueError) as exc:
                problems.append(f"{path.parent.name}: {exc}")
        if problems:
            raise ValueError("fix frontmatter in your skills or set [pi] user_skills = false: " + "; ".join(problems))


def wrap(
    argv: list[str], choice: Choice, initiative: str, *, exact_skills: bool = False, include_global_prompt: bool = False
) -> list[str]:
    """For pi, run the same launcher with the stand-in first on the tab's PATH.

    Exact mode uses only skill roots passed with --add-dir. The owner's global
    prompt is also omitted in that mode unless explicitly requested.
    """
    if choice.role == "specialist" and not exact_skills:
        raise ValueError("a specialist needs its job launch; specialist resume is not available yet")
    if choice.name == "claude":
        return argv
    # Keep the part's environment outside the wrapper so a part's PATH is prepended, not replaced.
    start = _command_start(argv)
    options = {"model": choice.model, "adapter": choice.adapter, "user_skills": choice.user_skills}
    if exact_skills:
        options["exact_skills"] = True
        if include_global_prompt:
            options["include_global_prompt"] = True
    return (argv[:start] or ["env"]) + ["COS_HARNESS_OPTIONS=" + json.dumps(options), sys.executable, WRAPPER,
                                       "--harness", choice.name, "--role", choice.role,
                                       "--initiative", initiative, "--", *argv[start:]]


def _command_start(argv: list[str]) -> int:
    if not argv or argv[0] != "env":
        return 0
    index = 1
    while index < len(argv) and re.match(r"[A-Za-z_][A-Za-z0-9_]*=", argv[index]):
        index += 1
    return index if index > 1 else 0


def moved(asked: str, folder: Path, role: str) -> str:
    """Why pi may not start here: the launcher left the folder the agent was opened in; "" when it may.

    A worker's "own folder" rules follow the folder it starts in. An initiative manager's don't.
    """
    if not asked or role == "initiative-manager" or Path(asked).resolve() == folder.resolve():
        return ""
    return (f"the launcher moved this agent from {asked} to {folder}, and its folder rules would follow: not started. "
            f"Keep the launcher in the folder it is given, or open the agent in {folder} if that is where it belongs")


def stay(asked: str, folder: Path, role: str) -> None:
    """Refuse a start that `moved` has a reason against."""
    if why := moved(asked, folder, role):
        raise ValueError(why)


def note_start(record: Path, since: float) -> dict[str, str]:
    """What pi's stand-in noted as it started in a terminal, if that was after `since`: folder, and error."""
    try:
        if record.stat().st_mtime < since:
            return {}
        data = json.loads(record.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {key: value for key, value in data.items() if key in ("folder", "error") and isinstance(value, str)}


def wrapped(argv: list[str]) -> bool:
    """Whether cos is starting this argv through its pi wrapper."""
    start = _command_start(argv)
    return argv[start:start + 2] == [sys.executable, WRAPPER]


def check_skill(path: Path) -> None:
    """Check the name and description of a skill, without loading YAML."""
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        raise ValueError("missing frontmatter")
    front = lines[1:lines.index("---", 1)]
    names = [line[5:].strip() for line in front if line.startswith("name:")]
    descriptions = [i for i, line in enumerate(front) if line.startswith("description:")]
    if names != [path.parent.name]:
        raise ValueError("name must match the folder")
    if len(descriptions) != 1:
        raise ValueError("one description is required")
    i = descriptions[0]
    raw_value = front[i][len("description:"):]
    value = raw_value.strip()
    following = next((line for line in front[i + 1:] if line.strip()), "")
    if not value or value.startswith("#") or following.startswith((" ", "\t")):
        raise ValueError("description must be one line")
    if value[0] in "\"'":
        if len(value) < 2 or value[-1] != value[0]:
            raise ValueError("description quote is not closed")
    elif value.startswith(("|", ">")) or ": " in raw_value or " #" in raw_value:
        raise ValueError("description must be quoted")
