"""Name the machine resources belonging to a manager home."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from importlib import import_module
from pathlib import Path
from typing import NamedTuple, cast

_KEY = re.compile(r"[A-Za-z0-9-]{1,16}")


class Place(NamedTuple):
    """One manager home's machine resources; its initiatives use the same place."""

    home: Path
    key: str
    hc_session: str
    herdr_home: Path
    hub_dir: Path
    unit_suffix: str
    hub_override: bool = False

    @property
    def primary(self) -> bool:
        """Whether the home uses the existing machine setup."""
        return not self.key

    def env(self) -> dict[str, str]:
        """The place values to export without changing a primary home's default env."""
        if self.primary:
            return {"COS_HUB_DIR": str(self.hub_dir)} if self.hub_override else {}
        return {
            "HC_SESSION": self.hc_session,
            "HERDR_APP_HOME": str(self.herdr_home),
            "COS_HUB_DIR": str(self.hub_dir),
        }

    def terminal(self, terminal: str, env: Mapping[str, str]) -> str:
        """A caller's terminal id only when it can belong to this core."""
        return terminal if self.hc_session == _session(env) else ""

    def argv(self, argv: list[str], home: Path) -> list[str]:
        """Give a new tab its place even when Herdr starts it from another environment."""
        values = self.env()
        if not self.primary:
            values["MANAGER_HOME"] = str(home)
        if not values:
            return argv
        end = 0
        if argv[:1] == ["env"]:
            end = 1
            while end < len(argv) and re.match(r"[A-Za-z_][A-Za-z0-9_]*=", argv[end]):
                end += 1
        return ["env", *argv[1:end], *(f"{key}={value}" for key, value in values.items()), *argv[end:]]


def _state(env: Mapping[str, str], user_home: Path) -> Path:
    return Path(env.get("XDG_STATE_HOME") or user_home / ".local" / "state")


def _runtime(env: Mapping[str, str], user_home: Path) -> Path:
    return Path(env.get("XDG_RUNTIME_DIR") or _state(env, user_home))


def _session(env: Mapping[str, str]) -> str:
    return env.get("HC_SESSION") or "default"


def keyed_env(env: Mapping[str, str]) -> bool:
    """Whether the caller is carrying a keyed place's exported core and hub folder."""
    key = _session(env).removeprefix("cos-")
    return _session(env) == f"cos-{key}" and Path(env.get("COS_HUB_DIR", "")).name == f"cos-hub-{key}"


def _override(env: Mapping[str, str]) -> str:
    value = env.get("COS_HUB_DIR", "")
    if value and not Path(value).is_absolute():
        raise ValueError("COS_HUB_DIR must be an absolute path")
    return value


def ambient_hub() -> Path:
    """The spool used by helpers without a place, including children of a keyed home."""
    return Path(_override(os.environ) or _runtime(os.environ, Path.home()) / "cos-hub")


def current(home: Path) -> Place:
    """Resolve a place using the current user's machine defaults."""
    return load(home, env=os.environ, user_home=Path.home())


def load(home: Path, *, env: Mapping[str, str], user_home: Path) -> Place:
    """Read the home's place, rejecting invalid [machine] settings."""
    path = home / "manager.toml"
    try:
        text = path.read_text(encoding="utf-8")
        data = cast(dict[str, object], import_module("flat_toml").loads(text))
    except FileNotFoundError:
        data = {}
    default_herdr = user_home / ".config" / "herdr-app"
    if "machine" not in data:
        return _primary(home, env, user_home, default_herdr)
    try:
        key, herdr = _machine(data["machine"], home, _state(env, user_home), default_herdr)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{path}: {exc}") from None
    return Place(home, key, f"cos-{key}", herdr, _runtime(env, user_home) / f"cos-hub-{key}", f"@{key}")


def _primary(home: Path, env: Mapping[str, str], user_home: Path, default_herdr: Path) -> Place:
    primary_env = {} if keyed_env(env) else env
    override = _override(primary_env)
    return Place(
        home,
        "",
        _session(primary_env),
        Path(primary_env.get("HERDR_APP_HOME") or default_herdr),
        Path(override or _runtime(env, user_home) / "cos-hub"),
        "",
        bool(override),
    )


def _machine(section: object, home: Path, state: Path, default_herdr: Path) -> tuple[str, Path]:
    if not isinstance(section, dict):
        raise TypeError("[machine] must be a section")
    unknown = sorted(section.keys() - {"key", "herdr_home"})
    if unknown:
        raise ValueError(f"[machine] unknown setting: {', '.join(unknown)}")
    key = section.get("key")
    if not isinstance(key, str) or not _KEY.fullmatch(key):
        raise ValueError("[machine] key needs 1 to 16 letters, digits or hyphens")
    value = section.get("herdr_home", str(state / "cos" / key / "herdr-app"))
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise ValueError("[machine] herdr_home needs a nonempty path")
    herdr = (home / value if "herdr_home" in section else Path(value)).resolve()
    if herdr == default_herdr.resolve():
        raise ValueError("[machine] herdr_home must not be the primary Herdr home")
    return key, herdr


def session_from_proc(terminal: str, proc: Path, home: Path, place: Place) -> tuple[str, str]:
    """Find the conversation of a terminal's older hub in the given process tree."""
    if not proc.is_dir():
        return "", f"this system has no {proc} to find it in"
    found = {
        session for pid in proc.iterdir() if pid.name.isdigit() if (session := _from_pid(pid, terminal, home, place))
    }
    if len(found) == 1:
        return found.pop(), ""
    if found:
        return "", f"its terminal's cos-mcp processes name {len(found)} sessions ({', '.join(sorted(found))})"
    return "", f"no cos-mcp process of terminal {terminal} has a CLAUDE_CODE_SESSION_ID"


def _from_pid(pid: Path, terminal: str, home: Path, place: Place) -> str:
    try:
        args = os.fsdecode((pid / "cmdline").read_bytes()).rstrip("\0").split("\0")
        script = next((index for index, arg in enumerate(args) if Path(arg).name == "cos-mcp.py"), None)
        if script is None:
            return ""
        entries = os.fsdecode((pid / "environ").read_bytes()).split("\0")
    except OSError:
        return ""  # gone, or not ours to read
    env = dict(entry.split("=", 1) for entry in entries if "=" in entry)
    if env.get("HC_TERMINAL_ID") != terminal:
        return ""
    if not _matches_hub(args[script + 1 :], env, home, place):
        return ""
    return env.get("CLAUDE_CODE_SESSION_ID", "")


def _matches_hub(args: list[str], env: Mapping[str, str], home: Path, place: Place) -> bool:
    if place.primary:
        # Old hubs may not have named their home or exported a core session.
        return not env.get("HC_SESSION") or place.hc_session == env["HC_SESSION"]
    return place.hc_session == env.get("HC_SESSION") and _hub_home(args) == str(home)


def _hub_home(args: list[str]) -> str:
    selected = ""
    for index, arg in enumerate(args):
        if arg == "--home" and index + 1 < len(args):
            selected = args[index + 1]
        elif arg.startswith("--home="):
            selected = arg.partition("=")[2]
    return selected
