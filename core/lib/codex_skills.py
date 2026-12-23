"""The skills a Codex worker gets: the ones Claude Code would have in the same folder.

Claude Code reads `.claude/skills` in the project and in the user's home; Codex reads `.agents/skills`
in both, and `skills` in its own home. So a worker's Codex home gets the project's as a copy and the
user's as a link, and what Codex finds by itself is switched off: a skill in both places would show
twice, perhaps in an older version. Nothing is written in the project.
"""

from __future__ import annotations

import io
import json
import os
import shlex
import shutil
import subprocess
import tarfile
from pathlib import Path

CLAUDE, AGENTS = ".claude/skills", ".agents/skills"
SIZE_MAX = 50 * 1024 * 1024  # bytes of one project's skills
TIMEOUT = 60.0
SYSTEM = ("/usr", "/bin", "/lib", "/lib64")


def _packed(folder: Path) -> bytes:
    """The project's skills as a tar, links followed.

    Read where only the folder exists: a worker that had it before may have left a link to a file it
    can't read itself. A link out of the folder leads nowhere there, and is skipped.
    """
    binds = [arg for name in SYSTEM if Path(name).exists() for arg in ("--ro-bind", name, name)]
    inside = [
        "bwrap",
        "--unshare-all",
        "--die-with-parent",
        *binds,
        "--dev",
        "/dev",
        "--ro-bind",
        str(folder),
        str(folder),
    ]
    pack = ["tar", "-C", str(folder / CLAUDE), "--dereference", "--ignore-failed-read", "-cf", "-", "."]
    limit = ["head", "-c", str(SIZE_MAX + 1)]
    shell = f"{shlex.join(pack)} 2>/dev/null | {shlex.join(limit)}"
    try:
        done = subprocess.run(
            [*inside, "--clearenv", "--setenv", "PATH", "/usr/bin:/bin", "sh", "-c", shell],
            capture_output=True,
            timeout=TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(f"the project's skills could not be read: {type(exc).__name__}") from None
    if done.returncode or len(done.stdout) > SIZE_MAX:
        why = "too large" if len(done.stdout) > SIZE_MAX else done.stderr.decode(errors="replace").strip()[-300:]
        raise ValueError(f"the project's skills could not be read: {why}")
    return done.stdout


def personal(user_home: Path) -> Path | None:
    """The user's own skills folder, where it really is."""
    folder = (user_home / CLAUDE).resolve()
    return folder if folder.is_dir() else None


def fill(home: Path, folder: Path, user_home: Path) -> None:
    """Make the skills folder of a worker's Codex home anew."""
    skills = home / "skills"
    if skills.is_symlink():
        skills.unlink()
    shutil.rmtree(skills, ignore_errors=True)
    project = skills / "project"
    project.mkdir(parents=True)
    own = personal(user_home)
    if own:
        (skills / "personal").symlink_to(own)
    if not (folder / CLAUDE).is_dir():
        return
    try:
        with tarfile.open(fileobj=io.BytesIO(_packed(folder))) as packed:
            packed.extractall(project, filter="data")
    except tarfile.TarError as exc:
        raise ValueError(f"the project's skills could not be read: {exc}") from None
    for skill in project.iterdir():
        # Claude Code takes the user's own skill over a project's of the same name.
        if own and (own / skill.name / "SKILL.md").is_file():
            shutil.rmtree(skill, ignore_errors=True)


def settings(folder: Path, user_home: Path) -> list[str]:
    """The Codex arguments that leave only the skills of `fill`, each with its description."""
    found = [
        str(Path(at) / name)
        for root in (folder / AGENTS, user_home / AGENTS)
        for at, _, names in os.walk(root)
        for name in names
        if name == "SKILL.md"
    ]
    off = ",".join(f"{{path={json.dumps(path, ensure_ascii=False)},enabled=false}}" for path in sorted(found))
    lines = ("skills.bundled.enabled=false", f"skills.config=[{off}]")
    return ["--disable", "omit_skill_descriptions", *(arg for line in lines for arg in ("-c", line))]
