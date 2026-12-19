"""Prepare the owner files and stable entry points inside a split install."""

from __future__ import annotations

from pathlib import Path
from shlex import quote
from shutil import copyfileobj

from release import version
from wiring import layout, legacy
from wiring.items import File, Item, Link, safe_parent

_KEEP = ("reports", "briefings", "archive/journal", "archive/todos")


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
    layout.separate(root, home)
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
        File(
            "bin/cos",
            home / "bin/cos",
            "#!/bin/sh\n"
            f'if [ -z "${{MANAGER_HOME:-}}" ]; then export MANAGER_HOME={quote(str(home))}; fi\n'
            f'exec python3 {quote(str(home / "core/bin/cos.py"))} "$@"\n',
            executable=True,
        ),
        File("bin/manager", home / "bin/manager", _shim(home), executable=True),
    ]


def _installed(home: Path) -> bool:
    marker = home / ".cos/version.toml"
    safe_parent(marker)
    if marker.is_symlink() or not marker.is_file():
        return False
    stamp = version.read_stamp(home)
    return stamp is not None and stamp.layout == layout.SPLIT


def _copy_templates(source: Path, home: Path) -> None:
    for relative in (source / "install-files.txt").read_text(encoding="utf-8").splitlines():
        dest = home / relative
        safe_parent(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with (source / dest.name).open("rb") as template, dest.open("xb") as out:
            copyfileobj(template, out)
    for relative in _KEEP:
        folder = home / relative
        folder.mkdir(parents=True)
        (folder / ".gitkeep").touch(exist_ok=False)
    (home / "initiatives").mkdir()


def prepare_home(root: Path, home: Path, *, day: str, backup: Path | None = None) -> list[str]:
    """Scaffold an empty home, or reapply the links of a stamped split install."""
    layout.separate(root, home)
    if any(char in str(home) for char in "\r\n\0"):
        raise ValueError("the home must fit on one line")
    safe_parent(home / "manager.toml")
    review: list[str] = []
    if backup is not None:
        records, review = legacy.preflight(root, backup, home)
    home.mkdir(mode=0o700, parents=True, exist_ok=backup is None)
    installed = _installed(home)
    if not installed and next(home.iterdir(), None) is not None:
        raise ValueError(f"{home} is not empty and is not a split install; left it alone. See /migrate-install")
    stamp = None if installed else version.Stamp(version.current(root), "", day, day, layout.SPLIT)
    if stamp is not None:
        if backup is None:
            _copy_templates(root / "core/templates", home)
        else:
            legacy.restore(backup, home, records)
            if old := version.read_stamp(backup):
                stamp = version.Stamp(old.version, old.previous, old.installed, day, layout.SPLIT)
        (home / ".gitignore").write_text(
            "/.cos/root\n/.cos/*.log\n.signals/\n.claude/settings.local.json\n__pycache__/\n", encoding="utf-8"
        )
    for item in install_items(root, home):
        item.apply()
    if stamp is not None:
        version.write_stamp(home, stamp)
    return review
