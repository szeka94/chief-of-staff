"""Keep every test away from the owner's live setup.

The code finds the owner's Herdr home, state, hub spool and manager home from the environment,
with defaults under the user's home. A test that starts a manager part, builds views or writes a
hub message would otherwise write into the live ones: a run once blanked the owner's views file
and took the Chat | Terminal switch out of every space. So before any test module is imported,
the environment points each of them at a temporary folder, and an audit hook refuses any write
the test process still makes under the real ones. Subprocesses inherit the environment.

pytest runs isolate() from here. `unittest discover` has no such hook: test__isolation.py runs it
when imported, and its name sorts it before every other test module, so it is imported first.
"""

from __future__ import annotations

import atexit
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

# What an agent's session exports and a test must not inherit: the session's own terminal, hub
# and manager home, its Claude Code session and cos settings (what `env -i` used to drop by hand).
# Keep the explicit snapshot and offline Pi adapter test options.
_SESSION = re.compile(
    r"^(MANAGER_HOME|CLAUDE.*|COS_(?!GOLDEN_WRITE$|TEST_PI_ADAPTER$).*|HC_SESSION|HC_TERMINAL.*|HC_SCOPE.*|HC_RUNTIME.*|HERDR_.*)$"
)

_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
_MUTATING = {
    "os.remove",
    "os.rmdir",
    "os.mkdir",
    "os.rename",
    "os.symlink",
    "os.link",
    "os.truncate",
    "os.chmod",
    "os.utime",
    "shutil.rmtree",
    "shutil.move",
    "shutil.copyfile",
}

PROTECTED: list[Path] = []
_SANDBOX: list[Path] = []  # the one temporary folder, once isolate() has made it


def real_roots(env: dict[str, str], user_home: Path) -> list[Path]:
    """The owner's live places: the defaults under the user's home, and the ones this environment names.

    The defaults count even when a variable points elsewhere: a test that unsets it falls back to them.
    """
    default_state = user_home / ".local" / "state"
    state = Path(env.get("XDG_STATE_HOME") or default_state)
    runtime = Path(env.get("XDG_RUNTIME_DIR") or state)
    roots = [user_home / ".config" / "herdr-app", default_state, state, runtime / "cos-hub"]
    roots += [user_home / ".claude.json", user_home / ".claude"]  # Claude Code's trust records, transcripts
    roots += [Path(env[key]) for key in ("HERDR_APP_HOME", "COS_HUB_DIR", "MANAGER_HOME", "CLAUDE_CONFIG_DIR")
              if env.get(key)]
    unique: list[Path] = []
    for root in (Path(os.path.abspath(r)) for r in roots):
        if root not in unique:
            unique.append(root)
    return unique


def protected(path: object) -> Path | None:
    """The live root a path falls under, or None."""
    if not isinstance(path, (str, bytes, os.PathLike)):
        return None
    try:
        target = Path(os.path.abspath(os.fsdecode(path)))
    except (TypeError, ValueError):
        return None
    if _SANDBOX and target.is_relative_to(_SANDBOX[0]):
        return None
    for root in PROTECTED:
        # runtime/cos-hub also covers a keyed home's runtime/cos-hub-<key>
        if target.is_relative_to(root):
            return root
        if (
            root.name == "cos-hub"
            and target.is_relative_to(root.parent)
            and target != root.parent
            and target.relative_to(root.parent).parts[0].startswith("cos-hub-")
        ):
            return root
    return None


def _writes(event: str, args: tuple[object, ...]) -> list[object]:
    if event == "open":
        path, mode, flags = [*args, None, None, None][:3]
        if isinstance(mode, str) and any(c in mode for c in "wax+"):
            return [path]
        if isinstance(flags, int) and flags & _WRITE_FLAGS:
            return [path]
        return []
    if event in _MUTATING:
        return [a for a in args[:2] if isinstance(a, (str, bytes, os.PathLike))]
    return []


def _guard(event: str, args: tuple[object, ...]) -> None:
    if not PROTECTED or not (event == "open" or event in _MUTATING):
        return
    for path in _writes(event, args):
        root = protected(path)
        if root is not None:
            raise PermissionError(f"a test wrote to the owner's live {root} ({event} {path!r})")


def isolate() -> Path:
    """Point the owner's places at a temporary folder and guard the real ones; returns the folder."""
    if _SANDBOX:
        return _SANDBOX[0]
    PROTECTED.extend(real_roots(dict(os.environ), Path.home()))
    sandbox = Path(tempfile.mkdtemp(prefix="cos-tests-")).resolve()
    _SANDBOX.append(sandbox)
    for key in [k for k in os.environ if _SESSION.match(k)]:
        del os.environ[key]
    for key, sub in (("HERDR_APP_HOME", "herdr-app"), ("XDG_STATE_HOME", "state"), ("XDG_RUNTIME_DIR", "run"),
                     ("CLAUDE_CONFIG_DIR", "claude"), ("XDG_CONFIG_HOME", "config")):
        (sandbox / sub).mkdir()
        os.environ[key] = str(sandbox / sub)
    os.environ["SHELL"] = "/bin/false"  # login_path.py asks it for a PATH: never run the owner's shell files
    sys.addaudithook(_guard)
    atexit.register(shutil.rmtree, sandbox, ignore_errors=True)
    return sandbox


def pytest_configure(config: object) -> None:
    isolate()
