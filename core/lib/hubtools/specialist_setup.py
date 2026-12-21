"""Open a specialist class's setup: a tab in a home that learns it and writes the class's interface there."""

from __future__ import annotations

import shlex
from collections.abc import Mapping
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING, cast

from skillstore import assembly, provider
from specialists import manifest, registry, setup_gate, store

from .specialist_launch import _PLAIN, HUB_SEND, Session, _refused, _source, home_env, workdir
from .specialist_role import ROLE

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
    """The setup policy: read the home, write only its interface, run its check, ask its manager; nothing outward.

    Deny rules come before allow rules in Claude Code, so a write outside the interface is denied by
    the setup's hook (settings), not here. The session has no MCP server but cos
    (--strict-mcp-config) and starts in default mode: anything not listed asks the owner in the tab,
    and the auto mode classifier never decides for it.
    """
    inside = f"/{interface}/**"
    outward = [f"Bash({command} *)" for command in OUTWARD]
    return {
        "allow": ["Read", "Glob", "Grep", f"Edit({inside})", f"Write({inside})", f"Bash({check})", HUB_SEND],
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


def first_message(
    cls: manifest.SpecialistClass, ref: store.HomeRef, project: Path, interface: Path, check: str
) -> str:
    """Set up's first message: that it is a Set up, whose interface it writes, and how."""
    where = "the owner" if ref.is_owner else f"the {ref.initiative} initiative"
    return (
        f"Set up: write {ref.label}'s {cls.name} interface, nothing else. Use your {cls.interface.setup} skill to "
        f"learn what the {cls.name} specialist needs from {where} (its folder: {project}) and ask the owner the "
        f"rest, then write it to {interface} and nowhere else. When it is written, run `{check}` and say what "
        "it printed."
    )


def _flags(session: Session, ref: store.HomeRef, package: assembly.Assembly, interface: Path) -> list[str]:
    """Plain claude with the hub, the class's assembly and the interface, asking the owner for the rest."""
    hub = import_module("hub")
    return [
        *shlex.split(_PLAIN),
        *hub.claude_args(cast(Path, session.manager_home), session.me, ref.initiative, at=session.place),
        *package.flags,
        f"--add-dir={interface}",
        "--permission-mode",
        "default",
    ]


def open_setup(session: Session, initiative: str, name: str, *, env: Mapping[str, str]) -> str:
    """Start the class's setup as a tab in the home's space: the real specialist, writing only the interface.

    It starts where the class's jobs start (its tool's folder, when it has one), with the class's mission
    and skills and the home's env, as plain claude: the home's launcher may bring permissions of its own
    and the setup policy must hold, so it isn't used.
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
        root = Path(cast(Path, import_module("hubtools.base").CODE))
        check = f"python3 {root / 'core' / 'bin' / 'specialist.py'} --home {home} check {name} {ref.label}"
        part = cast("Part", import_module("initiative").Part(tab))
        part.folder = workdir(room, cls)
        part.task = first_message(cls, ref, room.folder, interface, check)
        package = assembly.assemble(
            assembly.Session(home, ROLE, ref.initiative, name),
            root,
            f"{ref.label}--{tab}",
            session.spool.root,
            files=assembly.LaunchFiles(
                mission=store.class_mission(home, name, cls.mission) if cls.mission else None,
                settings=settings(home, interface, check),
            ),
            skills=provider.setup_skills(home, ref, cls, root=root),
        )
        argv = [
            "env",
            *(f"{k}={v}" for k, v in home_env(home, ref, cls, room, env).items()),
            *_flags(session, ref, package, interface),
        ]
        out = session.cos(lambda c: 0 if c.start_tab(room, part, snap, argv) else 1)
    except (OSError, ValueError, TypeError, import_module("herdr").HerdrError) as exc:
        raise _refused(str(exc)) from None
    return f"{out}\nSetting up {name} for {ref.label} in tab {tab}"
