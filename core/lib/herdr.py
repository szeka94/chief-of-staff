"""The Herdr calls `cos` makes: read the window's spaces and tabs, open and close tabs, and move a
terminal between them (park, then relabel: core/lib/attention.py).

Two tools, as everywhere in this core: `herdr-app` for the window (`ls`, `do space.new | tab.new |
tab.move | tab.close`) and `hc` for the terminals (`hc ls --json`: which ones are live; `hc read |
send | keys`: an agent's screen, a message typed into it, a key pressed; `hc label | get`: the
hub's registry). Every call runs without the caller's Claude Code and Herdr markers, like
bin/manager's clean_env, so an agent opened from inside another one never thinks it is nested.

Python 3.9+, standard library only.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Dict, List, Optional

import harness
from place import Place, keyed_env

_DROP = re.compile(r"^(CLAUDE.*|HERDR_.*|HC_TERMINAL.*|HC_SCOPE.*|HC_RUNTIME.*|TMUX|TMUX_PANE|SSH_.*)$")


def clean_env(extra: dict[str, str] | None = None, *, at: Place | None = None) -> dict[str, str]:
    """Remove session markers and set the target place when it differs from the ambient one."""
    env = {k: v for k, v in os.environ.items() if k == "HERDR_APP_HOME" or not _DROP.match(k)}
    local = os.path.expanduser("~/.local/bin")
    if local not in env.get("PATH", "").split(os.pathsep):
        env["PATH"] = local + os.pathsep + env.get("PATH", "")
    env.update(extra or {})
    if at is not None:
        if not at.primary or keyed_env(env):
            env = {k: v for k, v in env.items() if not k.startswith(("HC_", "HERDR_")) and k != "COS_HUB_DIR"}
        env.update(at.env())
        if not at.primary:
            env["MANAGER_HOME"] = str(at.home)
    return env


CALL_TIMEOUT = 30  # seconds an hc or herdr-app command may take
DRAFT_HOLD = 60    # the longest hc holds a send for a person's draft, after their last key (terminal.send)

class HerdrError(Exception):
    pass


def typed(text: str) -> str:
    """Return `text` with nothing in it that a terminal takes for a key: no control character but newline and tab.

    An escape code could end the paste, and what follows would be typed as keys. Every one goes, so what
    is left can't join up into a new one.
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return "".join(c for c in text if c in "\n\t" or unicodedata.category(c) != "Cc")


# What hc names as a terminal's `agent` when only a shell runs there: an agent that ended (or never
# started, stopped at a prompt) leaves its tab's shell, which is live but runs no agent.
SHELLS = frozenset({"bash", "zsh", "sh", "fish", "dash", "ksh", "tcsh", "nu"})


def holds_shell(live: dict) -> bool:
    """Whether hc says a live terminal runs only a shell (no `agent` field: this hc can't tell, so no)."""
    return str(live.get("agent") or "") in SHELLS


# A turn that has ended: Herdr says "done" until someone looks at the tab, then "idle".
AT_REST = ("idle", "done")
BLOCKED = "blocked"  # an agent waiting on a prompt in its terminal: it needs the owner


class Snapshot:
    """The window's spaces and the live terminals, read once."""

    def __init__(self, spaces: List[dict], live: Dict[str, dict]) -> None:
        self.spaces, self.live = spaces, live

    def space(self, name: str) -> Optional[dict]:
        """The first space with that name: an initiative's own space, which its name identifies
        (initiative.toml `space`). An agent is found by its terminal and acted on by ids.

        Else the space with that id: a stack CLI's space can have its name as its id, and that stays
        when the name changes (one nobody named is called after its first tab: space_names.py)."""
        return next((s for key in ("name", "id") for s in self.spaces if name and s.get(key) == name), None)

    def tab(self, space: str, tab: str) -> Optional[dict]:
        s = self.space(space)
        return next((t for t in s.get("tabs", []) if t.get("name") == tab), None) if s else None

    def tab_by_id(self, id: str) -> Optional[dict]:
        return next((t for s in self.spaces for t in s.get("tabs", []) if id and t.get("id") == id), None)

    def folders(self, space: dict) -> List[str]:
        """Where a space is: its first live terminal's working folder as Herdr reports it, then the
        folder the space was opened in."""
        out = []
        for tab in space.get("tabs", []):
            live = self.live_terminals(tab)
            if live:
                out.append(str(self.live[live[0]["terminal"]].get("cwd") or ""))
                break
        out.append(str(space.get("folder") or ""))
        return [f for i, f in enumerate(out) if f and f not in out[:i]]

    def live_terminals(self, tab: Optional[dict]) -> List[dict]:
        """The tab's terminals that are still running, with Herdr's status for each."""
        if not tab:
            return []
        return [t for t in tab.get("terminals", []) if t.get("terminal") in self.live]

    def is_live(self, tab: Optional[dict]) -> bool:
        return bool(self.live_terminals(tab))

    def working(self, tab: Optional[dict]) -> bool:
        return any(t.get("status") == "working" for t in self.live_terminals(tab))


class Herdr:
    """The real thing. Tests pass a stand-in with the same methods."""

    def __init__(self, at: Place | None = None) -> None:
        self.place = at

    def available(self) -> bool:
        return bool(shutil.which("herdr-app") and shutil.which("hc"))

    def _call(self, *args: str, timeout: float = CALL_TIMEOUT) -> dict:
        try:
            proc = subprocess.run(
                list(args), capture_output=True, text=True, timeout=timeout, env=clean_env(at=self.place), check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise HerdrError(f"{' '.join(args[:3])}: {exc}") from None
        try:
            out = json.loads(proc.stdout or "{}")
        except ValueError:
            out = {}
        if proc.returncode != 0 or (isinstance(out, dict) and out.get("error")):
            why = (out.get("error") if isinstance(out, dict) else "") or proc.stderr.strip() or proc.stdout.strip()
            raise HerdrError(f"{' '.join(args[:3])}: {why}")
        return out if isinstance(out, dict) else {}

    def snapshot(self) -> Snapshot:
        spaces = self._call("herdr-app", "ls").get("spaces", [])
        live = {t["address"]: t for t in self._call("hc", "ls", "--json").get("terminals", [])
                if t.get("state", "live") == "live" and t.get("address")}
        return Snapshot(spaces, live)

    def do(self, command: str, args: dict) -> dict:
        if isinstance(args.get("task"), str):  # typed into the new tab
            args = {**args, "task": typed(args["task"])}
        return self._call("herdr-app", "do", command, json.dumps(args, ensure_ascii=False))

    def read(self, address: str, lines: int = 0) -> str:
        """A terminal's screen, and `lines` of history above it."""
        return str(self._call("hc", "read", address, "--json", "--lines", str(lines)).get("text", ""))

    def _layout(self) -> list[dict]:
        """The spaces in the window's layout document, kept by the core (`hc connect`, doc.get "herdr-app")."""
        request = {"jsonrpc": "2.0", "id": 1, "method": "doc.get", "params": {"name": "herdr-app"}}
        try:
            proc = subprocess.run(["hc", "connect"], input=json.dumps(request) + "\n", capture_output=True,
                                  text=True, timeout=30, env=clean_env(at=self.place), check=False)
            doc = json.loads(proc.stdout.splitlines()[0])["result"]["value"]
        except (OSError, subprocess.TimeoutExpired, ValueError, IndexError, KeyError, TypeError) as exc:
            raise HerdrError(f"hc connect doc.get: {exc}") from None
        return (doc or {}).get("spaces", [])

    def given_name(self, space_id: str) -> str | None:
        """The name someone gave a space; "" when nobody did, and `herdr-app ls` shows Herdr's own for it.

        None for a space this computer's layout doesn't have.
        """
        return next((str(s.get("name") or "") for s in self._layout() if s.get("id") == space_id), None)

    def panes(self, tab_id: str) -> list[dict]:
        """One tab's panes in layout order, mod panes too (`herdr-app ls` lists only terminals).

        [{"pane", "terminal", "mod", "props"}], read from the layout document. An unknown tab has none.
        """
        return self.panes_by_tab().get(tab_id, [])

    def panes_by_tab(self) -> dict[str, list[dict]]:
        """Read all tab panes from one layout snapshot."""
        def blocks(node: dict) -> list[dict]:
            if node.get("type") == "block":
                content = node.get("content") or {}
                return [{"pane": node.get("id"), "terminal": content.get("terminal"), "mod": content.get("mod"),
                         "props": content.get("props") or {}}]
            return [b for child in node.get("children") or [] for b in blocks(child)]

        return {
            tab["id"]: blocks(tab.get("root") or {})
            for space in self._layout()
            for tab in space.get("tabs", [])
            if tab.get("id")
        }

    def zoomed(self, tab_id: str) -> str:
        """The pane zoomed over its tab on this screen, or "" (Herdr keeps zoom per screen, in view.json)."""
        folder = self.place.herdr_home if self.place is not None else Path(
            os.environ.get("HERDR_APP_HOME") or Path.home() / ".config" / "herdr-app")
        try:
            view = json.loads((Path(folder) / "view.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return ""
        tab = ((view.get("tabs") or {}).get(tab_id) or {}) if isinstance(view, dict) else {}
        return str(tab.get("zoomed") or "") if isinstance(tab, dict) else ""

    def shot(self, path: str) -> str:
        """Save the window as it is now as a PNG at `path` (`herdr-app shot`); the path it wrote."""
        try:
            proc = subprocess.run(["herdr-app", "shot", path], capture_output=True, text=True, timeout=30,
                                  env=clean_env(at=self.place), check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise HerdrError(f"herdr-app shot: {exc}") from None
        if proc.returncode != 0:
            raise HerdrError(f"herdr-app shot: {proc.stderr.strip() or proc.stdout.strip()}")
        return proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else path

    def send(
        self, address: str, text: str, *, timeout: float = CALL_TIMEOUT,
        check: Callable[[dict], None] | None = None, idle_only: bool = False,
    ) -> dict:
        """Paste `text` into the terminal and press Enter.

        hc holds it while a person has an unsent draft there, until they send or clear it, and at
        most DRAFT_HOLD seconds after their last key; then it goes in after the draft. A send that
        must outlast that hold gives a longer `timeout`.
        """
        # A terminal survives a program exit, sometimes with stale COS labels.
        # Check the app itself, then let hc reject a state change during delivery.
        terminal = self.get(address)
        status = terminal.get("status") or {}
        if terminal.get("state") != "live" or not harness.is_agent(status.get("app")):
            raise HerdrError(f"hc send {address}: no live coding agent")
        state = status.get("state")
        if state not in (AT_REST if idle_only else (*AT_REST, "working")):
            raise HerdrError(f"hc send {address}: blocked")
        # hc only accepts --if idle or working. A completed turn stays "done"
        # and rejects --if idle, so that case relies on the live app check above.
        condition = [] if state == "done" else ["--if", str(state)]
        if check is not None:
            check(terminal)
        return self._call("hc", "send", address, typed(text), *condition, "--json", timeout=timeout)

    def keys(self, address: str, *keys: str) -> dict:
        return self._call("hc", "keys", address, *keys, "--json")

    def label(self, address: str, labels: Dict[str, str]) -> dict:
        """Set a terminal's labels; an empty value removes one."""
        return self._call("hc", "label", address, *[f"{k}={v}" for k, v in labels.items()], "--json")

    def labels_of(self, address: str) -> Dict[str, str]:
        """One terminal's labels."""
        return dict(self._call("hc", "get", address, "--json").get("labels") or {})

    def get(self, address: str) -> dict:
        """Describe one terminal as `hc get` does.

        Its labels, its foreground program, its status and since when (`status_ms`).
        """
        return self._call("hc", "get", address, "--json")

    def busy(self, address: str) -> str:
        """Name what a shell runs in front of itself (a dev server, a build, an editor): in_front."""
        return in_front(self.get(address))

    def labeled(self, label: str = "cos=1") -> Dict[str, Dict[str, str]]:
        """The live terminals carrying a label (`key=value`; by default the hub's registry, cos=1):
        address → their labels."""
        out = {}
        for t in self._call("hc", "ls", "--json", "--label", label).get("terminals", []):
            address = t.get("address")
            if address and t.get("state", "live") == "live":
                out[address] = self.labels_of(address)
        return out


def in_front(got: dict) -> str:
    """What a terminal `hc get` described runs in front of its shell.

    Its foreground program's name; "" at its own prompt (the foreground is the terminal's own
    process); "unknown" when hc doesn't say.
    """
    front = got.get("foreground") or {}
    if not front.get("pid") or not got.get("pid"):
        return "unknown"
    if front["pid"] == got["pid"]:
        return ""
    return str(front.get("name") or (front.get("argv") or ["a program"])[0])


def at_prompt(got: dict) -> bool:
    """Whether a terminal `hc get` described holds a bare interactive shell, nothing in front of it.

    A tab's argv is its terminal's own process, so a launcher script that runs is the terminal's
    foreground too: only a shell started with no script (`zsh`, `-zsh`, `bash -l`) counts.
    """
    front = got.get("foreground") or {}
    argv = [str(a) for a in front.get("argv") or [front.get("name") or ""]]
    bare = Path(argv[0].lstrip("-")).name in SHELLS and all(a.startswith("-") for a in argv[1:])
    return in_front(got) == "" and bare


def launcher_ended(herdr: Herdr, address: str) -> bool:
    """Whether the agent a tab's launcher was to start isn't coming: a shell there, at its prompt.

    False when hc can't say (a stand-in without `get`, an error).
    """
    try:
        return holds_shell(herdr.snapshot().live.get(address, {})) and at_prompt(herdr.get(address))
    except (HerdrError, AttributeError):
        return False


CHANNELS_WARNING = "Loading development channels"
TRUST_PROMPT = "Is this a project you created or one you trust?"
ADD_DIR_PROMPT = "Adding a new directory:"   # Claude Code asks before an untrusted --add-dir folder


def shows(screen: str, text: str) -> bool:
    """Whether a terminal's screen holds the text, also when a narrow pane wrapped it over lines."""
    return "".join(text.split()) in "".join(screen.split())


def pass_channels_warning(herdr, address: str, timeout: float, sleep, clock, poll: float = 1.0) -> str:
    """Confirm Claude Code's startup warning for --dangerously-load-development-channels.

    The warning's default is "I am using this for local development", so one Enter passes it, and
    the tab's first message follows. Returns "passed", "trust" (the folder's trust prompt, or the
    one for an --add-dir folder, is up: that one is the owner's call, and Enter there would answer
    "No") or "none" (no warning within `timeout`, or its launcher exited: launcher_ended).
    """
    deadline = clock() + timeout
    while True:
        try:
            screen = herdr.read(address)
        except HerdrError:
            screen = ""
        if shows(screen, TRUST_PROMPT) or shows(screen, ADD_DIR_PROMPT):
            return "trust"
        if shows(screen, CHANNELS_WARNING):
            herdr.keys(address, "enter")
            return "passed"
        if clock() >= deadline or launcher_ended(herdr, address):
            return "none"
        sleep(poll)
