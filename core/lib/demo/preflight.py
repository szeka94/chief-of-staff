"""Choose a demo envelope and refuse to use any part of a live home."""

from __future__ import annotations

import stat
from collections.abc import Sequence
from dataclasses import dataclass
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from shlex import quote
from typing import cast

import place

from .manifest import read_marker, read_record
from .model import MachineContext, Marker, derive_key

_PREFIXES = ("HC_", "HERDR_", "CLAUDE", "TMUX", "SSH_")
_STRIP = {"MANAGER_HOME", "COS_HUB_DIR"}
_TEMP = Path("/") / "tmp"
_MOD = Path("core/herdr/attention")
_GUARDED = ("hc", "herdr-app", "claude", "pi")


@dataclass(frozen=True)
class ResolvedDemo:
    """A checked envelope, its intended identity and its separated place."""

    marker: Marker
    place: place.Place
    owned: bool


def _absolute(value: str | Path, ctx: MachineContext) -> Path:
    return (ctx.cwd / value).resolve()


def resolve_dir(explicit: str | None, ctx: MachineContext) -> Path:
    """Use --dir, COS_DEMO_DIR, or the temp base outside the user's home."""
    if selected := explicit if explicit is not None else ctx.env.get("COS_DEMO_DIR"):
        return _absolute(selected, ctx)
    if explicit == "":
        raise ValueError("--dir needs a nonempty path")
    temp = _absolute(ctx.env.get("TMPDIR") or _TEMP, ctx)
    if temp.is_relative_to(ctx.user_home.resolve()):
        temp = _TEMP.resolve()
    return temp / f"cos-demo-{ctx.uid}"


def _clean(ctx: MachineContext) -> dict[str, str]:
    return {key: value for key, value in ctx.env.items() if key not in _STRIP and not key.startswith(_PREFIXES)}


def scrubbed_env(resolved: ResolvedDemo, ctx: MachineContext) -> dict[str, str]:
    """Give a child only the demo's session, Herdr home, hub and home paths."""
    demo_dir = resolved.marker.directory
    return {
        **_clean(ctx),
        **resolved.place.env(),
        "MANAGER_HOME": str(resolved.place.home),
        "COS_DEMO_DIR": str(demo_dir),
        "HOME": str(demo_dir / "os-home"),
    }


def _attention_homes(herdr: Path) -> set[Path]:
    homes = set()
    link = herdr / "mods" / "attention"
    if link.is_symlink():
        for target in (link.parent / link.readlink(), link.resolve()):
            if target.parts[-len(_MOD.parts) :] == _MOD.parts:
                homes.add(target.parents[len(_MOD.parts) - 1].resolve())
    pointer = herdr / "cos-home"
    if pointer.exists() or pointer.is_symlink():
        if not stat.S_ISREG(pointer.lstat().st_mode):
            raise ValueError(f"not a regular Attention home pointer: {pointer}")
        value = pointer.read_text(encoding="utf-8").removesuffix("\n")
        if not value.startswith("/") or any(char in value for char in "\r\n\0"):
            raise ValueError(f"invalid Attention home pointer: {pointer}")
        homes.add(Path(value).resolve())
    return homes


def _manager_homes(ctx: MachineContext) -> set[Path]:
    if not (value := ctx.env.get("MANAGER_HOME")):
        return set()
    home = _absolute(value, ctx)
    config = home / "manager.toml"
    if not config.is_file():
        return {home}
    data = cast(dict[str, object], import_module("flat_toml").loads(config.read_text(encoding="utf-8")))
    instance = data.get("instance")
    if isinstance(instance, dict) and instance.get("kind") == "initiative":
        parent = instance.get("parent")
        if not isinstance(parent, str) or not parent:
            raise ValueError(f"initiative home does not name its manager: {home}")
        return {home, _absolute(parent, ctx)}
    return {home}


def _primary_herdr(ctx: MachineContext) -> Path:
    return (ctx.user_home / ".config" / "herdr-app").resolve()


def _protect(ctx: MachineContext) -> tuple[set[Path], set[Path]]:
    herdr = {_primary_herdr(ctx)}
    if value := ctx.env.get("HERDR_APP_HOME"):
        herdr.add(_absolute(value, ctx))
    live = {ctx.root.resolve(), *_manager_homes(ctx)}
    for folder in herdr:
        live.update(_attention_homes(folder))
    return live, herdr


def _disjoint(target: Path, protected: set[Path]) -> None:
    for path in sorted(protected):
        if target.is_relative_to(path) or path.is_relative_to(target):
            raise ValueError(f"{target} overlaps a protected path: {path}")


def _check_envelope(demo_dir: Path, ctx: MachineContext) -> None:
    if demo_dir == demo_dir.parent:
        raise ValueError("the filesystem root is not a demo folder")
    _disjoint(demo_dir, {ctx.user_home.resolve(), ctx.root.resolve()})
    if not demo_dir.parent.is_dir():
        raise ValueError(f"demo parent must exist: {demo_dir.parent}")
    for parent in (demo_dir, *demo_dir.parents):
        for name in ("CLAUDE.md", ".claude/CLAUDE.md"):
            instructions = parent / name
            if instructions.exists() or instructions.is_symlink():
                raise ValueError(f"demo folder would inherit {instructions}")


def _read_identity(demo_dir: Path) -> Marker | None:
    if not demo_dir.exists():
        return None
    if not demo_dir.is_dir():
        raise ValueError(f"not a demo directory: {demo_dir}")
    marker = read_marker(demo_dir)
    if marker is None and any(demo_dir.iterdir()):
        raise ValueError(f"nonempty folder has no demo marker: {demo_dir}")
    if marker is not None and marker.directory != demo_dir:
        raise ValueError(f"demo marker belongs to another folder: {marker.directory}")
    return marker


def _demo_place(marker: Marker, ctx: MachineContext, *, owned: bool) -> place.Place:
    directory = marker.directory
    home = directory / "home"
    config = home / "manager.toml"
    if owned and (home.is_symlink() or not stat.S_ISREG(config.lstat().st_mode)):
        raise ValueError(f"demo place is not a local manager home: {home}")
    env = _clean(ctx)
    for name in ("XDG_RUNTIME_DIR", "XDG_STATE_HOME"):
        if env.get(name) and not Path(env[name]).is_absolute():
            raise ValueError(f"{name} must be absolute")
    actual = place.load(home, env=env, user_home=ctx.user_home)
    herdr = directory / ".herdr"
    session = f"cos-{marker.key}"
    if owned and (actual.key, actual.hc_session, actual.herdr_home) != (marker.key, session, herdr):
        raise ValueError("manager settings do not name the demo place")
    base = (
        actual.hub_dir.parent
        if env.get("XDG_RUNTIME_DIR") or env.get("XDG_STATE_HOME")
        else (directory / "os-home/.local/state")
    )
    hub = base.resolve() / f"cos-hub-{marker.key}"
    return place.Place(home, marker.key, session, herdr, hub, f"@{marker.key}")


def check_target(demo_dir: Path, ctx: MachineContext, *, must_exist: bool = False) -> ResolvedDemo:
    """Check an envelope and its place before any demo operation may write."""
    demo_dir = _absolute(demo_dir, ctx)
    _check_envelope(demo_dir, ctx)
    live, herdr = _protect(ctx)
    _disjoint(demo_dir, live | herdr)
    found = _read_identity(demo_dir)
    if must_exist and found is None:
        raise ValueError(f"demo is not initialized: {demo_dir}")
    marker = found or Marker(demo_dir, derive_key(demo_dir))
    selected = _demo_place(marker, ctx, owned=found is not None)
    _disjoint(selected.herdr_home.resolve(), live | herdr)
    if selected.herdr_home.is_symlink():
        raise ValueError("demo Herdr home must not follow a link")
    primary_hub = place.load(ctx.root, env=_clean(ctx), user_home=ctx.user_home).hub_dir.with_name("cos-hub").resolve()
    if value := ctx.env.get("COS_HUB_DIR"):
        live.add(_absolute(value, ctx))
    _disjoint(demo_dir, {primary_hub})
    _disjoint(selected.hub_dir, live | herdr | {primary_hub, selected.herdr_home, selected.home})
    return ResolvedDemo(marker, selected, found is not None)


def install_path_guard(guard_dir: Path, *, skip: Sequence[str] = ()) -> str:
    """Make accidental executable launches leave a marker and fail closed."""
    guard_dir.mkdir(mode=0o700)
    for name in _GUARDED:
        if name not in skip:
            path = guard_dir / name
            path.write_text(f"#!/bin/sh\n: > {quote(str(guard_dir / (name + '.called')))}\nexit 97\n", encoding="utf-8")
            path.chmod(0o700)
    return str(guard_dir)


def guard_leaks(guard_dir: Path) -> list[str]:
    """List the executables reached through the guard instead of the driver."""
    return sorted(path.stem for path in guard_dir.glob("*.called"))


def check_stop_allowed(resolved: ResolvedDemo) -> bool:
    """Prove the session before stopping; a missing lease authorizes no Herdr calls."""
    marker, selected = resolved.marker, resolved.place
    if not resolved.owned or (selected.key, selected.hc_session, selected.herdr_home) != (
        marker.key,
        f"cos-{marker.key}",
        marker.directory / ".herdr",
    ):
        raise ValueError("refusing to stop a non-demo session")
    try:
        lease = read_record(marker.directory / "window.json")
    except FileNotFoundError:
        return False
    if type(lease.get("version")) is not int or lease != window_lease(resolved):
        raise ValueError("window lease does not name the demo place")
    return True


def window_lease(resolved: ResolvedDemo) -> dict[str, object]:
    """Return the versioned local lease for this demo window and session."""
    return {
        "version": 1,
        "key": resolved.marker.key,
        "hc_session": resolved.place.hc_session,
        "herdr_home": str(resolved.place.herdr_home),
    }


def fingerprint_tree(folder: Path) -> dict[str, str]:
    """Fingerprint file contents, modes, identities and links without following links."""
    found = {}
    for path in (folder, *sorted(folder.rglob("*"))):
        info = path.lstat()
        if path.is_symlink():
            content = str(path.readlink())
        elif path.is_file():
            content = sha256(path.read_bytes()).hexdigest()
        else:
            content = ""
        found[str(path.relative_to(folder))] = f"{info.st_mode}:{info.st_ino}:{info.st_mtime_ns}:{content}"
    return found
