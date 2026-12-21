"""Assemble the selected skills and launch files in the hub's runtime folder."""

from __future__ import annotations

import json
import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple

from specialists import store

from .provider import Skill, skills_for


class Session(NamedTuple):
    """Identify the home, role and harness for one launch."""

    home: Path
    role: str
    initiative: str = ""
    specialist: str = ""
    harness: str = "claude"
    hide_user_settings: bool = False
    user_home: Path | None = None


class LaunchFiles(NamedTuple):
    """Supply a mission, job directory, rendered settings, bound servers and refusals."""

    mission: Path | None = None
    job: Path | None = None
    settings: Mapping[str, object] | None = None
    servers: Mapping[str, Mapping[str, object]] | None = None
    refused: Mapping[str, str] | None = None


class Assembly(NamedTuple):
    """A published folder and the shared Claude-style flags recorded in its manifest."""

    folder: Path
    flags: tuple[str, ...]


def _flags(folder: Path, session: Session, *, has_servers: bool) -> tuple[str, ...]:
    args = [f"--add-dir={folder}"]
    if session.specialist:
        args.append(f"--settings={folder / 'settings.json'}")
    if has_servers:
        args.append(f"--mcp-config={folder / 'mcp.json'}")
    if session.specialist:
        args.append("--strict-mcp-config")
    if session.hide_user_settings:
        args.append("--setting-sources=project,local")
    return tuple(args)


def _agent_text(session: Session, name: str, mission: Path, job: Path | None) -> str:
    text = mission.read_text(encoding="utf-8-sig")
    if not text.startswith("---\n"):
        text = f"---\nname: {name}\ndescription: Mission for {name}\n---\n\n{text}"
    if session.specialist:
        ref = store.HomeRef(session.initiative)
        interface = store.interface_dir(session.home, ref, name)
        memory = store.memory_dir(session.home, ref, name)
        text = f"{text.rstrip()}\n\nInterface: `{interface}`\nMemory: `{memory}`\n"
        if job is not None:
            text += f"Job: `{job}`\n"
        text += "\n" + needs_running(ref)
    return text


def needs_running(ref: store.HomeRef) -> str:
    """The framework's rule for every specialist: what the home runs, the home brings up."""
    who, to = ("the manager", "manager") if ref.is_owner else (f"{ref.initiative}'s initiative manager", ref.initiative)
    return (
        "## When the work needs something running\n\n"
        "If a step needs the home's app or environment up (its web app to record, a dev server, a "
        f"database), don't start, install or fake it yourself: ask {who} with the cos `send` tool "
        f'(to: "{to}"), saying what must run, for what, and for how long. Then wait for the reply, '
        "which comes into this conversation, and go on once it says the environment is up. Tell "
        f"{who} when you no longer need it.\n"
    )


def _write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _write_files(folder: Path, session: Session, files: LaunchFiles, skills: Sequence[Skill]) -> None:
    claude = folder / ".claude"
    links = claude / "skills"
    links.mkdir(parents=True)
    for skill in skills:
        if skill.name in {"", ".", ".."} or Path(skill.name).name != skill.name:
            raise ValueError(f"invalid skill name: {skill.name!r}")
        target = links / skill.name
        if skill.extension is None:
            target.symlink_to(skill.path.resolve(), target_is_directory=True)
            continue
        target.mkdir()
        (target / "SKILL.md").write_text(skill.text(), encoding="utf-8")
        for companion in skill.path.iterdir():
            if companion.name != "SKILL.md":
                (target / companion.name).symlink_to(companion.resolve())
    settings = dict(files.settings or {})
    if files.mission is not None:
        name = session.specialist or session.role
        agents = claude / "agents"
        agents.mkdir()
        definition = _agent_text(session, name, files.mission, files.job)
        (agents / f"{name}.md").write_text(definition, encoding="utf-8")
        settings["agent"] = name
    _write_json(folder / "settings.json", settings)
    _write_json(
        folder / "mcp.json", {"mcpServers": {name: dict(server) for name, server in (files.servers or {}).items()}}
    )


def _destination(hub_dir: Path, key: str, session: Session) -> Path:
    prefix = f"{store.HomeRef(session.initiative).label}--"
    if not key.startswith(prefix) or not key[len(prefix) :] or any(c in key for c in "/\\\0"):
        raise ValueError("assembly key must be <initiative or owner>--<tab>")
    if not hub_dir.is_absolute():
        raise ValueError("assembly needs an absolute hub folder")
    folder = hub_dir / "assembly" / key
    if folder.parent.is_symlink() or folder.is_symlink():
        raise ValueError("an assembly folder must not be a link")
    return folder


def _selected(session: Session, root: Path) -> list[Skill]:
    return skills_for(
        session.role,
        session.home,
        session.specialist,
        initiative=session.initiative,
        root=root,
        user_home=session.user_home,
    )


def assemble(
    session: Session,
    root: Path,
    key: str,
    hub_dir: Path,
    *,
    files: LaunchFiles | None = None,
    skills: Sequence[Skill] | None = None,
) -> Assembly:
    """Select skills (or take the ones given) and rebuild one assembly, untouched if preparation fails."""
    files = files if files is not None else LaunchFiles()
    folder = _destination(hub_dir, key, session)
    if skills is None:
        skills = _selected(session, root)
    flags = _flags(folder, session, has_servers=bool(files.servers))
    folder.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(dir=folder.parent) as directory:
        staging = Path(directory) / "launch"
        staging.mkdir(mode=0o700)
        _write_files(staging, session, files, skills)
        _write_json(
            staging / "manifest.json",
            {
                "session": {
                    "home": str(session.home),
                    "role": session.role,
                    "initiative": session.initiative,
                    "specialist": session.specialist,
                    "harness": session.harness,
                },
                "skills": [
                    {
                        "name": s.name,
                        "path": str(s.path),
                        "source": s.source,
                        **({"extension": str(s.extension)} if s.extension else {}),
                    }
                    for s in skills
                ],
                "refused": dict(files.refused or {}),
                "flags": flags,
            },
        )
        if folder.exists():
            shutil.rmtree(folder)
        staging.rename(folder)
    return Assembly(folder, flags)
