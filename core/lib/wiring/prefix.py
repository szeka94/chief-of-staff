"""Name the destinations of machine wiring."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from paths import config_home


@dataclass(frozen=True)
class Prefix:
    """Every machine destination, either in a user home or under one folder."""

    bin: Path
    config: Path
    herdr: Path
    units: Path
    apps: Path
    system: str

    @classmethod
    def real(cls, env: Mapping[str, str], user_home: Path, system: str) -> Prefix:
        """Name the user-level command, settings, Herdr, unit and launcher folders."""
        local = user_home / ".local"
        config = config_home(env, user_home)
        units, apps = _platform_dirs(user_home, config, system)
        return cls(
            local / "bin",
            config / "chief-of-staff",
            Path(env.get("HERDR_APP_HOME") or user_home / ".config/herdr-app"),
            units,
            apps,
            system,
        )

    @classmethod
    def under(cls, folder: Path, system: str) -> Prefix:
        """Rebase all destinations without inheriting machine settings."""
        return cls.real({}, folder, system)


def _platform_dirs(user: Path, config: Path, system: str) -> tuple[Path, Path]:
    if system == "Darwin":
        return user / "Library/LaunchAgents", user / "Applications"
    if system == "Linux":
        return config / "systemd/user", user / ".local/share/applications"
    raise ValueError(f"machine wiring is not available on {system}")
