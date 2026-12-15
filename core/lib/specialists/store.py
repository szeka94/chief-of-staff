"""Resolve every path for skills, specialist classes and specialist instances."""

from __future__ import annotations

import re
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from typing import Literal

import paths

_NAME_RE = re.compile(r"[A-Za-z0-9_-]+")


def _check_name(name: str, kind: str) -> str:
    """Validate a path segment name to prevent empty segments or traversal."""
    if not isinstance(name, str) or not _NAME_RE.fullmatch(name):
        raise ValueError(f"invalid {kind} name: {name!r}")
    return name


@dataclass(frozen=True)
class HomeRef:
    """Reference to a specialist's home: either the owner or a named initiative."""

    initiative: str = ""

    def __post_init__(self) -> None:
        if self.initiative:
            _check_name(self.initiative, "initiative")

    @property
    def is_owner(self) -> bool:
        """Return whether this reference targets the owner's area."""
        return not self.initiative

    @property
    def label(self) -> str:
        """Return 'owner' or the initiative name."""
        return self.initiative or "owner"

    @classmethod
    def owner(cls) -> HomeRef:
        """Return a reference to the owner's home area."""
        return cls("")

    @classmethod
    def for_initiative(cls, name: str) -> HomeRef:
        """Return a reference to a named initiative."""
        if not name:
            raise ValueError("initiative name must not be empty")
        return cls(name)

    @classmethod
    def parse(cls, text: str) -> HomeRef:
        """Parse 'owner' or an initiative name into a HomeRef."""
        if text == "owner":
            return cls.owner()
        return cls.for_initiative(text)


def core_skills(root: Path = paths.ROOT) -> Path:
    """Return the framework's core skills directory."""
    return root / ".claude" / "skills"


def store_dir(home: Path) -> Path:
    """Return the install's store directory."""
    return home / "store"


def store_skills(home: Path) -> Path:
    """Return the install's store skills directory."""
    return store_dir(home) / "skills"


def store_skills_config(home: Path) -> Path:
    """Return the install's store skills role configuration file."""
    return store_dir(home) / "skills.toml"


def store_skill(home: Path, skill: str) -> Path:
    """Return a single skill folder inside the install's store."""
    return store_skills(home) / _check_name(skill, "skill")


def classes_dir(home: Path) -> Path:
    """Return the directory holding all specialist classes."""
    return store_dir(home) / "specialists"


def class_dir(home: Path, name: str) -> Path:
    """Return the folder for a specialist class."""
    return classes_dir(home) / _check_name(name, "specialist")


def class_manifest(home: Path, name: str) -> Path:
    """Return the manifest path for a specialist class."""
    return class_dir(home, name) / "specialist.toml"


def class_mission(home: Path, name: str, filename: str = "mission.md") -> Path:
    """Return the mission file path for a specialist class."""
    return class_dir(home, name) / filename


def class_policy(home: Path, name: str, filename: str = "policy.json") -> Path:
    """Return the policy file path for a specialist class."""
    return class_dir(home, name) / filename


def class_skills(home: Path, name: str) -> Path:
    """Return the skills folder for a specialist class."""
    return class_dir(home, name) / "skills"


def class_skill(home: Path, name: str, skill: str) -> Path:
    """Return a single skill folder inside a specialist class."""
    return class_skills(home, name) / _check_name(skill, "skill")


def class_interface_readme(home: Path, name: str) -> Path:
    """Return the interface README path for a specialist class."""
    return class_dir(home, name) / "interface" / "README.md"


def class_interface_sample(home: Path, name: str) -> Path:
    """Return the dry-run interface fixture directory for a specialist class."""
    return class_dir(home, name) / "interface" / "sample"


def class_check(home: Path, name: str, filename: Literal["check.py", "check"] = "check.py") -> Path:
    """Return the chosen check path without checking whether it exists."""
    return class_dir(home, name) / filename


def class_bin(home: Path, name: str) -> Path:
    """Return the optional tools directory for a specialist class."""
    return class_dir(home, name) / "bin"


def class_onboarding(home: Path, name: str) -> Path:
    """Return the class-level onboarding registry record path."""
    return class_dir(home, name) / "onboarding.json"


def home_specialists_dir(home: Path, ref: HomeRef) -> Path:
    """Return the specialists root for the owner or an initiative."""
    if ref.is_owner:
        return home / "owner" / "specialists"
    return home / "initiatives" / ref.initiative / "specialists"


def instance_dir(home: Path, ref: HomeRef, name: str) -> Path:
    """Return the state directory for a specialist instance."""
    return home_specialists_dir(home, ref) / _check_name(name, "specialist")


def instance_onboarding(home: Path, ref: HomeRef, name: str) -> Path:
    """Return the home-level onboarding registry record path."""
    return instance_dir(home, ref, name) / "onboarding.json"


def interface_dir(home: Path, ref: HomeRef, name: str) -> Path:
    """Return the interface directory for a specialist instance."""
    return instance_dir(home, ref, name) / "interface"


def interface_config(home: Path, ref: HomeRef, name: str) -> Path:
    """Return the interface.toml path for a specialist instance."""
    return interface_dir(home, ref, name) / "interface.toml"


def interface_skills(home: Path, ref: HomeRef, name: str) -> Path:
    """Return the custom skills directory in a specialist interface."""
    return interface_dir(home, ref, name) / "skills"


def interface_tools(home: Path, ref: HomeRef, name: str) -> Path:
    """Return the custom tools directory in a specialist interface."""
    return interface_dir(home, ref, name) / "tools"


def interface_docs(home: Path, ref: HomeRef, name: str) -> Path:
    """Return the custom docs directory in a specialist interface."""
    return interface_dir(home, ref, name) / "docs"


def memory_dir(home: Path, ref: HomeRef, name: str) -> Path:
    """Return the memory directory for a specialist instance."""
    return instance_dir(home, ref, name) / "memory"


def jobs_dir(home: Path, ref: HomeRef, name: str) -> Path:
    """Return the jobs directory for a specialist instance."""
    return instance_dir(home, ref, name) / "jobs"


def job_dir(home: Path, ref: HomeRef, name: str, job: str) -> Path:
    """Return the directory for a single specialist job."""
    return jobs_dir(home, ref, name) / _check_name(job, "job")


def job_brief(home: Path, ref: HomeRef, name: str, job: str) -> Path:
    """Return the brief.md path for a specialist job."""
    return job_dir(home, ref, name, job) / "brief.md"


def job_inputs(home: Path, ref: HomeRef, name: str, job: str) -> Path:
    """Return the inputs.toml path for a specialist job."""
    return job_dir(home, ref, name, job) / "inputs.toml"


def job_record(home: Path, ref: HomeRef, name: str, job: str) -> Path:
    """Return the job.json metadata path for a specialist job."""
    return job_dir(home, ref, name, job) / "job.json"


def job_output(home: Path, ref: HomeRef, name: str, job: str) -> Path:
    """Return the output.md pointer path for a specialist job."""
    return job_dir(home, ref, name, job) / "output.md"


def job_corrections(home: Path, ref: HomeRef, name: str, job: str) -> Path:
    """Return the corrections.md path for a specialist job."""
    return job_dir(home, ref, name, job) / "corrections.md"


def transcripts_dir(home: Path, ref: HomeRef, name: str) -> Path:
    """Return the transcripts directory for a specialist instance."""
    return instance_dir(home, ref, name) / "transcripts"


def job_transcripts(home: Path, ref: HomeRef, name: str, job: str) -> Path:
    """Return the archived transcripts directory for a specialist job."""
    return transcripts_dir(home, ref, name) / _check_name(job, "job")


def standing_record(home: Path, ref: HomeRef, name: str) -> Path:
    """Return the durable record of the standing tab expected to be live."""
    return instance_dir(home, ref, name) / "standing.json"


def initiative_refs(home: Path) -> tuple[HomeRef, ...]:
    """Find the named initiative homes in this portfolio."""
    return tuple(
        HomeRef.for_initiative(path.parent.name)
        for path in sorted((home / "initiatives").glob("*/initiative.toml"))
        if _NAME_RE.fullmatch(path.parent.name)
    )


def health_scope(home: Path) -> tuple[Path, HomeRef | None]:
    """Look up the portfolio and optional initiative of the selected watch home."""
    loaded = import_module("instance").load(home)
    if loaded.scope and loaded.parent is not None:
        return Path(loaded.parent), HomeRef.for_initiative(loaded.scope)
    return home, None
