"""Own the second Herdr window and its scripted tabs, never the primary core."""

from __future__ import annotations

import fcntl
import json
import os
import socket as sock
from importlib import import_module
from pathlib import Path
from shutil import rmtree, which
from typing import cast
from xml.sax.saxutils import escape

from .manifest import forget_absent, load_manifest, record_made, reserve_outside, verify_outside, write_json
from .model import object_data, string
from .preflight import ResolvedDemo, check_stop_allowed, window_lease
from .seed import SeedPaths, reset_state
from .window_proc import Window, WindowDeps, objects

MANAGER_SPACE = "👑 manager"
TOUR_TAB = "tour"


def outside_paths(window: Window) -> dict[str, Path]:
    """Name only the hub and session-scoped Herdr paths this demo can own."""
    selected = window.resolved.place
    state = Path(window.env.get("XDG_STATE_HOME") or Path(window.env["HOME"]) / ".local/state")
    paths = {"hub": selected.hub_dir, "hc_state": state / "herdr-core" / selected.hc_session}
    if runtime := window.env.get("XDG_RUNTIME_DIR"):
        paths["hc_sock"] = Path(runtime) / "herdr-core" / f"{selected.hc_session}.sock"
    return {kind: path for kind, path in paths.items() if not path.is_relative_to(window.directory)}


def _check_paths(window: Window) -> set[Path]:
    paths = outside_paths(window)
    owned = verify_outside(load_manifest(window.directory), paths)
    place = window.resolved.place
    candidates = (
        *paths.values(),
        place.hub_dir,
        place.herdr_home,
        place.home / "attention",
        window.directory / "bin",
        Path(window.env["XDG_CONFIG_HOME"]),
        Path(window.env["XDG_DATA_HOME"]),
        place.herdr_home / "herdr-app.sock",
    )
    if any(path.resolve() != path for path in candidates):
        raise ValueError("demo place must not follow a link")
    for path in paths.values():
        if path.exists() and path not in owned:
            raise ValueError(f"demo place path is not in its manifest: {path}")
    return owned


def _closed(window: Window) -> bool:
    socket = window.resolved.place.herdr_home / "herdr-app.sock"
    return not socket.exists() and not socket.is_symlink()


def _clear_stale(window: Window) -> None:
    """Remove the socket a window the owner closed left behind; only nobody listening on it proves that."""
    herdr = window.resolved.place.herdr_home
    socket = herdr / "herdr-app.sock"
    if herdr.resolve() != herdr or socket.is_symlink() or not socket.is_socket():
        return
    if _stale(socket):
        socket.unlink()


def _stale(path: Path) -> bool:
    with sock.socket(sock.AF_UNIX, sock.SOCK_STREAM) as probe:
        try:
            probe.connect(str(path))
        except ConnectionRefusedError:
            return True
        except OSError:
            return False
    return False


def _require_closed(window: Window, owned: set[Path]) -> None:
    if not _closed(window) or outside_paths(window).get("hc_sock") in owned:
        raise ValueError("window or core exists without its demo lease")


def _running(window: Window, *, leased: bool) -> bool:
    if window.status():
        return True
    if leased:  # only a verified lease makes the socket ours to clear
        _clear_stale(window)
    if not _closed(window):
        raise ValueError("demo window socket exists but the window did not answer")
    return False


def _core(window: Window, owned: set[Path]) -> None:
    paths = {kind: path for kind, path in outside_paths(window).items() if path not in owned}
    for kind, path in paths.items():
        forget_absent(window.directory, kind, path)
        reserve_outside(window.directory, kind, path)
    try:
        window.resolved.place.hub_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        window.call("hc", "server", "status")
    finally:
        for kind, path in paths.items():
            if path.exists():
                record_made(window.directory, kind, path)


def _fonts(window: Window) -> None:
    """Let the window read the owner's own fonts; its XDG folders are the demo's."""
    folder = window.directory / "os-home/.config/fontconfig"
    for path in (folder.parent.parent, folder.parent, folder, folder / "fonts.conf"):
        if path.is_symlink():
            raise ValueError(f"demo font config must not follow a link: {path.name}")
    folder.mkdir(parents=True, exist_ok=True)
    user = window.deps.ctx.user_home
    dirs = "".join(f"<dir>{escape(str(path))}</dir>" for path in (user / ".local/share/fonts", user / ".fonts"))
    (folder / "fonts.conf").write_text(f"<?xml version=\"1.0\"?>\n<fontconfig>{dirs}</fontconfig>\n", encoding="utf-8")


def _herdr_on_path(window: Window) -> None:
    """The stand-ins run with the demo PATH; give its bin the window's own herdr-app and hc."""
    folder = window.directory / "bin"
    if folder.resolve() != folder:
        raise ValueError("demo bin must not follow a link")
    for name in ("herdr-app", "hc"):
        link = folder / name
        found = which(name, path=window.deps.ctx.env.get("PATH"))
        if found is None:
            raise ValueError(f"{name} is not on PATH")
        target = Path(found).resolve(strict=True)
        runnable = target.is_absolute() and target.is_file() and os.access(target, os.X_OK)
        if not runnable or target.is_relative_to(window.directory):
            raise ValueError(f"{name} must resolve to an executable outside the demo: {target}")
        if link.is_symlink() and link.readlink() == target:
            continue
        if link.exists() or link.is_symlink():
            raise ValueError(f"demo bin/{name} exists and is not the demo's link; remove it or the demo")
        link.symlink_to(target)


def _layout(window: Window) -> None:
    target = window.resolved.place.herdr_home
    source = window.deps.ctx.root / "core/demo/herdr"
    for folder in (target, target / "layouts", target / "mods"):
        if folder.resolve() != folder:
            raise ValueError(f"demo Herdr folder must not follow a link: {folder}")
        folder.mkdir(exist_ok=True)
    for name in ("cos-panel-token", "layouts/attention.json", "layouts/.attention.json.tmp"):
        if (target / name).is_symlink():
            raise ValueError(f"demo Attention file must not follow a link: {name}")
    for name in ("settings.json", "programs.json", "layouts/main.json"):
        data = object_data(json.loads((source / name).read_text(encoding="utf-8")))
        write_json(target / name, data)
    _fonts(window)
    _herdr_on_path(window)
    # The chat preview is scripted and opens only from the tour's button; its icons need this name.
    mods = {"tour": source / "tour", "chat-preview": window.deps.ctx.root / "core/herdr/chat-preview"}
    for name, mod in mods.items():
        link = target / "mods" / name
        if not link.is_symlink() or link.readlink() != mod:
            link.symlink_to(mod, target_is_directory=True)
    window.script("attention.py", "install-mod")  # F5 writes cos-home and the panel token.


def _exec_arg(value: str) -> str:
    escaped = "".join(f"\\{char}" if char in '\\"`$' else char for char in value)
    return '"' + escaped.replace("%", "%%").replace("\\", "\\\\") + '"'


def _desktop(window: Window) -> None:
    template = window.deps.ctx.root / "core/launchers/linux/chief-of-staff-demo.desktop"
    command = _exec_arg(str(window.deps.ctx.root / "bin/demo"))
    desktop = template.read_text(encoding="utf-8").replace("{{root}}/bin/demo", command)
    target = window.directory / "chief-of-staff-demo.desktop"
    if target.is_symlink():
        raise ValueError("demo desktop entry must not follow a link")
    target.write_text(desktop.replace("{{demo}}", _exec_arg(str(window.directory))), encoding="utf-8")


def tabs(space: dict[str, object]) -> list[dict[str, object]]:
    """Read the tabs of a known space."""
    return objects(space.get("tabs", []))


def manager_space(window: Window) -> dict[str, object]:
    """Find the demo manager space in the demo's own window document."""
    return next((space for space in window.spaces() if space.get("name") == MANAGER_SPACE), {})


def close_tab(window: Window, tab: dict[str, object]) -> None:
    """Close exactly the tab named by the window's assigned id."""
    identity = string(tab.get("id"))
    if not identity:
        raise ValueError("cannot close a tab without an id")
    window.do("tab.close", id=identity, confirmed=True)


def _manager(window: Window, space: dict[str, object]) -> None:
    selected = window.resolved.place
    args = cast(list[str], import_module("hub").claude_args(selected.home, at=selected))
    # Herdr gives a tab its login environment, not the window's: name the demo folder explicitly.
    place_env = {**selected.env(), "MANAGER_HOME": str(selected.home), "COS_DEMO_DIR": str(window.directory)}
    argv = ["env", *(f"{key}={value}" for key, value in place_env.items()), str(window.directory / "bin/claude"), *args]
    folder = str(selected.home)
    if not space:
        window.do("space.new", name=MANAGER_SPACE, folder=folder, tab="manager", argv=argv, task="Start the tour.")
    elif not any(tab.get("name") == "manager" for tab in tabs(space)):
        window.do(
            "tab.new", space=string(space["id"]), name="manager", folder=folder, argv=argv, task="Start the tour."
        )


def _tour_tab(window: Window, space: dict[str, object]) -> None:
    if any(tab.get("name") == TOUR_TAB for tab in tabs(space)):
        return
    # The button re-enters preflight as an outer caller, not as a session in this core.
    args = [
        "env",
        "-u",
        "MANAGER_HOME",
        "-u",
        "HERDR_APP_HOME",
        "-u",
        "COS_HUB_DIR",
        f"HOME={window.deps.ctx.user_home}",
        str(window.deps.ctx.root / "bin/demo"),
        "--dir",
        str(window.directory),
    ]
    window.do("tab.new", space=string(space["id"]), name=TOUR_TAB, mod="tour", props={"argv": args})


def open_bus(window: Window, space: dict[str, object]) -> None:
    """Open the foreground bus only for a demo that opted into the bus engine."""
    home = window.resolved.place.home
    settings = import_module("flat_toml").loads((home / "manager.toml").read_text(encoding="utf-8"))
    if settings.get("signals", {}).get("engine") != "bus" or any(tab.get("name") == "bus" for tab in tabs(space)):
        return
    script = window.deps.ctx.root / "core/bin/cos-bus.py"
    if not script.is_file():
        raise ValueError("the signals bus is not available in this build")
    argv = ["python3", str(script), "run", "--home", str(home)]
    window.do("tab.new", name="bus", space=string(space["id"]), folder=str(home), argv=argv)


def _start_tabs(window: Window) -> None:
    standin = window.directory / "bin/claude"
    if standin.resolve(strict=True) != window.deps.ctx.root / "core/demo/bin/claude":
        raise ValueError("the demo launcher must be the scripted stand-in")
    _manager(window, manager_space(window))
    space = manager_space(window)
    _tour_tab(window, space)
    open_bus(window, space)
    # Like the headless tour, start only initiative managers: acme has none and stays stopped.
    for name in ("shop", "blog"):
        window.deps.out.write(window.script("cos.py", "run", name, "manager"))


def up(resolved: ResolvedDemo, deps: WindowDeps) -> int:
    """Start the demo core, detached window, Attention, and scripted tabs."""
    leased = check_stop_allowed(resolved)
    window = Window(resolved, deps)
    owned = _check_paths(window)
    if not leased:
        _require_closed(window, owned)
    _layout(window)
    _desktop(window)
    write_json(window.directory / "window.json", window_lease(resolved))
    _core(window, owned)
    if not _running(window, leased=leased):
        window.call("herdr-app", detach=True)
        window.wait(window.status, "demo window did not open")
    window.script("attention.py", "install-layout", "--switch")
    _start_tabs(window)
    return 0


def _close_tabs(window: Window, *, keep_tour: bool = False) -> None:
    for space in window.spaces():
        for tab in tabs(space):
            if not (keep_tour and space.get("name") == MANAGER_SPACE and tab.get("name") == TOUR_TAB):
                close_tab(window, tab)


def down(resolved: ResolvedDemo, deps: WindowDeps) -> int:
    """Stop only the leased demo, retaining its home for the next tour."""
    leased = check_stop_allowed(resolved)
    window = Window(resolved, deps)
    owned = _check_paths(window)
    if not leased:
        _require_closed(window, owned)
        return 0
    if _running(window, leased=True):
        _close_tabs(window)
        window.do("window.close")
        window.wait(lambda: _closed(window), "the demo window did not close")
    window.call("hc", "server", "stop")
    (window.directory / "window.json").unlink()
    return 0


def wait_for_bus(window: Window) -> None:
    """Wait until the foreground bus no longer owns its service lock."""
    lock = window.resolved.place.home / ".signals/bus/service.lock"
    window.wait(lambda: _bus_unlocked(lock), "demo bus did not release its service lock")


def _bus_unlocked(path: Path) -> bool:
    if path.resolve() != path:
        raise ValueError("demo service lock must not follow a link")
    try:
        with path.open("rb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    except FileNotFoundError:
        return True
    return True


def _quiet(window: Window) -> bool:
    response = window.call("hc", "ls", "--json", "--label", "cos=1").stdout
    return not any(
        row.get("state", "live") == "live" for row in objects(object_data(json.loads(response))["terminals"])
    )


def _empty_hub(window: Window) -> None:
    hub = window.resolved.place.hub_dir
    if hub.is_dir():
        for path in hub.iterdir():
            if not path.is_symlink() and path.is_dir():
                rmtree(path)
            else:
                path.unlink()


def reset(resolved: ResolvedDemo, deps: WindowDeps) -> int:
    """Rewind only the demo, keeping an open window and its tour tab."""
    leased = check_stop_allowed(resolved)
    window = Window(resolved, deps)
    owned = _check_paths(window)
    opened = leased and _running(window, leased=True)
    if opened:
        _close_tabs(window, keep_tour=True)
        window.wait(lambda: _quiet(window), "demo agents did not stop")
        wait_for_bus(window)
    elif leased:
        down(resolved, deps)
    else:
        _require_closed(window, owned)
    _empty_hub(window)
    reset_state(SeedPaths(deps.ctx.root, window.directory), resolved.marker.key, window.env)
    if opened:
        _start_tabs(window)
    return 0


def window_status(resolved: ResolvedDemo, deps: WindowDeps) -> None:
    """Show live initiative status only when the demo window is running."""
    if check_stop_allowed(resolved):
        window = Window(resolved, deps)
        _check_paths(window)
        if _running(window, leased=True):
            deps.out.write(window.script("cos.py", "status"))


def active_window(resolved: ResolvedDemo, deps: WindowDeps) -> Window:
    """Get the leased, responsive demo window for a tour command."""
    window = Window(resolved, deps)
    if not check_stop_allowed(resolved):
        raise ValueError("run demo up before playing the tour")
    _check_paths(window)
    if not _running(window, leased=True):
        raise ValueError("run demo up before playing the tour")
    return window
