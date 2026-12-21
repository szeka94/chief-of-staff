"""Open a specialist class's setup: a tab in a home that learns it and writes the class's interface there."""

from __future__ import annotations

import json
import shlex
import shutil
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING, cast

from skillstore import provider
from specialists import manifest, registry, setup_gate, store

from .specialist_launch import _PLAIN, Session, _refused, _source

if TYPE_CHECKING:
    from initiative import Part

SUFFIX = "-setup"  # the tab's name: <class>-setup


def tab_name(name: str) -> str:
    """The setup tab of a class, in its home's space (the window's list looks for it)."""
    return f"{name}{SUFFIX}"


def _class(home: Path, name: str) -> manifest.SpecialistClass:
    if reason := registry.class_reason(home, name):
        raise ValueError(f"{name}: {reason}")
    cls = manifest.load(store.class_dir(home, name)).specialist
    if cls is None or not cls.interface.setup:
        raise ValueError(f"{name} ships no setup skill ([interface] setup): its interface is written by hand")
    return cls


OUTWARD = ("curl", "wget", "ssh", "scp", "sftp", "rsync", "nc", "ncat", "socat", "telnet", "ftp", "gh")


def permissions(interface: Path, check: str) -> dict[str, list[str]]:
    """The setup policy: read the home, write only its interface, run its check; nothing outward.

    Deny rules come before allow rules in Claude Code, so a write outside the interface is denied by
    the setup's hook (settings), not here. The session has no MCP server but cos
    (--strict-mcp-config) and starts in default mode: anything not listed asks the owner in the tab,
    and the auto mode classifier never decides for it.
    """
    inside = f"/{interface}/**"
    outward = [f"Bash({command} *)" for command in OUTWARD]
    return {
        "allow": ["Read", "Glob", "Grep", f"Edit({inside})", f"Write({inside})", f"Bash({check})"],
        "deny": ["mcp__claude_ai_*", "WebFetch", "WebSearch", "Bash(git push *)", *outward],
    }


def settings(home: Path, interface: Path, check: str) -> dict[str, object]:
    """The setup tab's settings: its env, its policy and the hook that keeps its writes in the interface."""
    gate = Path(cast(Path, import_module("hubtools.base").CODE)) / "core" / "bin" / "setup-gate.py"
    hook = {"type": "command", "command": f"python3 {shlex.quote(str(gate))} {shlex.quote(str(interface))}"}
    return {
        "env": {"MANAGER_HOME": str(home)},
        "permissions": {**permissions(interface, check), "defaultMode": "default"},
        "hooks": {"PreToolUse": [{"matcher": setup_gate.MATCHER, "hooks": [{**hook, "timeout": 10}]}]},
    }


def _first_message(cls: manifest.SpecialistClass, ref: store.HomeRef, interface: Path, check: str) -> str:
    where = "the owner" if ref.is_owner else f"the {ref.initiative} initiative"
    return (
        f"Use your {cls.interface.setup} skill to set up the {cls.name} specialist for {where}: learn what it "
        f"needs from this home and ask the owner the rest, then write it to {interface} and nowhere else. "
        f"When it is written, run `{check}` and say what it printed."
    )


def _assemble(hub_dir: Path, key: str, home: Path, cls: manifest.SpecialistClass, config: dict[str, object]) -> Path:
    folder = hub_dir / "assembly" / key
    if folder.parent.is_symlink() or folder.is_symlink():
        raise ValueError("an assembly folder must not be a link")
    skills = folder / ".claude" / "skills"
    if folder.exists():
        shutil.rmtree(folder)
    skills.mkdir(parents=True)
    skill = provider.setup_skill(home, cls)
    (skills / skill.name).symlink_to(skill.path.resolve())
    (folder / "settings.json").write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    return folder


def open_setup(session: Session, initiative: str, name: str) -> str:
    """Start the class's setup as a tab in the home's space, with plain claude and the home's env.

    The home's launcher may bring permissions of its own; the setup policy must hold, so it isn't used.
    """
    if not session.manages or (not initiative and session.role != "manager"):
        raise _refused("only the manager or that initiative's manager opens a specialist's setup")
    if session.manager_home is None:
        raise _refused("this session has no manager home for a specialist's setup")
    home = session.manager_home
    ref = store.HomeRef(session.mine(initiative) if initiative else "")
    try:
        cls = _class(home, name)
        room = _source(home, ref)
        tab = tab_name(name)
        snap = session.herdr.snapshot()
        if snap.is_live(snap.tab(room.space, tab)):
            raise _refused(f"{room.name} has its {name} setup running already (tab {tab})")
        interface = store.interface_dir(home, ref, name)
        interface.mkdir(parents=True, exist_ok=True)
        script = Path(cast(Path, import_module("hubtools.base").CODE)) / "core" / "bin" / "specialist.py"
        check = f"python3 {script} --home {home} check {name} {ref.label}"
        folder = _assemble(session.spool.root, f"{ref.label}--{tab}", home, cls, settings(home, interface, check))
        hub = import_module("hub")
        argv = [
            "env",
            *(f"{k}={v}" for k, v in {**room.env, "MANAGER_HOME": str(home)}.items()),
            *shlex.split(_PLAIN),
            *hub.claude_args(home, session.me, ref.initiative, at=session.place),
            f"--add-dir={folder}",
            f"--add-dir={interface}",
            f"--settings={folder / 'settings.json'}",
            "--strict-mcp-config",
            "--permission-mode",
            "default",
        ]
        part = cast("Part", import_module("initiative").Part(tab))
        part.folder = room.folder
        part.task = _first_message(cls, ref, interface, check)
        out = session.cos(lambda c: 0 if c.start_tab(room, part, snap, argv) else 1)
    except (OSError, ValueError, TypeError, import_module("herdr").HerdrError) as exc:
        raise _refused(str(exc)) from None
    return f"{out}\nSetting up {name} for {ref.label} in tab {tab}"
