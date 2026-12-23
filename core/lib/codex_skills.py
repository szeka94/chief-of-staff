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
import re
import shlex
import shutil
import subprocess
import tarfile
from pathlib import Path

CLAUDE, AGENTS = ".claude/skills", ".agents/skills"
SIZE_MAX = 50 * 1024 * 1024  # bytes of one project's skills
TIMEOUT = 60.0
FOLDERS_MAX = 2000
TOP = re.compile(r"\ufeff?---[ \t]*\n(.*?)^(?:---|\.\.\.)[ \t]*$", re.DOTALL | re.MULTILINE)
KEY = re.compile(r"""^[ \t]*["']?name["']?[ \t]*:(.*)$""", re.MULTILINE | re.IGNORECASE)
OWNERS = re.compile(
    r"""^["']?disable-model-invocation["']?[ \t]*:[ \t]*["']?(?:true|yes|on)\b""", re.MULTILINE | re.IGNORECASE
)
ABOUT = re.compile(r"^description:[ \t]*(\S.*)$", re.MULTILINE)
COMMANDS = ".claude/commands"
PLAIN = re.compile(r"""[ \t]+(["']?)([\w][\w .:-]*?)\1[ \t]*(?:[ \t]#.*)?""")
SYSTEM = ("/usr", "/bin", "/lib", "/lib64")


def _packed(folder: Path, what: str) -> bytes:
    """A folder of the project's as a tar, links followed.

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
    pack = ["tar", "-C", str(folder / what), "--dereference", "--ignore-failed-read", "-cf", "-", "."]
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


def called(skill: Path) -> str:
    """What a skill calls itself: Codex goes by this, not by the folder. Empty when it isn't plainly one name."""
    text = (skill / "SKILL.md").read_text(encoding="utf-8", errors="replace").replace("\r", "\n")
    if not text.lstrip("\ufeff").startswith("---"):
        return skill.name
    top = TOP.match(text)
    said = KEY.findall(top.group(1)) if top else []
    plain = PLAIN.fullmatch(said[0]) if len(said) == 1 else None
    return plain.group(2) if plain else ""


def unpack(folder: Path, to: Path, what: str = CLAUDE) -> None:
    """Copy a project's skills into the new folder `to`: plain files only, whatever the project's are."""
    to.mkdir(parents=True)
    if not (folder / what).is_dir():
        return
    try:
        with tarfile.open(fileobj=io.BytesIO(_packed(folder, what))) as packed:
            packed.extractall(to, filter="data")
    except tarfile.TarError as exc:
        raise ValueError(f"the project's skills could not be read: {exc}") from None


def _top(text: str) -> str:
    """The settings at the top of a skill or a command."""
    found = TOP.match(text.replace("\r", "\n"))
    return found.group(1) if found else ""


def for_owner(path: Path) -> bool:
    """Whether only the owner starts this skill or command: Claude never sees it by itself."""
    return OWNERS.search(_top(path.read_text(encoding="utf-8", errors="replace"))) is not None


def commands(folder: Path, to: Path) -> None:
    """Write the project's commands, which only Claude Code knows, as skills into the new folder `to`."""
    raw = to.with_name(f"{to.name}.raw")
    unpack(folder, raw, COMMANDS)
    to.mkdir()
    for path in sorted(raw.rglob("*.md")):
        if for_owner(path):
            continue
        name = ":".join(path.relative_to(raw).with_suffix("").parts)
        text = path.read_text(encoding="utf-8", errors="replace")
        said = ABOUT.search(_top(text))
        about = said.group(1).strip().strip("\"'") if said else f"The project's command /{name}"
        top = f"---\nname: {json.dumps(name)}\ndescription: {json.dumps(about, ensure_ascii=False)}\n---\n"
        note = "\nWhere this says $ARGUMENTS, $1 and so on, it means what you were asked to use it with.\n\n"
        (to / name).mkdir()
        (to / name / "SKILL.md").write_text(top + note + TOP.sub("", text, count=1), encoding="utf-8")
    shutil.rmtree(raw)


def skills_in(root: Path) -> list[Path]:
    """The skills right in this folder."""
    return [skill for skill in sorted(root.iterdir()) if (skill / "SKILL.md").is_file()] if root.is_dir() else []


def fill(home: Path, folder: Path, user_home: Path) -> None:
    """Make the skills folder of a worker's Codex home anew."""
    skills = home / "skills"
    if skills.is_symlink():
        skills.unlink()
    shutil.rmtree(skills, ignore_errors=True)
    unpack(folder, skills / "project")
    commands(folder, skills / "commands")
    taken: set[str] = set()
    if own := personal(user_home):
        (skills / "personal").symlink_to(own)
        taken = _names(own)
    # Claude Code takes the user's own skill over a project's of the same name, and that over a command.
    for root in (skills / "project", skills / "commands"):
        here = _names(root)
        for skill in skills_in(root):
            # One whose name can't be read could be posing as one of the user's.
            if not called(skill) or taken.intersection((skill.name, called(skill))) or for_owner(skill / "SKILL.md"):
                shutil.rmtree(skill)
        taken |= here


def _names(root: Path) -> set[str]:
    return {name for skill in skills_in(root) for name in (skill.name, called(skill))}


def _own_skills(root: Path) -> list[str]:
    """The skill files below a project's `.agents/skills`, as they are in the project: links lead elsewhere."""
    if any(at.is_symlink() for at in (root, root.parent)):
        return []
    found = []
    for count, (at, _, names) in enumerate(os.walk(root)):
        if count > FOLDERS_MAX:
            raise ValueError(f"{root} has more than {FOLDERS_MAX} folders")
        found += [str(Path(at) / name) for name in names if name == "SKILL.md"]
    return found


def settings(folder: Path, user_home: Path) -> list[str]:
    """The Codex arguments that leave only the skills of `fill`, each with its description."""
    found = _own_skills(folder / AGENTS) + _own_skills((user_home / AGENTS).resolve())
    if own := personal(user_home):
        mine = [skill / "SKILL.md" for root in (own, *own.glob("synced/*")) for skill in skills_in(root)]
        found += [str(path.resolve()) for path in mine if for_owner(path)]
    off = ",".join(f"{{path={json.dumps(path, ensure_ascii=False)},enabled=false}}" for path in sorted(found))
    lines = ("skills.bundled.enabled=false", f"skills.config=[{off}]")
    return ["--disable", "omit_skill_descriptions", *(arg for line in lines for arg in ("-c", line))]
