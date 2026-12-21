"""Select skills from the framework and the install without assembling a session."""

from __future__ import annotations

import re
from importlib import import_module
from pathlib import Path
from typing import NamedTuple, cast

import paths
from specialists import manifest, registry, store

_ROLES = frozenset(("manager", "initiative-manager", "agent", "ticket-agent", "specialist"))
_NAME = re.compile(r"[A-Za-z0-9_-]+")


class Skill(NamedTuple):
    """A skill's name, folder and source for the session manifest."""

    name: str
    path: Path
    source: str
    extension: Path | None = None

    def text(self) -> str:
        """Render the base once, retaining its frontmatter and supporting files."""
        base = (self.path / "SKILL.md").read_text(encoding="utf-8")
        if self.extension is None:
            return base
        return base.rstrip() + "\n\n## Local rules\n\n" + self.extension.read_text(encoding="utf-8")


class RefusedError(ValueError):
    """Why a specialist cannot be selected, and its onboarding task if known."""

    def __init__(self, reason: str, task: str = "") -> None:
        super().__init__(reason)
        self.reason = reason
        self.task = task


Refused = RefusedError


def _selection(config: Path, role: str, *, core: bool = False) -> list[str]:
    try:
        data = cast(dict[str, object], import_module("toml_lite").loads(config.read_text(encoding="utf-8")))
    except FileNotFoundError:
        if not core:
            return []
        raise
    except ValueError as exc:
        raise ValueError(f"{config}: {exc}") from None
    if extra := data.keys() - _ROLES:
        raise ValueError(f"{config}: unknown role {min(extra)!r}")
    selected: object = data.get(role, [])
    if core and selected == ["*"]:
        return ["*"]
    if not isinstance(selected, list) or any(not isinstance(s, str) or not _NAME.fullmatch(s) for s in selected):
        raise ValueError(f"{config}: {role} needs a list of skill names")
    return [str(name) for name in selected]


def _discover(folder: Path, source: str) -> list[Skill]:
    return [
        Skill(path.parent.name, path.parent, source) for path in sorted(folder.glob("*/SKILL.md")) if path.is_file()
    ]


def _named(folder: Path, name: str, source: str) -> Skill:
    if not (folder / "SKILL.md").is_file():
        raise ValueError(f"{source} skill {name!r} has no SKILL.md at {folder}")
    return Skill(name, folder, source)


def _store_skill(home: Path, name: str) -> Skill:
    folder = store.store_skill(home, name)
    skill = _named(folder, name, "store")
    entry = folder / "SKILL.md"
    if entry.resolve() != home.resolve() / entry.relative_to(home):
        raise ValueError(f"store skill {name!r} must not link to another location")
    return skill


def _role_skills(role: str, home: Path, root: Path) -> list[Skill]:
    core = store.core_skills(root)
    names = _selection(root / "core" / "skill-sets.toml", role, core=True)
    skills = _discover(core, "core") if names == ["*"] else [_named(core / name, name, "core") for name in names]
    skills.extend(_store_skill(home, name) for name in _selection(store.store_skills_config(home), role))
    return skills


def _class_skills(home: Path, ref: store.HomeRef, item: manifest.SpecialistClass) -> list[Skill]:
    name = item.name
    skills = [_named(store.class_skill(home, name, skill), skill, f"class:{name}") for skill in item.skills]
    skills.extend(_discover(store.interface_skills(home, ref, name), f"interface:{name}"))
    return skills


def setup_skills(
    home: Path, ref: store.HomeRef, item: manifest.SpecialistClass, *, root: Path = paths.ROOT
) -> list[Skill]:
    """A Set up session's skills: the same as a job's, without the availability a job needs.

    Set up runs because the home lacks what the class needs, so it is not refused for that; it is
    otherwise the real specialist, with every skill the class ships (its setup skill among them).
    """
    if not item.interface.setup:
        raise ValueError(f"{item.name} ships no setup skill")
    skills = _role_skills("specialist", home, root)
    skills.extend(_class_skills(home, ref, item))
    if item.interface.setup not in item.skills:  # a class may keep its setup skill out of its jobs
        setup = store.class_skill(home, item.name, item.interface.setup)
        skills.append(_named(setup, item.interface.setup, f"class:{item.name}"))
    return _unique(skills)


def _specialist_skills(home: Path, ref: store.HomeRef, name: str, *, mode: str, user_home: Path | None) -> list[Skill]:
    item = manifest.load(store.class_dir(home, name)).specialist
    if mode == "skills" and (item is None or item.mode != mode):
        return []
    available = registry.availability(home, ref, name, user_home=user_home)
    if not available.ok:
        if mode == "session":
            raise Refused(available.reason, available.task)
        return []
    if item is None or item.mode != mode:
        raise Refused(f"{name}: not a {mode}-mode class", available.task)
    return _class_skills(home, ref, item)


def skills_mode_skills(home: Path, ref: store.HomeRef, name: str, *, user_home: Path | None = None) -> list[Skill]:
    """A skills-mode class's skills for one home, or none while it is not available there."""
    return _specialist_skills(home, ref, name, mode="skills", user_home=user_home)


def _class_names(home: Path) -> list[str]:
    return sorted(
        path.parent.name
        for path in store.classes_dir(home).glob("*/specialist.toml")
        if _NAME.fullmatch(path.parent.name)
    )


def _unique(skills: list[Skill]) -> list[Skill]:
    seen: dict[str, str] = {}
    for skill in skills:
        if skill.name in seen:
            raise ValueError(f"skill name collision for {skill.name!r}: {seen[skill.name]} and {skill.source}")
        seen[skill.name] = skill.source
    return skills


def _customize(skills: list[Skill], folder: Path) -> list[Skill]:
    """One explicit operation per skill, scoped to this manager home."""
    by_name = {s.name: s for s in skills}
    changed: set[str] = set()
    for operation in ("add", "extend", "replace"):
        for path in sorted((folder / operation).glob("*/SKILL.md")):
            name = path.parent.name
            if not _NAME.fullmatch(name) or name in changed or path.resolve() != path.absolute():
                raise ValueError(f"invalid or conflicting local skill: {path}")
            changed.add(name)
            if (name in by_name) == (operation == "add"):
                raise ValueError(f"cannot {operation} skill {name!r} in {folder}")
            if not path.read_text(encoding="utf-8").strip():
                raise ValueError(f"empty skill: {path}")
            if operation == "extend":
                by_name[name] = by_name[name]._replace(extension=path)
            else:
                by_name[name] = Skill(name, path.parent, operation)
    return list(by_name.values())


def skills_for(
    role: str,
    home: Path,
    specialist: str = "",
    *,
    initiative: str = "",
    root: Path = paths.ROOT,
    user_home: Path | None = None,
) -> list[Skill]:
    """List the role's skills and any available class and interface skills.

    The home is the install. A specialist with no initiative uses the owner's interface.
    Unavailable skills-mode classes are omitted; an unavailable instance is refused.
    This does not run interface checks, change their records, or alter discovery at launch.
    """
    if role not in _ROLES:
        raise ValueError(f"unknown skill role {role!r}")
    if (role == "specialist") != bool(specialist):
        raise ValueError("the specialist role requires a class name; other roles do not take one")
    ref = store.HomeRef(initiative)
    skills = _role_skills(role, home, root)
    if specialist:
        skills.extend(_specialist_skills(home, ref, specialist, mode="session", user_home=user_home))
    elif not ref.is_owner:
        for name in _class_names(home):
            skills.extend(_specialist_skills(home, ref, name, mode="skills", user_home=user_home))
    skills = _unique(skills)
    if role == "manager":
        return _customize(skills, home / "skills")
    if role == "initiative-manager" and initiative:
        return _customize(skills, home / "initiatives" / initiative / "skills")
    return skills
