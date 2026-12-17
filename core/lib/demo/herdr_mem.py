"""An in-memory Herdr window with synchronous tab lifecycle hooks."""

from __future__ import annotations

import re
from collections.abc import Callable
from copy import deepcopy
from importlib import import_module
from pathlib import Path
from typing import Any, Protocol, cast

from launch_args import CHANNELS

from .model import TerminalPlace, string


class WindowSnapshot(Protocol):
    """The query the tour uses on the live Herdr snapshot object."""

    def space(self, name: str) -> dict[str, Any] | None:
        """Find the space matching this name."""


class StepClock:
    """A clock advanced only by the driver or a scripted wait."""

    def __init__(self, start: float = 0.0) -> None:
        self.value = start

    def now(self) -> float:
        """Return the current virtual time."""
        return self.value

    def advance(self, seconds: float) -> None:
        """Move forward without sleeping."""
        if seconds < 0:
            raise ValueError("cannot move the clock backward")
        self.value += seconds


def _launch(args: dict[str, Any]) -> tuple[list[str], dict[str, str]]:
    argv = [string(word) for word in args.get("argv", [])]
    env = {}
    if argv[:1] == ["env"]:
        argv.pop(0)
        while argv and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", argv[0]):
            key, value = argv.pop(0).split("=", 1)
            env[key] = value
    if args.get("task"):
        argv.append(string(args["task"]))
    return argv, env


class MemoryHerdr:
    """The test fake's spaces, tabs and labels, without any external commands."""

    def __init__(
        self,
        on_open: Callable[[TerminalPlace, list[str], dict[str, str]], None] | None = None,
        on_close: Callable[[str], None] | None = None,
    ) -> None:
        self.on_open, self.on_close = on_open, on_close
        self.spaces: list[dict[str, Any]] = []
        self.live: dict[str, dict[str, Any]] = {}
        self.screens: dict[str, str] = {}
        self.labels: dict[str, dict[str, str]] = {}
        self.sent: list[tuple[str, str]] = []
        self.keyed: list[tuple[str, tuple[str, ...]]] = []
        self._next = 0

    def available(self) -> bool:
        """The memory window is always available."""
        return True

    def snapshot(self) -> WindowSnapshot:
        """Read a detached copy, with the status last emitted on each screen."""
        return cast(WindowSnapshot, import_module("herdr").Snapshot(deepcopy(self.spaces), deepcopy(self.live)))

    def _id(self, prefix: str) -> str:
        self._next += 1
        return f"{prefix}{self._next}"

    def _open(self, space: dict[str, Any], name: str, args: dict[str, Any]) -> str:
        address = self._id("t")
        folder = string(args.get("folder") or space["folder"])
        argv, env = _launch(args)
        term = {"terminal": address, "status": "idle", "cwd": folder}
        tab: dict[str, Any] = {"id": self._id("tb"), "name": name, "folder": folder, "terminals": [term]}
        space["tabs"].append(tab)
        self.live[address] = {
            "address": address,
            "state": "live",
            "cwd": folder,
            "agent": "claude-code" if argv else "zsh",
        }
        self.screens[address] = import_module("herdr").CHANNELS_WARNING + "\n" if CHANNELS in argv else ""
        if argv and self.on_open:
            self.on_open(TerminalPlace(address, space["name"], name, Path(folder)), argv, env)
        return string(tab["id"])

    def _tab(self, tab_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
        for space in self.spaces:
            for tab in space["tabs"]:
                if tab["id"] == tab_id:
                    return space, tab
        raise import_module("herdr").HerdrError(f"no such tab: {tab_id}")

    def _close(self, space: dict[str, Any], tab: dict[str, Any]) -> None:
        for term in tab["terminals"]:
            address = term["terminal"]
            if self.on_close:
                self.on_close(address)
            del self.live[address]
            del self.screens[address]
            self.labels.pop(address, None)
        space["tabs"].remove(tab)
        if not space["tabs"]:
            self.spaces.remove(space)

    def do(self, command: str, args: dict[str, Any]) -> dict[str, Any]:
        """Open, move or close a tab by the same identifiers as Herdr."""
        if command == "space.new":
            space = {"id": self._id("sp"), "name": args["name"], "folder": args["folder"], "tabs": []}
            self.spaces.append(space)
            return {"ok": True, "id": self._open(space, args.get("tab") or "1", args)}
        if command == "tab.new":
            found = next((s for s in self.spaces if s["id"] == args["space"]), None)
            if found is None:
                raise import_module("herdr").HerdrError(f"no such space: {args['space']}")
            return {"ok": True, "id": self._open(found, args["name"], args)}
        if command == "space.rename":
            next(s for s in self.spaces if s["id"] == args["id"])["name"] = args["name"]
            return {"ok": True}
        if command in ("tab.close", "tab.move"):
            space, tab = self._tab(args["id"])
            if command == "tab.close":
                self._close(space, tab)
            else:
                space["tabs"].remove(tab)
                space["tabs"].insert(args["index"] - 1, tab)
            return {"ok": True}
        raise import_module("herdr").HerdrError(f"unsupported memory Herdr command: {command}")

    def given_name(self, space_id: str) -> str | None:
        """Return the space's name: every space here was opened with one."""
        return next((s["name"] for s in self.spaces if s["id"] == space_id), None)

    def write(self, address: str, text: str) -> None:
        """Append screen output and reflect OSC 7501 agent state in snapshots."""
        self.screens[address] += text
        for state in re.findall(r"\x1b\]7501;app=claude-code:state=([a-z]+)\x07", text):
            for term in (term for s in self.spaces for tab in s["tabs"] for term in tab["terminals"]):
                if term["terminal"] == address:
                    term["status"] = state

    def read(self, address: str, lines: int = 0) -> str:
        """Return the visible memory screen, optionally limited to its last lines."""
        text = self.screens.get(address, "")
        return "\n".join(text.splitlines()[-lines:]) if lines else text

    def send(self, address: str, text: str) -> dict[str, Any]:
        """Record text typed into a live terminal."""
        self.sent.append((address, text))
        return {"ok": True}

    def keys(self, address: str, *keys: str) -> dict[str, Any]:
        """Record keys, including Enter acknowledging the development warning."""
        self.keyed.append((address, keys))
        if keys == ("enter",) and address in self.screens:
            self.screens[address] = self.screens[address].replace(import_module("herdr").CHANNELS_WARNING + "\n", "", 1)
        return {"ok": True}

    def label(self, address: str, labels: dict[str, str]) -> dict[str, Any]:
        """Set labels, deleting a label when its value is empty."""
        if address not in self.live:
            raise import_module("herdr").HerdrError(f"no such terminal: {address}")
        current = self.labels.setdefault(address, {})
        for key, value in labels.items():
            if value:
                current[key] = value
            else:
                current.pop(key, None)
        return {"ok": True}

    def labels_of(self, address: str) -> dict[str, str]:
        """Read a copy of one terminal's labels."""
        return dict(self.labels.get(address, {}))

    def get(self, address: str) -> dict[str, Any]:
        """One terminal as `hc get` describes it: its labels, and its shell at its prompt."""
        if address not in self.live:
            raise import_module("herdr").HerdrError(f"no such terminal: {address}")
        return {"address": address, "labels": self.labels_of(address), "pid": 1, "foreground": {"pid": 1}}

    def panes(self, tab_id: str) -> list[dict[str, Any]]:
        """One tab's panes in layout order: its terminals (the memory window has no mods)."""
        try:
            _, tab = self._tab(tab_id)
        except import_module("herdr").HerdrError:
            return []
        return [{"pane": f"p{t['terminal']}", "terminal": t["terminal"], "mod": None, "props": {}}
                for t in tab["terminals"]]

    def labeled(self, label: str = "cos=1") -> dict[str, dict[str, str]]:
        """Return live terminals carrying a label."""
        key, value = label.split("=", 1)
        return {address: dict(tags) for address, tags in self.labels.items() if tags.get(key) == value}
