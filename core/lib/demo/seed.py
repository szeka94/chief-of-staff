"""Render the checked-in seed and link its homes to shared framework code."""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from shutil import rmtree


@dataclass(frozen=True)
class SeedPaths:
    """The framework root and the empty envelope receiving a copy of the seed."""

    root: Path
    demo_dir: Path


def _tokens(paths: SeedPaths, key: str) -> dict[str, str]:
    return {
        "__DEMO_DIR__": str(paths.demo_dir),
        "__DEMO_HOME__": str(paths.demo_dir / "home"),
        "__DEMO_KEY__": key,
        "__ROOT_DIR__": str(paths.root),
    }


def _render(path: Path, pattern: re.Pattern[str], tokens: dict[str, str]) -> str:
    if path.suffix in (".toml", ".json"):
        tokens = {name: json.dumps(value, ensure_ascii=False)[1:-1] for name, value in tokens.items()}
    return pattern.sub(lambda match: tokens[match.group()], path.read_text(encoding="utf-8"))


def _copy(source: Path, target: Path, tokens: dict[str, str]) -> None:
    pattern = re.compile("|".join(tokens))
    for path in sorted(source.rglob("*")):
        dest = target / path.relative_to(source)
        if path.is_dir():
            dest.mkdir()
            continue
        with dest.open("x", encoding="utf-8") as stream:
            stream.write(_render(path, pattern, tokens))


def _link_home(home: Path, root: Path) -> None:
    for name in ("core", "docs"):
        (home / name).symlink_to(root / name, target_is_directory=True)
    (home / ".claude" / "skills").symlink_to(root / ".claude" / "skills", target_is_directory=True)


def materialize(paths: SeedPaths, key: str) -> None:
    """Copy the seed, expand its path tokens and wire the homes to ROOT."""
    _materialize_homes(paths, key)
    (paths.demo_dir / "os-home").mkdir(mode=0o700)
    # Herdr starts tabs in an interactive shell; without an rc file zsh stops on its first-run menu.
    (paths.demo_dir / "os-home" / ".zshrc").write_text("# chief-of-staff demo\n", encoding="utf-8")
    launchers = paths.demo_dir / "bin"
    launchers.mkdir()
    (launchers / "claude").symlink_to(paths.root / "core/demo/bin/claude")


def _materialize_homes(paths: SeedPaths, key: str) -> None:
    _copy(paths.root / "core" / "demo" / "seed", paths.demo_dir, _tokens(paths, key))
    home = paths.demo_dir / "home"
    _link_home(home, paths.root)
    _seed_bus(paths.root, home)
    (home / ".claude" / "agents").symlink_to(paths.root / ".claude" / "agents", target_is_directory=True)
    for config in sorted((home / "initiatives").glob("*/manager.toml")):
        initiative = config.parent
        _link_home(initiative, paths.root)
        agents = initiative / ".claude" / "agents"
        agents.mkdir()
        (agents / "initiative-manager.md").symlink_to("../../mission.md")


def _seed_bus(root: Path, home: Path) -> None:
    approvals = root / "core/demo/bus-approvals.json"
    if not approvals.is_file():
        return
    folder = home / ".signals/bus"
    folder.mkdir(parents=True)
    (folder / "approved.json").write_bytes(approvals.read_bytes())
    # Empty local overrides keep the demo on its scripted sources, not the bundled watchers.
    bundled = {program.name for program in (root / "core/sources").glob("*.py")}
    manager_only = {program.name for program in (root / "core/bus-sources").glob("*.py")}
    for target in [home, *(config.parent for config in (home / "initiatives").glob("*/manager.toml"))]:
        sources = target / "sources"
        sources.mkdir(exist_ok=True)
        for name in bundled | (manager_only if target == home else set()):
            path = sources / name
            if not path.exists():
                path.touch(exist_ok=False)


def init_shop(paths: SeedPaths, env: Mapping[str, str]) -> None:
    """Create the local shop repository without reading user git settings or templates."""
    shop = paths.demo_dir / "work" / "shop"
    clean = {key: value for key, value in env.items() if not key.startswith("GIT_") and key != "XDG_CONFIG_HOME"}
    clean["GIT_CONFIG_NOSYSTEM"] = "1"
    clean["GIT_CONFIG_GLOBAL"] = str(paths.demo_dir / "os-home" / ".gitconfig")
    for args in (["init", "--quiet", "--template="], ["config", "--local", "user.email", "ann@example.invalid"]):
        subprocess.run(["git", *args], cwd=shop, env=clean, check=True, capture_output=True, text=True)


def reset_state(paths: SeedPaths, key: str, env: Mapping[str, str]) -> None:
    """Restore the seed, retaining the envelope's window, links to launchers and ownership."""
    directory = paths.demo_dir
    for name in ("home", "work", "feed", "cues", "log", "sessions", "tour.json"):
        target = directory / name
        if not target.is_symlink() and target.is_dir():
            rmtree(target)
        else:
            target.unlink(missing_ok=True)
    _materialize_homes(paths, key)
    init_shop(paths, env)
