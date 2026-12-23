"""The skills a Codex worker gets: the ones Claude Code would have in the same folder.

Claude Code reads `.claude/skills` in the project and in the user's home; Codex reads `.agents/skills`
in both, and `skills` in its own home. So a worker's Codex home gets the project's as a copy and the
user's as links, and what Codex finds by itself is switched off: a skill in both places would show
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
from collections import Counter
from pathlib import Path

CLAUDE, AGENTS = ".claude/skills", ".agents/skills"
COPIED = ("project", "commands")  # folders in a worker's skills, the one that wins first
SIZE_MAX = 50 * 1024 * 1024  # bytes of one project's skills
TIMEOUT = 60.0
FOLDERS_MAX = 20000
SETTING_MAX = 120_000  # bytes; Linux takes no longer argument than 128 KiB
TOP = re.compile(r"\ufeff?---[ \t]*\n(.*?)^(?:---|\.\.\.)[ \t]*$", re.DOTALL | re.MULTILINE)
KEY = re.compile(r"""^[ \t]*["']?name["']?[ \t]*:(.*)$""", re.MULTILINE | re.IGNORECASE)
OWNERS = re.compile(
    r"""^["']?disable-model-invocation["']?[ \t]*:[ \t]*["']?(?:true|yes|on)\b""", re.MULTILINE | re.IGNORECASE
)
ABOUT = re.compile(r"^description:[ \t]*(\S.*)$", re.MULTILINE)
COMMANDS = ".claude/commands"
NAME_MAX = 200  # a longer one is no name
PLAIN = re.compile(r"""(["']?)([\w][\w .:-]*?)\1(?:[ \t]+#.*)?""")
SYSTEM = ("/usr", "/bin", "/lib", "/lib64")
PRIVATE = (".claude", ".codex", ".ssh", ".gnupg", ".aws", ".kube", ".config", ".config/gh", ".local")
GLOB = re.compile(r"[\[*?]")  # Codex takes a path with one for a pattern, and opens no pattern
SECRET = re.compile(
    r"\.env(?:rc|\.(?!example$|sample$|template$).*)?|[^.].*\.(?:env|pem|key|p12|pfx|jks|kdbx)(?:\.(?:old|bak))?|id_(?:rsa|dsa|ecdsa|ed25519)|\.ssh|\.gnupg|\.aws"
    r"|\.(?:netrc|npmrc|pypirc|pgpass|git-credentials)|\.?credentials(?:\.json)?|secrets?\.(?:json|ya?ml|toml)|auth\.json",
    re.IGNORECASE,
)


def _real(path: Path) -> Path | None:
    """The folder this really is; none when it isn't one, or is a link that leads back to itself."""
    try:
        found = path.resolve()
        return found if found.is_dir() else None
    except (OSError, RuntimeError):
        return None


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
    return _real(user_home / CLAUDE)


def _inside(skill: Path) -> list[Path]:
    """Everything called SKILL.md in there, also a link that leads nowhere."""
    return [Path(at, "SKILL.md") for at, folders, files in os.walk(skill) if "SKILL.md" in (*folders, *files)]


def _chosen_and_not(user_home: Path) -> tuple[list[Path], list[Path]]:
    """The user's own skills for agents, each where it is in the user's folder, and those a worker can't have.

    Whoever reads a skill reads every skill inside it. So it stays out when one of them is only the user's to
    start, or can't be read to find that out. So does one Codex can't open, for its folder's name.
    """
    own = personal(user_home)
    roots = (own, *sorted(own.glob("synced/*"))) if own else ()
    chosen: list[Path] = []
    left_out: list[Path] = []
    for skill in (skill for root in roots for skill in skills_in(root)):
        try:
            if for_owner(skill / "SKILL.md"):
                continue
            real = skill.resolve()
            fine = not GLOB.search(str(real)) and not any(map(for_owner, _inside(real)))
        except OSError:
            fine = False
        (chosen if fine else left_out).append(skill)
    return chosen, left_out


def mixed(user_home: Path) -> list[Path]:
    """The user's own skills a worker doesn't get for what is inside them."""
    return _chosen_and_not(user_home)[1]


def shared(user_home: Path) -> list[Path]:
    """The user's own skills a worker gets."""
    return _chosen_and_not(user_home)[0]


def readable(user_home: Path) -> set[Path]:
    """The folders of those skills, where they really are: the user may keep one elsewhere, and link it.

    What such a folder links to outside itself stays closed, and so does one that holds the user's home, skills
    or settings.
    """
    if (own := personal(user_home)) is None:
        return set()
    kept = [own, user_home.resolve(), *(at for name in PRIVATE if (at := _real(user_home / name)))]
    real = {skill.resolve() for skill in shared(user_home)}
    return {at for at in real if not any(one.is_relative_to(at) for one in kept)}


def secrets(folder: Path) -> set[Path]:
    """The files and folders in there that by their name hold passwords or keys."""
    found: set[Path] = set()
    for at, folders, files in os.walk(folder):
        found |= {Path(at, name) for name in (*folders, *files) if SECRET.fullmatch(name)}
        folders[:] = [name for name in folders if not SECRET.fullmatch(name)]
    return {path for path in found if not path.is_symlink()}  # where a link leads has its own name


def called(skill: Path) -> str:
    """What a skill calls itself: Codex goes by this, not by the folder. Empty when it isn't plainly one name."""
    try:
        text = (skill / "SKILL.md").read_text(encoding="utf-8", errors="replace").replace("\r", "\n")
    except OSError:
        return ""
    if not text.lstrip("\ufeff").startswith("---"):
        return skill.name
    top = TOP.match(text)
    said = KEY.findall(top.group(1)) if top else []
    line = said[0].strip(" \t") if len(said) == 1 else ""
    plain = PLAIN.fullmatch(line) if len(line) <= NAME_MAX else None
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


def commands(folder: Path, to: Path) -> list[str]:
    """Write the project's commands, which only Claude Code knows, as skills into the new folder `to`.

    Each keeps its whole text, the settings at its top too: nothing it says may get lost. Returns
    the files that can't be a skill: by their name, or since another has it already.
    """
    raw, left_out = to.with_name(f"{to.name}.raw"), []
    unpack(folder, raw, COMMANDS)
    to.mkdir()
    for path in sorted(at for at in raw.rglob("*.md") if at.is_file()):
        if for_owner(path):
            continue
        name = ":".join(path.relative_to(raw).parts).removesuffix(".md")
        plain = PLAIN.fullmatch(json.dumps(name))  # as `called` reads it back: without that, `fill` drops it
        if not plain or name.startswith(".") or len(name.encode()) > NAME_MAX or (to / name).exists():
            left_out.append(os.fsencode(path.relative_to(raw)).decode(errors="replace"))
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        described = ABOUT.search(_top(text))
        about = described.group(1).strip().strip("\"'") if described else f"The project's command /{name}"
        top = f"---\nname: {json.dumps(name)}\ndescription: {json.dumps(about, ensure_ascii=False)}\n---\n"
        note = "\nWhere this says $ARGUMENTS, $1 and so on, it means what you were asked to use it with.\n\n"
        (to / name).mkdir()
        (to / name / "SKILL.md").write_text(top + note + text, encoding="utf-8")
    shutil.rmtree(raw)
    return left_out


def _is_skill(folder: Path) -> bool:
    try:
        return (folder / "SKILL.md").is_file()
    except OSError:  # closed to its own user
        return False


def skills_in(root: Path) -> list[Path]:
    """The skills right in this folder."""
    return [skill for skill in sorted(root.iterdir()) if _is_skill(skill)] if root.is_dir() else []


def fill(home: Path, folder: Path, user_home: Path) -> list[str]:
    """Make the skills folder of a worker's Codex home anew. Returns the commands that can't be a skill."""
    skills = home / "skills"
    if skills.is_symlink():
        skills.unlink()
    shutil.rmtree(skills, ignore_errors=True)
    unpack(folder, skills / "project")
    left_out = commands(folder, skills / "commands")
    taken: set[str] = set()
    if own := personal(user_home):
        taken = _names(own)
        for skill in shared(user_home):
            link = skills / "personal" / skill.relative_to(own)
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(skill.resolve())
    # Claude Code takes the user's own skill over a project's of the same name, and that over a command.
    for root in (skills / one for one in COPIED):
        here = _names(root)
        for skill in skills_in(root):
            # One whose name can't be read could be posing as one of the user's.
            if not called(skill) or taken.intersection((skill.name, called(skill))) or for_owner(skill / "SKILL.md"):
                shutil.rmtree(skill)
        taken |= here
    return left_out


def _names(root: Path) -> set[str]:
    return {name for skill in skills_in(root) for name in (skill.name, called(skill))}


def _is_folder(entry: os.DirEntry[str]) -> bool:
    try:
        return entry.is_dir()
    except OSError:  # a link that leads back to itself
        return False


def _loadable(root: Path) -> set[Path]:
    """Every skill file Codex could find below `root`: it goes into folders at any depth, linked ones too."""
    found, seen = set(), set()
    todo = [(root, root)]  # a folder, and the entry right in `root` it was reached through
    below: Counter[Path] = Counter()
    while todo:
        folder, top = todo.pop()
        at = _real(folder)
        if at is None or at in seen:
            continue
        seen.add(at)
        below[top] += 1
        if len(seen) > FOLDERS_MAX:
            raise ValueError(f"{str(below.most_common(1)[0][0])!a} leads to too many folders to look for skills in")
        try:
            entries = list(os.scandir(at))
        except PermissionError:  # closed to Codex too
            continue
        for entry in entries:
            if _is_folder(entry):  # also one called SKILL.md
                if not entry.name.startswith("."):
                    todo.append((at / entry.name, root / entry.name if folder == root else top))
            elif entry.name == "SKILL.md":
                found.add(at / entry.name)
    return found


def _switched_off(paths: set[Path]) -> str:
    """The setting that turns these skills off; a mistake names the one that can't be."""
    tables = []
    for path in sorted(paths):
        text = json.dumps(str(path), ensure_ascii=False).replace("\x7f", "\\u007f")  # TOML takes no bare DEL
        try:
            text.encode()
        except UnicodeEncodeError:
            raise ValueError(f"{str(path)!a} has a name that isn't UTF-8, so it can't be switched off") from None
        tables.append(f"{{path={text},enabled=false}}")
    said = f"skills.config=[{','.join(tables)}]"
    if len(said.encode()) > SETTING_MAX:
        folder, count = Counter(path.parent.parent for path in paths).most_common(1)[0]
        raise ValueError(f"{len(paths)} skills would have to be switched off, too many: {count} are in {str(folder)!a}")
    return said


def _chosen(home: Path, user_home: Path) -> set[Path]:
    """The skill files a worker gets, of those `fill` left in its Codex home."""
    copied = [skill for one in COPIED for skill in skills_in(home / "skills" / one)]
    return {skill.resolve() / "SKILL.md" for skill in (*copied, *shared(user_home))}


def settings(home: Path, folder: Path, user_home: Path) -> list[str]:
    """The Codex arguments that leave only the chosen skills of `fill`, each with its description."""
    roots = (home / "skills", folder / AGENTS, folder / ".codex/skills", user_home / AGENTS)
    found = {path for root in roots for path in _loadable(root)} - _chosen(home, user_home)
    lines = ("skills.bundled.enabled=false", _switched_off(found))
    return ["--disable", "omit_skill_descriptions", *(arg for line in lines for arg in ("-c", line))]
