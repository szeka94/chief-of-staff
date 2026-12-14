"""Assemble the stable entry points inside a split install."""

from __future__ import annotations

from pathlib import Path
from shlex import quote

from wiring.items import File, Item, Link, safe_parent


def _missing_root(link: Path, _target: Path) -> bool:
    return link.readlink().is_absolute() and not link.exists()


def _shim(home: Path) -> str:
    return (
        "#!/bin/sh\n"
        f"export MANAGER_HOME={quote(str(home))}\n"
        'if [ ! -x "$MANAGER_HOME/.cos/root/bin/manager" ]; then '
        'cos wire --home "$MANAGER_HOME" --in-install-only || exit $?; fi\n'
        'exec "$MANAGER_HOME/.cos/root/bin/manager" "$@"\n'
    )


def install_items(root: Path, home: Path) -> list[Item]:
    """Build the ordered items for an existing install apart from the code."""
    safe_parent(home / "manager.toml")
    if not home.is_dir():
        raise ValueError(f"home is not a directory: {home}")
    if home == root:
        raise ValueError("wiring needs a home apart from the framework")
    skills = sorted((root / ".claude/skills").glob("*/SKILL.md"))
    return [
        Link(".cos/root", home / ".cos/root", root, repair=_missing_root),
        Link("core", home / "core", Path(".cos/root/core")),
        Link("docs", home / "docs", Path(".cos/root/docs")),
        *(
            Link(
                f"skill {skill.parent.name}",
                home / ".claude/skills" / skill.parent.name,
                Path("../../.cos/root/.claude/skills") / skill.parent.name,
            )
            for skill in skills
        ),
        Link("agent manager", home / ".claude/agents/manager.md", Path("../../mission.md")),
        File("bin/manager", home / "bin/manager", _shim(home), executable=True),
    ]
