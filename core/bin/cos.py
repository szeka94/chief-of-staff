#!/usr/bin/env python3
"""cos: start, stop and look at an initiative, the same words everywhere.

    cos run <i> [word…]        start the parts the words name (no words: the default profile);
                               only what isn't running, each part's needs first (--light: only
                               the parts named, not what they need, and the space_by part only
                               when the space isn't open; Discuss starts a stopped initiative
                               manager so)
    cos stop <i> [word…] [--force]
                               stop them, last first (no words: the default profile); a working
                               agent's tab only with --force; a space its stack built (space_by)
                               closes once every part is stopped and only shells are left
    cos restart <i> [manager]  close <i>'s initiative manager's tab and open it again on the same
                               conversation (--manager: the manager's own tab), so it has the
                               hub's new tools and the current skills; run from inside that
                               session, it waits until the session's turn has ended
    cos status [<i>]           what runs: one line per initiative, or part by part
    cos new <i> [--folder F]   scaffold initiatives/<i>/ (charter, state, initiative.toml) and its space
    cos check [<i>]            validate initiative.toml (every initiative's when no name)

A word is a part or a profile from initiatives/<i>/initiative.toml (docs/design/cos-cli.md has the
schema). The manager's home is found from this file's place, or $MANAGER_HOME. A part Discuss moved
below an Attention item counts as running; stop and restart send it home first.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime
import fcntl
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time
from functools import cached_property
from importlib import import_module
from pathlib import Path
from typing import List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import attention  # noqa: E402
import doctor_silence
import harness  # noqa: E402
import herdr as herdr_lib
import hub  # noqa: E402
import hub_gone
import initiative as ini_lib  # noqa: E402
import instance  # noqa: E402
import login_path
import managed_reload
import manager_lifecycle as lifecycle
import manager_start
import paths
import place
import space_merge
import space_names
import space_status
import stack_space
import still_open
import tab_labels
import views
import views.chats as views_chats
import watch  # noqa: E402
import winddown
from checks import _discovery
from commands import _discovery as command_discovery
from herdr import Herdr, HerdrError, Snapshot, clean_env, pass_channels_warning  # noqa: E402
from initiative import Initiative, Part  # noqa: E402
from specialists import standing
from wiring import layout

CODE = paths.ROOT
HOME: Path | None = None

UP_TIMEOUT = 10          # seconds an `up` check may take
TAB_TIMEOUT = lifecycle.TAB_TIMEOUT       # seconds a new tab's program has to show up live
STOP_WAIT = 30           # seconds `up` has to fail after `stop`
CONFIRM_WAIT = 30        # seconds an initiative manager's tab has to show the hub's channels warning
FIRST_SETTLE = 3         # seconds the manager's tab must stay first before cos stops watching the order
FIRST_TIMEOUT = 30       # seconds cos keeps moving it back to the front
IDLE_WAIT = 300          # seconds `restart --when-idle` waits for the agent's turn to end
IDLE_SETTLE = 2          # polls in a row the agent must be seen not working
CLAUDE_WAIT = lifecycle.CLAUDE_WAIT       # seconds a restarted tab has to run Claude Code (hc ls: its agent)
LOCK_WAIT = 5            # seconds a closed session's hub has to let go of its home's signal lock
CLAUDE = harness.AGENT_NAMES["claude"]   # what hc calls a terminal running Claude Code; a shell is "zsh", "bash"…
SCREEN_LINES = 3         # the tab's last lines a failed restart reports
RESUMED = ("cos restart: this session was closed and opened again on the same conversation, so it "
           "has the hub's current tools and skills. Check read_messages and journal the restart.")
RESUMED_PLAIN = "cos restart: this session was closed and opened again on the same conversation. Carry on."
MANAGER_TASK = "Load the session-start skill and follow it."
MIGRATION_TASK = f"Load the {layout.MIGRATION} skill and guide the owner through the change. Skip normal startup."
RUNNING, STOPPED, UNKNOWN = "running", "stopped", "unknown"


def not_running(label: str, part: Part, *, pi: bool) -> str:
    """What a start says when the tab opened but its program never ran: a manager's builds no views."""
    program = "pi" if pi else "its program"
    views_not_built = ("; the views were not built (cos views --build once it runs)"
                       if part.name == ini_lib.MANAGER else "")
    return (f"{label}: tab {part.tab} opened, but {program} isn't running "
            f"after {TAB_TIMEOUT} s (look at the tab){views_not_built}")


def program_runs(snap: Snapshot, tab: dict | None, *, pi: bool) -> bool:
    """Whether a tab's program is up; for pi, the agent itself and not only its launcher."""
    if not snap.is_live(tab):
        return False
    return not pi or any(snap.live[t["terminal"]].get("agent") == harness.AGENT_NAMES["pi"]
                         for t in snap.live_terminals(tab))


class Cos:
    detached = False    # this process is the copy a restart from inside its own tab handed off to (--detached)

    def __init__(self, home: Path, herdr=None, out=None, child_out=None, sleep=time.sleep,
                 clock=time.monotonic, poll: float = 1.0, me: str = "", spawn=None,
                 proc: Path = Path("/proc")) -> None:
        self.home, self._herdr = home, herdr
        self.me = me                         # the Herdr terminal cos runs in, if any (HC_TERMINAL_ID)
        self.spawn = spawn or detach         # starts the restart that outlives this session
        self.proc = proc                     # where the session lookup reads processes (Linux)
        self.out = out or sys.stdout
        self.child_out = child_out           # where commands print (None: this terminal)
        self.sleep, self.clock, self.poll = sleep, clock, poll
        self.starts = lifecycle.Starts(lambda: instance.hub_dir(self.place), time.time)  # one start at a time

    @cached_property
    def place(self) -> place.Place:
        """The machine resources for this portfolio."""
        return place.current(self.home)

    @cached_property
    def herdr(self) -> Herdr:
        """The Herdr client for this place, or the supplied stand-in."""
        return self._herdr if self._herdr is not None else Herdr(self.place)

    def say(self, text: str = "") -> None:
        print(text, file=self.out, flush=True)

    # --- reading state ---------------------------------------------------------------------

    def snapshot(self, ini: Initiative, parts: List[Part]) -> Optional[Snapshot]:
        """The window, when any of the parts lives in a tab; None without Herdr."""
        if not any(p.in_tab for p in parts) or not self.herdr.available():
            return None
        return self.herdr.snapshot()

    def command_env(self, part: Part) -> dict[str, str]:
        """What a command part's run, up and stop run with: the owner's login PATH (login_path.py)."""
        return clean_env(login_path.part_env(part.env, os.environ), at=self.place)

    def up(self, part: Part) -> bool:
        try:
            return subprocess.run(["/bin/sh", "-c", part.up], cwd=str(part.folder),
                                  env=self.command_env(part), check=False,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, timeout=UP_TIMEOUT).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False

    def state(self, ini: Initiative, part: Part, snap: Optional[Snapshot]) -> Tuple[str, str]:
        """(running | stopped | unknown, a few words on why)."""
        if part.kind == "specialist":
            return standing.state(self, ini, part, snap)
        if not part.in_tab:
            return (RUNNING if self.up(part) else STOPPED), "its up check"
        if snap is None:
            return UNKNOWN, "no Herdr to look in"
        tab = snap.tab(ini.space, part.tab)
        terms = snap.live_terminals(tab)
        if not terms:
            try:
                away = attention.parked(self.herdr, snap, ini.space, part.tab)
            except HerdrError as exc:
                return UNKNOWN, f"can't tell whether Discuss moved it: {exc}"
            if away:
                return RUNNING, below(away) + (f", {away['status']}" if away["status"] else "")
        if tab is None:
            return STOPPED, f"no tab {part.tab}"
        if not terms:
            return STOPPED, f"tab {part.tab}, its program ended"
        if part.kind == "agent" and not lifecycle.agent_terminals(snap, terms):
            if self.starts.starting(f"{ini.name}.{part.name}"):
                return RUNNING, f"tab {part.tab}, starting"
            return STOPPED, f"tab {part.tab} holds a shell ({lifecycle.shells(snap, terms)}), not its agent"
        status = ", ".join(sorted({t.get("status") or "" for t in terms} - {""}))
        return RUNNING, f"tab {part.tab}" + (f", {status}" if status else "")

    def bring_home(self, ini: Initiative, part: Part, label: str, busy: str) -> bool:
        """Send the part's agent back to its own tab when Discuss moved it below an Attention item,
        so stop and restart act on it there, where they look (and restart reopens it). True when it
        is in its own tab now, or was never away; False when it was left where it is, said why.
        `busy`: refuse an agent that is working, with this hint ("": don't check)."""
        snap = self.herdr.snapshot()
        away = attention.parked(self.herdr, snap, ini.space, part.tab)
        if away is None:
            return True
        if busy and away["status"] == "working" and away["terminal"] != self.place.terminal(self.me, os.environ):
            self.say(f"{label}: its agent is working {below(away)}; left it ({busy})")
            return False
        try:
            attention.send_back(self.herdr, away["terminal"], self.sleep, self.clock)
        except HerdrError as exc:
            self.say(f"{label}: it is {below(away)} and didn't go back to tab {part.tab} ({exc}); "
                     f"nothing done. End the discussion in the Attention pane, then try again")
            return False
        snap = self.herdr.snapshot()
        found = attention.locate(snap.spaces, away["terminal"])
        if not found or found[0] is not snap.space(ini.space) or found[1].get("name") != part.tab:
            self.say(f"{label}: it was {below(away)} and didn't come back to tab {part.tab} in the "
                     f"{ini.space} space; nothing done")
            return False
        self.say(f"{label}: it was {below(away)}; sent it back to tab {part.tab} first")
        return True

    def load(self, name: str) -> Optional[Initiative]:
        ini = standing.load(self.home, name)
        if ini.problems:
            self.say(f"cos: {name}: initiative.toml has {len(ini.problems)} problem(s); nothing done:")
            for p in ini.problems:
                self.say(f"  - {p}")
            return None
        return ini

    # --- status ----------------------------------------------------------------------------

    def status(self, name: Optional[str]) -> int:
        if name:
            return self.status_one(name)
        names = standing.names(self.home)
        if not names:
            self.say(f"cos: no initiative has an initiative.toml yet (in {self.home}/initiatives)")
            return 0
        snap = None
        if self.herdr.available():
            try:
                snap = self.herdr.snapshot()
            except HerdrError as exc:
                self.say(f"cos: Herdr: {exc}")
        width = max(len(n) for n in names)
        for n in names:
            ini = standing.load(self.home, n)
            if ini.problems:
                self.say(f"{n:<{width}}  {len(ini.problems)} problem(s) in initiative.toml: cos check {n}")
                continue
            states = {p.name: self.state(ini, p, snap)[0] for p in ini.parts.values()}
            running = [p for p, s in states.items() if s == RUNNING]
            count = "" if snap is None else space_status.count(snap, ini.space)
            space = f" · space open ({count})" if count else ""
            self.say(f"{n:<{width}}  {len(running)}/{len(states)} running"
                     + (f" ({', '.join(running)})" if running else "") + space)
        if snap is not None:
            try:
                gone = hub_gone.find(self.home, self.herdr, self.sleep)
            except HerdrError as exc:
                self.say(f"cos: can't tell whether each manager has its hub: {exc}")
                gone = []
            for g in gone:
                self.say(g.line())
        self.status_doctor()
        return 0

    def status_doctor(self) -> None:
        """Say when feedback waits and Doctor is silent (core/lib/doctor_silence.py)."""
        try:
            silence = doctor_silence.find(self.home, time.time())
        except (OSError, ValueError) as exc:
            self.say(f"cos: can't tell whether Doctor is working off the feedback: {exc}")
            return
        if silence is not None:
            self.say(silence.line())

    def status_one(self, name: str) -> int:
        ini = standing.load(self.home, name)
        if ini.problems:
            self.say(f"{name}: {len(ini.problems)} problem(s) in initiative.toml: cos check {name}")
            return 0
        snap = None
        try:
            snap = self.snapshot(ini, list(ini.parts.values()))
        except HerdrError as exc:
            self.say(f"cos: Herdr: {exc}")
        profiles = " · ".join(f"{p}: {' '.join(m)}" for p, m in ini.profiles.items())
        self.say(f"{name}  space {ini.space}" + (f" · {profiles}" if profiles else ""))
        width = max(len(p) for p in ini.parts)
        for part in ini.parts.values():
            state, why = self.state(ini, part, snap)
            if not part.in_tab and snap is not None and snap.tab(ini.space, part.tab):
                why += f", its tab {part.tab}"
            self.say(f"  {part.name:<{width}}  {state:<8} {part.kind}, {why}")
        for line in space_status.read(self.herdr, self.home, ini, now=time.time,
                                          user=paths.user_home(os.environ)).lines:
            self.say(line)
        return 0

    # --- run -------------------------------------------------------------------------------

    def run(self, name: str, words: List[str], light: bool = False) -> int:
        """Start the parts the words name, each after what it needs. `light`: only the parts named,
        nothing they need. A space that a part's command builds (space_by) is still built by it when
        it isn't open: cos never makes such a space itself."""
        ini = self.load(name)
        if ini is None:
            return 1
        try:
            names = ini.words(words) if light else ini.with_needs(ini.words(words))
        except ValueError as exc:
            self.say(f"cos: {exc}")
            return 1
        parts = [ini.parts[n] for n in names]
        if any(p.in_tab for p in parts) and not self.herdr.available():
            self.say("cos: herdr-app and hc aren't on PATH, and these parts run in Herdr tabs: "
                     + ", ".join(p.name for p in parts if p.in_tab))
            return 1
        failed: List[str] = []
        for part in parts:
            blocked = [n for n in part.needs if n in failed]
            if blocked:
                self.say(f"{name} {part.name}: skipped, it needs {', '.join(blocked)}")
                failed.append(part.name)
                continue
            if part.off:
                self.say(f"{name} {part.name}: off in initiative.toml (off = true); not started")
                continue
            try:
                ok = lifecycle.run_part(self, ini, part, (RUNNING, UNKNOWN))
            except HerdrError as exc:
                self.say(f"{name} {part.name}: Herdr: {exc}")
                ok = False
            except (OSError, ValueError) as exc:
                self.say(f"{name} {part.name}: {exc} (cos check {name})")
                ok = False
            if not ok:
                failed.append(part.name)
        return 1 if failed else 0

    def start_part(self, ini: Initiative, part: Part, snap: Snapshot | None) -> bool:
        """Dispatch the part to its registered launcher."""
        if part.kind == "specialist":
            return standing.start(self, ini, part, self.standing_context())
        if not part.in_tab:
            return self.start_services(ini, part)
        with self.labels_kept(ini, part):     # its tab may still be there, its program ended
            return self.start_tab(ini, part, snap)

    def labels_kept(self, ini: Initiative, part: Part) -> contextlib.AbstractContextManager[None]:
        """Around closing the part's tab and opening it again: a stack CLI may find the space by its labels."""
        label = f"{ini.name} {part.name}"
        return tab_labels.kept(self.herdr, (ini.space, part.tab), str(part.folder),
                               lambda text: self.say(f"{label}: {text}"))

    def start_services(self, ini: Initiative, part: Part) -> bool:
        """Run a command part and keep the initiative in its one space.

        Every start of a command part with an up check comes through here: `cos run`, the parts a
        restart or a fleet keeper starts, the hub's start tool. A stack CLI that builds a second
        space under the initiative's name, beside the one that is open, has its tabs moved into that
        one, and the empty space closed (space_merge.py). A second initiative manager it starts
        there is the hub's to refuse (one_manager.py).
        """
        before: list[str] = []
        if self.herdr.available():
            with contextlib.suppress(HerdrError):   # no window to look in: nothing to keep apart
                before = [str(s.get("id") or "") for s in space_merge.twins(self.herdr.snapshot(), ini.space)]
        ok = self.start_command(ini.name, part)
        if before:
            self.merge_spaces(ini, before)
        return ok

    def merge_spaces(self, ini: Initiative, before: list[str]) -> None:
        """Merge any second space under the initiative's name into the one that was open before."""
        label = f"{ini.name} space"
        try:
            done = space_merge.merge(self.herdr, ini.name, ini.space, before=before,
                                     timing=space_merge.Timing(sleep=self.sleep, ticks=self.clock))
        except HerdrError as exc:
            self.say(f"{label}: could not merge a second space under {ini.space!r}: {exc}")
            return
        for line in done.lines() if done else []:
            self.say(line)

    def standing_context(self) -> standing.LaunchContext:
        """Pass machine defaults to the opted-in standing launcher."""
        return standing.LaunchContext(CODE, paths.user_home(os.environ), os.environ,
                                      datetime.datetime.now(datetime.timezone.utc))

    def start_command(self, name: str, part: Part) -> bool:
        self.say(f"{name} {part.name}: starting: {part.run}")
        try:
            rc = subprocess.run(["/bin/sh", "-c", part.run], cwd=str(part.folder),
                                env=self.command_env(part), check=False,
                                stdin=subprocess.DEVNULL, stdout=self.child_out,
                                stderr=self.child_out).returncode
        except OSError as exc:
            self.say(f"{name} {part.name}: could not run it: {exc}")
            return False
        if rc != 0:
            self.say(f"{name} {part.name}: the command exited {rc}")
            if "PATH" not in part.env and not login_path.read(os.environ):
                self.say(f"{name} {part.name}: your login shell gave no PATH, so it ran with this "
                         "process's own: a tool your shell files add may be missing")
            return False
        deadline = self.clock() + part.wait
        while True:
            if self.up(part):
                self.say(f"{name} {part.name}: running")
                return True
            if self.clock() >= deadline:
                self.say(f"{name} {part.name}: not up {part.wait} s after it started "
                         f"(its up check still fails: {part.up})")
                return False
            self.sleep(self.poll)

    def argv(self, ini: Initiative, part: Part) -> List[str]:
        argv = self.part_argv(ini, part)
        if part.kind == "command":
            return argv
        return harness.wrap(argv, harness.resolve(instance.load(self.home), ini, part), ini.name)

    def part_argv(self, ini: Initiative, part: Part) -> List[str]:
        """The launcher and its arguments, before selecting the harness."""
        own = login_path.part_env(part.env, os.environ) if part.kind == "command" else part.env
        env = [f"{k}={v}" for k, v in own.items()]
        if part.kind == "command":
            cmd = ["sh", "-c", part.run]
        else:
            cmd = shlex.split(part.launcher)
            servers = {s: ini.mcp[s] for s in part.mcp if s in ini.mcp}
            if servers:   # `=`: the option takes a list, and Herdr appends the first message to argv
                cmd.append("--mcp-config=" + json.dumps({"mcpServers": servers}, separators=(",", ":")))
            if part.name == ini_lib.MANAGER:   # its home goes in with --add-dir: trusted first
                cmd += home_args(cmd, ini.notes)
                lifecycle.trust_home(self, ini.notes, f"{ini.name} manager", os.environ)
                cmd += hub.claude_args(ini.notes, at=self.place)  # it talks to the manager through the hub
        return (["env"] + env + cmd) if env else cmd

    def start_tab(self, ini: Initiative, part: Part, snap: Snapshot, argv: Optional[List[str]] = None,
                  task: Optional[str] = None) -> bool:
        label = f"{ini.name} {part.name}"
        snap = space_names.settled(self.herdr, ini.space, snap)
        if (old := snap.tab(ini.space, part.tab)) is not None:  # its program ended: the tab is ours
            self.close_tab(snap, old, label)
            snap = self.herdr.snapshot()          # its space is gone too if that was its last tab
        home = ini.notes if part.name == ini_lib.MANAGER else self.home
        spec = {"name": part.tab, "folder": str(part.folder), "focus": False}
        spec["argv"] = self.place.argv(argv or self.argv(ini, part), home)
        pi = harness.wrapped(spec["argv"])
        if task := (part.first_message() if task is None else task):
            spec["task"] = task
        since = time.time() - 1  # a file's time can be a tick behind the clock
        space = snap.space(ini.space)
        if space is None and ini.space_by and (space := self.space_from_maker(ini, label)) is None:
            return False
        if space is None:
            if self.twin_space(ini, snap) is not None:
                return False
            self.say(f"{label}: starting in a new space {ini.space}, tab {part.tab}")
            self.herdr.do("space.new", {**{k: v for k, v in spec.items() if k != "name"},
                                        "name": ini.space, "tab": part.tab})
        else:
            self.say(f"{label}: starting in tab {part.tab}")
            self.herdr.do("tab.new", {**spec, "space": space["id"]})
        deadline = self.clock() + TAB_TIMEOUT
        while True:
            snap = self.herdr.snapshot()
            tab = snap.tab(ini.space, part.tab)
            if "error" in (noted := self.noted_start(tab, since) if pi else {}):
                return self.pi_refused(label, tab, noted["error"])
            if program_runs(snap, tab, pi=pi):
                break
            if self.clock() >= deadline:
                self.say(not_running(label, part, pi=pi))
                return False
            self.sleep(self.poll)
        if not pi and hub.CHANNELS in spec["argv"]:           # pass Claude Code's channel warning
            address = snap.live_terminals(tab)[0]["terminal"]
            if pass_channels_warning(self.herdr, address, CONFIRM_WAIT, self.sleep, self.clock,
                                     self.poll) == "trust":
                self.say(f"{label}: tab {part.tab} asks whether to trust a folder: the owner answers that")
        if part.name == ini_lib.MANAGER and space is not None:
            self.keep_first(ini, tab["id"], label)
        self.say(f"{label}: running (tab {part.tab})" + (f" in {noted['folder']}" if "folder" in noted else ""))
        if part.name == ini_lib.MANAGER:
            self.build_views(label)
        return True

    def pi_refused(self, label: str, tab: dict, why: str) -> bool:
        """Say why pi's stand-in did not start it, and close the tab: its name is free to try again."""
        self.say(f"{label}: pi did not start: {why}")
        self.herdr.do("tab.close", {"id": tab["id"], "confirmed": True})
        return False

    def noted_start(self, tab: dict | None, since: float) -> dict[str, str]:
        """The folder pi started in, or why it did not, as its stand-in noted it in this tab."""
        folder = instance.hub_dir(self.place) / "harness"
        notes = (harness.note_start(folder / f"{term['terminal']}.json", since)
                 for term in (tab or {}).get("terminals", []))
        return next(filter(None, notes), {})

    def build_views(self, label: str) -> None:
        """Every space's view in Herdr's views layout, once its manager's tab runs (docs/design/views.md).

        Herdr follows the rewritten file by itself; a failure is said, and the agent runs either way.
        """
        for line in views.build_said(self.home, attention.herdr_home())[0]:
            self.say(f"{label}: views: {line}")
        self.ask_chats()

    def ask_chats(self) -> None:
        """Have the space view, the one place that opens and pairs a chat tab, look now (views.chats)."""
        with contextlib.suppress(HerdrError):
            self.herdr.do(views_chats.SYNC, {})

    def twin_space(self, ini: Initiative, snap: Snapshot) -> Optional[dict]:
        """A space open on the initiative's folder under another name: most likely a stack CLI
        built it. cos then makes no second space beside it, and says what to set instead."""
        mine = os.path.realpath(ini.folder)
        twin = next((s for s in snap.spaces if s.get("folder")
                     and os.path.realpath(s["folder"]) == mine), None)
        if twin is not None:
            makers = [p.name for p in ini.parts.values() if not p.in_tab]
            by = makers[0] if len(makers) == 1 else "<the part whose command builds it>"
            self.say(f"{ini.name}: space {twin.get('name')} is already open on {ini.folder}, so cos "
                     f"makes no second space {ini.space}. "
                     + space_names.twin_hint(self.herdr, twin, ini.space, by))
        return twin

    def keep_first(self, ini: Initiative, tab_id: str, label: str, index: int = 1) -> None:
        """Move the tab to `index` (1: the front, where the manager's tab belongs), and keep it there
        until the order has held for FIRST_SETTLE s. A stack CLI's tabs can join the space a moment
        after one move, in front of it, so one `tab.move` is not enough."""
        deadline, held_since = self.clock() + FIRST_TIMEOUT, None
        while True:
            space = self.herdr.snapshot().space(ini.space)
            ids = [t.get("id") for t in (space or {}).get("tabs", [])]
            if tab_id not in ids:
                return                                    # gone: start_tab's caller sees that
            if ids[min(index, len(ids)) - 1] == tab_id:
                held_since = self.clock() if held_since is None else held_since
                if self.clock() - held_since >= FIRST_SETTLE:
                    return
            else:
                held_since = None
                if self.clock() >= deadline:
                    where = "first" if index == 1 else f"at position {index}"
                    self.say(f"{label}: could not keep its tab {where} ({FIRST_TIMEOUT} s); "
                             f"move it by hand")
                    return
                self.herdr.do("tab.move", {"id": tab_id, "index": index})
            self.sleep(self.poll)

    def space_from_maker(self, ini: Initiative, label: str) -> Optional[dict]:
        """The space, built by the `space_by` part's command (started if it isn't running). cos never
        makes such a space itself: a stack CLI that looks its space up its own way would not find
        one cos made, and would build a second one beside it."""
        maker = ini.parts[ini.space_by]
        self.say(f"{label}: no space {ini.space} yet; {ini.space_by} builds it")
        state, _ = self.state(ini, maker, None)
        if state != RUNNING and not self.start_services(ini, maker):
            return None
        space = space_names.settled(self.herdr, ini.space, self.herdr.snapshot()).space(ini.space)
        if space is None:
            self.say(f"{label}: {ini.space_by} runs, but there is no space {ini.space}: cos doesn't "
                     f"make it (space_by); check what {maker.run!r} builds")
        return space

    # --- restart ---------------------------------------------------------------------------

    def live_session(self, term: str) -> str:
        """The conversation a terminal is on now, after a /clear or /resume too.

        What its Claude Code hook last recorded (at once), else its hub's label (pi's, or a hub
        without the hook). Not this process's environment: the hub running a restart has the id its
        session started with.
        """
        return (hub.read_session(instance.hub_dir(self.place), term, hub.CLAUDE_SESSIONS)
                or self.herdr.labeled().get(term, {}).get("cos.session", ""))

    def restart(self, name: Optional[str], words: List[str], session: str = "", when_idle: bool = False,
                force: bool = False) -> int:
        """Resume a manager's conversation (detach if self), or start a new standing job."""
        handled = standing.restart(self, name, words, self.standing_context,
                                   options=standing.RestartOptions(session, when_idle, force))
        if handled is not None:
            return handled
        options = managed_reload.Options(session, when_idle, force)
        managed = managed_reload.dispatch(self, name, words, options, os.environ)
        if managed is not None:
            return managed
        target = self.restart_target(name, words)
        if target is None:
            return 1
        ini, part = target[0], target[1]
        label = f"{ini.name} {part.name}"
        if part.off:
            self.say(f"{label}: off in initiative.toml (off = true); nothing done")
            return 1
        if not self.herdr.available():
            self.say(f"{label}: herdr-app and hc aren't on PATH; it runs in a Herdr tab")
            return 1
        try:
            return self._restart_tab(name, words, target, standing.RestartOptions(session, when_idle, force))
        except HerdrError as exc:              # the window went away under it: say so, and signal
            self.restart_failed(name, part, label, f"Herdr stopped answering mid-restart ({exc}); once the "
                                f"window is back, restart it again: it finds its last conversation itself")
            return 1

    def _restart_tab(self, name: str | None, words: list[str], target: tuple, options: standing.RestartOptions) -> int:
        """Restart it from any state: its agent runs, its tab holds a shell, or it has no tab.

        On the conversation asked for, else its terminal's, else its last one; else afresh, said.
        """
        ini, part, argv, home = target
        session, when_idle, force = options.session, options.when_idle, options.force
        label = f"{ini.name} {part.name}"
        if not self.bring_home(ini, part, label, "" if when_idle or force else
                               "--when-idle waits, --force restarts it now"):
            return 1
        snap = space_names.settled(self.herdr, ini.space, self.herdr.snapshot())  # before its tab closes
        if name is not None and not lifecycle.one_space(self, ini, snap, label):
            return 1
        tab = snap.tab(ini.space, part.tab)
        terms = snap.live_terminals(tab)
        agents = lifecycle.agent_terminals(snap, terms)
        term = agents[0]["terminal"] if agents else ""
        if not term and name is None:         # gone: start it afresh, as the chip and the launcher do
            self.say(f"{label}: not running in the {ini.space} space's {part.tab} tab: starting it afresh")
            return manager_start.start(self, [sys.executable, str(CODE / "core/bin/cos.py")])
        me = self.place.terminal(self.me, os.environ)
        if me and me in {t["terminal"] for t in terms} and not self.detached:
            return self.restart_from_inside(name, words, ini, part, session, term)
        session = session or self.conversation(target, terms, term)
        if term and when_idle:
            self.wait_quiet(ini, part, label)
        elif term and snap.working(tab) and not force:
            self.say(f"{label}: its agent is working in tab {part.tab}; left it (--when-idle waits, "
                     f"--force restarts it now)")
            return 1
        with self.starts.one(self, f"{ini.name}.{part.name}", label) as mine:
            return self._reopen(ini, part, argv, home, session) if mine else 1

    def _reopen(self, ini: Initiative, part: Part, argv: list[str], home: Path, session: str) -> int:
        """Close the tab and open it again, its labels never missing from the space (tab_labels.py)."""
        with self.labels_kept(ini, part):
            return self._legacy_reopen(ini, part, argv, home, session)

    def conversation(self, target: tuple, terms: list[dict], term: str) -> str:
        """The conversation to resume when none was asked for ("" for none): see lifecycle."""
        ini, part, argv, home = target
        label = f"{ini.name} {part.name}"
        if terms and not term:                # the shell its agent left: what last ran there
            session = lifecycle.shell_left(self, instance.hub_dir(self.place), part, terms[0]["terminal"],
                                           label, os.environ)
        else:
            session = self.live_session(term) if term else ""
        if term and not session:              # its hub started before it registered one
            session, why = place.session_from_proc(term, self.proc, home, self.place)
            self.say(f"{label}: its hub registered no session id; "
                     + (f"its cos-mcp process says {session}" if session else why))
        if not session and ini.name != "👑" and not harness.wrapped(argv):   # pi keeps its own records
            session = lifecycle.last_conversation(self, part, label, os.environ)
        return session

    def _legacy_reopen(self, ini: Initiative, part: Part, argv: list[str], home: Path, session: str) -> int:
        label = f"{ini.name} {part.name}"
        name = None if ini.name == "👑" else ini.name
        snap = self.herdr.snapshot()
        tab = snap.tab(ini.space, part.tab)
        position = 1 if part.name == ini_lib.MANAGER else 0      # where it comes back: the manager's first
        me = self.place.terminal(self.me, os.environ)
        if tab is not None and me and me in {t["terminal"] for t in snap.live_terminals(tab)}:
            self.say(f"{label}: tab {part.tab} holds this command's own terminal ({me}); closing it "
                     f"would end this restart before the tab opens again. Nothing done")
            return 1
        if tab is not None:
            if not position:
                ids = [t.get("id") for t in (snap.space(ini.space) or {}).get("tabs", [])]
                position = ids.index(tab["id"]) + 1
            self.close_for_restart(snap, tab, hub.INITIATIVE_MANAGER if name else hub.MANAGER, home, label)
        self.end_old_watch(home, label)
        if not session:
            self.say(f"{label}: not running; starting it afresh")
        elif not part.resume:
            self.say(f"{label}: its launcher won't resume a conversation (resume = false in "
                     f"initiative.toml): starting it afresh, NOT on {session}, with its first message")
        else:
            self.say(f"{label}: resuming conversation {session}")
            resumed = RESUMED if (home / ".claude" / "settings.json").is_file() else RESUMED_PLAIN
            if name is None and part.task == MIGRATION_TASK:
                resumed = MIGRATION_TASK
            ok, why = self.start_claude(ini, part, argv + [f"--resume={session}"], resumed)
            if ok:
                self.keep_place(ini, part, label, position)
                return 0
            self.say(f"{label}: it didn't come back on its conversation ({why}); starting it afresh, "
                     f"NOT on {session}, with its first message. If its launcher refuses --resume, "
                     f"set resume = false on parts.{part.name} in initiative.toml")
        ok, why = self.start_claude(ini, part, argv)
        if ok:
            self.keep_place(ini, part, label, position)
            if session:
                self.say(f"{label}: came back fresh, not resumed: its old conversation is {session}")
            return 0
        self.restart_failed(name, part, label, why)
        return 1

    def close_for_restart(self, snap: Snapshot, tab: dict, role: str, home: Path, label: str) -> None:
        """Close the manager's tab; its agent's open waits go to the session the restart opens."""
        closed = lifecycle.agent_terminals(snap, snap.live_terminals(tab))
        if kept := self.close_tab(snap, tab, label):
            self.tell_still_open(home, tab["name"], kept, label)
        else:
            self.say(f"{label}: closed tab {tab.get('name', '')}")
        if closed:
            lifecycle.hand_over_waits(self.say, instance.hub_dir(self.place), closed[0]["terminal"], role, home, label)

    def close_tab(self, snap: Snapshot, tab: dict, label: str) -> list[str]:
        """Close a part's tab; what else runs in it stays open, under another name, and is said and returned."""
        kept = still_open.close(self.herdr, snap, tab)
        if kept:
            self.say(f"{label}: left open in tab {tab['name']}{still_open.MARK}: {', '.join(kept)}")
        return kept

    def tell_still_open(self, home: Path, tab: str, kept: list[str], label: str) -> None:
        """Tell the restarted session: what it said about "the pane beside me" is no longer true."""
        try:
            watch.drop(home / ".signals", watch.Signal(
                "still_open", f"your restart left tab {tab}{still_open.MARK} open, with {', '.join(kept)}",
                "nothing to open again; where you told the owner to look beside you (an Attention item, "
                "chat), name that tab", within=0))
        except (OSError, ValueError) as exc:
            self.say(f"{label}: could NOT tell its signal watch what stayed open: {exc}")

    def restart_from_inside(self, name: str | None, words: list[str], ini: Initiative, part: Part,
                            session: str, term: str) -> int:
        """Hand the restart to a process of its own (`--detached`) and return at once.

        Whatever was asked, `--when-idle` too: closing the tab ends the session and everything it
        started, a restart waiting in it included. The environment's session id counts only when
        the caller is the session restarted (term), not a pane split in beside it.
        """
        label = f"{ini.name} {part.name}"
        own = self.place.terminal(self.me, os.environ) == term
        env_session = os.environ.get("CLAUDE_CODE_SESSION_ID", "") if own else ""
        session = session or self.live_session(term) or env_session
        if not session:
            self.say(f"{label}: no session id (CLAUDE_CODE_SESSION_ID) to resume; nothing done")
            return 1
        log = instance.hub_dir(self.place) / "restart" / f"{name or ini_lib.MANAGER}.log"
        self.spawn([sys.executable, str(CODE / "core/bin/cos.py"), "restart",
                    *([name, *words] if name else ["--manager"]), "--session", session, "--when-idle",
                    "--detached"],
                   clean_env({"MANAGER_HOME": str(self.home)}, at=self.place), log)
        if part.resume:
            self.say(f"{label}: restarting once this turn has ended, on this conversation ({session}). "
                     f"End your turn now: in a few seconds the tab opens again, with a message saying "
                     f"so. Log: {log}")
        else:
            self.say(f"{label}: restarting once this turn has ended, AFRESH: its launcher won't resume "
                     f"(resume = false), so it comes back as a new session with its first message, "
                     f"without this conversation. Journal what the next session needs, then end your "
                     f"turn. Log: {log}")
        return 0

    def keep_place(self, ini: Initiative, part: Part, label: str, place: int) -> None:
        """Once Claude Code runs in the reopened tab, put the tab back where it was (the manager's:
        first). Checked again then, not only when the tab opened: a launcher can open or move tabs
        of its own while it starts, after start_tab's check has passed."""
        try:
            tab = self.herdr.snapshot().tab(ini.space, part.tab) if place else None
            if tab is not None:
                self.keep_first(ini, tab["id"], label, place)
        except HerdrError as exc:              # it runs: where its tab sits is not worth failing over
            self.say(f"{label}: it runs, but its tab could not be put back in place ({exc})")

    def start_claude(self, ini: Initiative, part: Part, argv: List[str],
                     task: Optional[str] = None) -> Tuple[bool, str]:
        """Open the part's tab and wait for its harness: (True, "") or (False,
        why). A launcher that exits (one that refuses --resume, say) leaves the tab's shell live,
        which Herdr counts as running, so a live terminal is not enough."""
        selected = "pi" if harness.wrapped(argv) else "claude"
        expected = harness.AGENT_NAMES[selected]
        deadline = self.clock() + CLAUDE_WAIT
        if not self.start_tab(ini, part, self.herdr.snapshot(), argv, task):
            return False, f"its program isn't running after {TAB_TIMEOUT} s"
        ended = 0
        while True:
            snap = self.herdr.snapshot()
            terms = snap.live_terminals(snap.tab(ini.space, part.tab))
            info = snap.live.get(terms[0]["terminal"], {}) if terms else {}
            agent = info.get("agent", CLAUDE)    # no `agent`: this Herdr can't tell
            if terms and (agent == expected or
                          (selected == "claude" and ini.name != "👑" and harness.is_agent(agent))):
                return True, ""
            # its launcher exited (it refused --resume, say): seen a few polls in a row
            ended = ended + 1 if terms and herdr_lib.launcher_ended(self.herdr, terms[0]["terminal"]) else 0
            if ended >= lifecycle.LAUNCHER_ENDED or self.clock() >= deadline:
                break
            self.sleep(self.poll)
        if not terms:
            return False, "its tab is gone or its program ended"
        program = "pi" if selected == "pi" else "Claude Code"
        why = (("its launcher exited: " if ended >= lifecycle.LAUNCHER_ENDED else "")
               + f"its terminal runs {info.get('agent') or 'no agent'}, not {program}")
        try:
            screen = [line.strip() for line in self.herdr.read(terms[0]["terminal"]).splitlines() if line.strip()]
        except HerdrError:
            screen = []
        return False, why + (f"; it shows: {' / '.join(screen[-SCREEN_LINES:])}" if screen else "")

    def restart_failed(self, name: Optional[str], part: Part, label: str, why: str) -> None:
        """Say it, and leave a line for the manager's signal watch: whoever asked for the restart may
        have ended its turn (the detached copy is nobody's), and the part is down until restarted."""
        again = f"cos run {name} {part.name}" if name else "cos start --manager (or the chip: Start manager)"
        self.say(f"{label}: the restart failed, it is down ({why}). Start it with: {again}")
        try:
            watch.drop(self.home / ".signals", watch.Signal(
                "restart_failed", f"{label}: cos restart left tab {part.tab} without a Claude session: {why}",
                again, tag=name or "", level=watch.IMPORTANT))
            self.say(f"{label}: told the manager's signal watch (restart_failed)")
        except (OSError, ValueError) as exc:
            self.say(f"{label}: could NOT tell the manager's signal watch: {exc}")

    def reload_status(self, name: str | None) -> int:
        """Show the last managed reload receipt for the selected scope."""
        return managed_reload.show_status(self, name or "")

    def restart_target(self, name: Optional[str], words: List[str]):
        """(initiative, part, argv without --resume, the session's home) of what restart acts on;
        None when it can't."""
        if any(w != ini_lib.MANAGER for w in words):
            self.say(f"cos: restart takes only the word {ini_lib.MANAGER}: other parts restart with "
                     "cos stop and cos run")
            return None
        if name is None:                      # the manager: as bin/manager starts it
            ini = Initiative("👑", self.home)
            ini.space, ini.folder = hub.MANAGER_SPACE, self.home
            part = Part(ini_lib.MANAGER)
            part.tab, part.folder, part.task = hub.MANAGER_TAB, self.home, MANAGER_TASK
            if layout.detect(self.home) == "legacy":
                part.task = MIGRATION_TASK
            return ini, part, ["claude", *hub.claude_args(self.home, at=self.place)], self.home
        ini = self.load(name)
        if ini is None:
            return None
        part = ini.parts.get(ini_lib.MANAGER)
        if part is None:
            self.say(f"cos: {name} has no manager part in initiative.toml: no initiative manager to restart")
            return None
        try:
            return ini, part, self.argv(ini, part), ini.notes
        except (OSError, ValueError) as exc:
            self.say(f"cos: {name}: {exc} (cos check {name})")
            return None

    def end_old_watch(self, home: Path, label: str, *, expected_pid: str | None = None) -> None:
        """A signal watch the closed session left running still holds its home's lock: the new
        session's watch would exit 3, and the old one's lines would go nowhere. Only that session
        runs its home's watch, so end the old classic watch. It saved its queue before it waited.
        Leave a hub watch or the bus service alone. The closed session's hub holds the lock until it
        has ended, and while it exits ps no longer shows what it was: wait for that one."""
        lock = home / ".signals" / "watch.lock"
        if not lock.is_file():
            return
        deadline = self.clock() + LOCK_WAIT
        while True:
            pid = _lock_holder(lock)
            if pid is None or (expected_pid is not None and pid != expected_pid):
                return                            # free: the old watch ended with its session
            args = _command_line(pid)
            if re.search(r"(?:^|[/\s])cos-(?:mcp|bus)\.py(?:\s|$)", args):
                return
            if "signals.py" in args:
                break
            if self.clock() >= deadline:
                self.say(f"{label}: something holds {lock} that isn't a signal watch; left it")
                return
            self.sleep(self.poll)
        try:
            os.kill(int(pid), signal.SIGTERM)
            self.say(f"{label}: ended the signal watch its old session left running (pid {pid})")
        except OSError:
            pass

    def wait_quiet(self, ini: Initiative, part: Part, label: str) -> None:
        """Until the agent in the tab has not been working for IDLE_SETTLE polls in a row (its turn
        has ended), it has gone, or IDLE_WAIT has passed."""
        deadline, quiet = self.clock() + IDLE_WAIT, 0
        while True:
            snap = self.herdr.snapshot()
            tab = snap.tab(ini.space, part.tab)
            if not snap.is_live(tab):
                return
            quiet = 0 if snap.working(tab) else quiet + 1
            if quiet >= IDLE_SETTLE:
                return
            if self.clock() >= deadline:
                self.say(f"{label}: still working after {IDLE_WAIT} s; restarting it as it asked")
                return
            self.sleep(self.poll)

    # --- stop ------------------------------------------------------------------------------

    def stop(self, name: str, words: List[str], force: bool = False) -> int:
        return winddown.stop(self, name, words, self.stop_run(force=force))

    def stop_run(self, *, force: bool, options: winddown.Options = winddown.DEFAULT_OPTIONS) -> winddown.Run:
        """Bind the command's runtime inputs to the stop registration."""
        return winddown.Run(options, force, lambda: hub.Spool(self.place.hub_dir), time.time)

    def stop_parts(self, ini: Initiative, names: list[str], *, force: bool) -> int:
        """Stop the selected parts in reverse order and report running dependents."""
        name = ini.name
        failed = False
        for pname in names:
            part = ini.parts[pname]
            try:
                ok = self.stop_part(ini, part, force)
            except HerdrError as exc:
                self.say(f"{name} {pname}: Herdr: {exc}")
                ok = False
            failed = failed or not ok
        try:
            snap = self.snapshot(ini, list(ini.parts.values()))
            for pname in names:
                still = [n for n in ini.needers(pname) if n not in names
                         and self.state(ini, ini.parts[n], snap)[0] == RUNNING]
                if still:
                    self.say(f"{name} {pname}: note: {', '.join(still)} need(s) it and still run(s)")
            self.close_stack_space(ini)
        except HerdrError:
            pass
        return 1 if failed else 0

    def close_stack_space(self, ini: Initiative) -> None:
        """A space its stack built, once every part is stopped and only idle shells are left: closed."""
        stack_space.close(self.herdr, ini, lambda p, snap: self.state(ini, p, snap)[0] == STOPPED, self.say)

    def stop_part(self, ini: Initiative, part: Part, force: bool) -> bool:
        if part.kind == "specialist":
            return standing.stop(self, ini, part, force=force)
        label = f"{ini.name} {part.name}"
        if not part.in_tab:
            if not self.up(part):
                self.say(f"{label}: not running")
                return True
            if not part.stop:
                self.say(f"{label}: it has no stop command in initiative.toml; stop it with its own CLI")
                return False
            self.say(f"{label}: stopping: {part.stop}")
            try:
                rc = subprocess.run(["/bin/sh", "-c", part.stop], cwd=str(part.folder),
                                    env=self.command_env(part), check=False,
                                    stdin=subprocess.DEVNULL, stdout=self.child_out,
                                    stderr=self.child_out).returncode
            except OSError as exc:
                self.say(f"{label}: could not run it: {exc}")
                return False
            deadline = self.clock() + STOP_WAIT
            while self.up(part):
                if self.clock() >= deadline:
                    self.say(f"{label}: still up {STOP_WAIT} s after its stop command (exit {rc})")
                    return False
                self.sleep(self.poll)
            self.say(f"{label}: stopped")
            return True
        if not self.herdr.available():
            self.say(f"{label}: herdr-app and hc aren't on PATH; can't close tab {part.tab}")
            return False
        if not self.bring_home(ini, part, label, "" if force else "--force closes it"):
            return False
        snap = self.herdr.snapshot()
        tab = snap.tab(ini.space, part.tab)
        if tab is None:
            self.say(f"{label}: not running")
            return True
        if snap.working(tab) and not force:
            self.say(f"{label}: its agent is working in tab {part.tab}; left it (--force closes it)")
            return False
        kept = self.close_tab(snap, tab, label)
        self.say(f"{label}: stopped" + ("" if kept else f" (closed tab {part.tab})"))
        return True

    # --- check -----------------------------------------------------------------------------

    def check(self, name: Optional[str]) -> int:
        names = [name] if name else ini_lib.names(self.home)
        try:
            inst = instance.load(self.home)
            defaults = [harness.resolve(inst, None, role, light=light) for role, light in
                        ((hub.INITIATIVE_MANAGER, False), (hub.AGENT, False), (hub.AGENT, True))]
            for choice in defaults if not names else ():
                harness.check(choice, Path.home(), clean_env())
        except (OSError, ValueError) as exc:
            self.say(f"cos: {self.home / 'manager.toml'}: {exc}")
            return 1
        if problems := _discovery.problems(self.home, CODE / "core" / "lib" / "checks", import_module, only=name):
            self.say("\n".join(f"cos: {problem}" for problem in problems))
            return 1
        if not names:
            self.say(f"cos: no initiative has an initiative.toml yet (in {self.home}/initiatives)")
            return 0
        bad = 0
        for n in names:
            ini = ini_lib.load(self.home, n)
            if ini.path.is_file():
                # The two roles opened by name also matter when there is no matching part.
                plans = [(hub.AGENT, False, ini.env), (hub.AGENT, True, ini.env)] if ini.launcher else []
                if ini_lib.MANAGER not in ini.parts:  # Attention can resume this role without a part.
                    plans.append((hub.INITIATIVE_MANAGER, False, ini.env))
                plans += [(p, False, p.env) for p in ini.parts.values() if p.kind == "agent"]
                for target, light, env in plans or [(hub.MANAGER, False, ini.env)]:
                    try:
                        choice = harness.resolve(inst, ini, target, light=light)
                        harness.check(choice, Path.home(), clean_env(env))
                    except (OSError, ValueError) as exc:
                        if str(exc) not in ini.problems:
                            ini.problem(str(exc))
            if not ini.problems:
                default = " ".join(ini.profiles.get(ini_lib.DEFAULT, [])) or "none (cos run needs words)"
                self.say(f"{n}: ok · parts: {', '.join(ini.parts)} · default: {default}")
                continue
            bad += 1
            self.say(f"{n}: {len(ini.problems)} problem(s) in {ini.path}:")
            for p in ini.problems:
                self.say(f"  - {p}")
        return 1 if bad + self.check_views() else 0

    def check_views(self) -> int:
        """Say what each space's [view] shows (core/lib/views/), or what is wrong; 1 when something is."""
        said, ok = views.summary(self.home, attention.herdr_home())
        for line in said:
            self.say(line)
        return 0 if ok else 1

    def show_chats(self, *, fix: bool = False) -> int:
        """Whether each manager has one chat tab; `fix` closes extra chats (never a terminal) (views.chats)."""
        found = views.collect(self.home, attention.herdr_home() / "mods")[0]
        said, code = views_chats.check(self.herdr, found, attention.herdr_home(), fix=fix, error=HerdrError)
        for line in said:
            self.say(line)
        return code

    def show_views(self, *, build: bool = False, chats: bool = False, fix: bool = False) -> int:
        """Say what each space's view shows; with `build`, put the views in Herdr's layout now.

        1 when a view or the layout has a problem. With `chats`, each manager's chat tab (show_chats).
        """
        if chats:
            return self.show_chats(fix=fix)
        bad = self.check_views()
        if not build:
            return bad
        said, built = views.build_said(self.home, attention.herdr_home())
        for line in said or (["views: the layout is up to date"] if built else []):
            self.say(line)
        self.ask_chats()      # bin/manager and an install build the views this way
        return 1 if bad or not built else 0

    # --- new -------------------------------------------------------------------------------

    def new(self, name: str, folder: Optional[str]) -> int:
        if not ini_lib.NAME.fullmatch(name):
            self.say(f"cos: {name!r}: use letters, digits, - and _ (it becomes initiatives/{name}/)")
            return 1
        notes = ini_lib.notes_folder(self.home, name)
        if (notes / ini_lib.FILE).exists():
            self.say(f"cos: {notes / ini_lib.FILE} is there already; nothing changed (cos check {name})")
            return 1
        own = Path(os.path.expanduser(folder)).resolve() if folder else None
        if own is not None and not own.is_dir():
            self.say(f"cos: --folder {own} is not a folder")
            return 1
        templates = CODE / "core" / "templates"
        values = {"Initiative": name[:1].upper() + name[1:], "name": name,
                  "path": str(own) if own else "none", "today": datetime.date.today().isoformat()}
        toml = (templates / "initiative.toml").read_text(encoding="utf-8").replace("{{name}}", name)
        toml = toml.replace("{{folder_line}}", f'folder = "{own}"' if own else
                            '# folder = "~/src/<it>"     # its own folder; default: this notes folder')
        files = {
            "charter.md": lambda: fill(templates / "charter.md", values),
            "state.md": lambda: fill(templates / "initiative-state.md", values),
            "playbook.md": lambda: (templates / "playbook.md").read_text(encoding="utf-8"),
            ini_lib.FILE: lambda: toml,
        }
        notes.mkdir(parents=True, exist_ok=True)
        added, kept = [], []
        for rel, make in files.items():
            path = notes / rel
            if path.exists():
                kept.append(rel)
                continue
            path.write_text(make(), encoding="utf-8")
            added.append(f"initiatives/{name}/{rel}")
        self.say(f"cos: {name} is set up in {notes}")
        self.say(f"  added: {', '.join(added)}")
        if kept:
            self.say(f"  kept as they were: {', '.join(kept)}")
        if self.herdr.available():
            try:
                if self.herdr.snapshot().space(name) is None:
                    self.herdr.do("space.new", {"name": name, "folder": str(own or notes),
                                                "tab": "term", "focus": False})
                    self.say(f"  opened the Herdr space {name} (a term tab in {own or notes})")
                else:
                    self.say(f"  the Herdr space {name} is open already")
            except HerdrError as exc:
                self.say(f"  the Herdr space: {exc}")
        self.say("Next: fill the charter, add the parts and a default profile to initiative.toml, "
                 f"then cos check {name}. Commit by name: git -C {self.home} add -- {' '.join(added)}")
        return 0


def below(away: dict) -> str:
    """Where Discuss put a part (attention.parked), in a few words."""
    if not away["space"]:
        return "moved out of its tab by Attention, in no tab now"
    return f"below an Attention item in {away['space']} / {away['tab']}"


def home_args(launcher: List[str], notes: Path) -> List[str]:
    """What an initiative manager needs from its home (`--add-dir`: its mission and skills;
    `--settings`: its agent, MANAGER_HOME and hook), when the home has its settings and the launcher
    doesn't give them already. `=`: Herdr appends the first message to argv."""
    settings = notes / ".claude" / "settings.json"
    if not settings.is_file():
        return []

    def has(option: str) -> bool:
        return any(a == option or a.startswith(option + "=") for a in launcher)

    return ([] if has("--add-dir") else [f"--add-dir={notes}"]) + \
           ([] if has("--settings") else [f"--settings={settings}"])


def fill(path: Path, values: dict) -> str:
    """The template with the values it knows filled; the other {{…}} are left for the manager."""
    text = path.read_text(encoding="utf-8")
    return re.sub(r"\{\{([^}]*)\}\}", lambda m: values.get(m.group(1), m.group(0)), text)


def detach(cmd: list[str], env: dict, log: Path) -> int:
    """Start cmd in a session of its own, its output in log: closing the tab it was started from
    (and the agent in it) doesn't end it. Its pid."""
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a", encoding="utf-8") as out:
        out.write(f"--- {datetime.datetime.now().isoformat(timespec='seconds')}: {shlex.join(cmd)}\n")
        out.flush()
        return subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                start_new_session=True, close_fds=True).pid


def _lock_holder(lock: Path) -> str | None:
    """The pid written in a lock file another process holds; None when nobody holds it."""
    with lock.open("a+") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.seek(0)
            return fh.read().strip()
    return None


def _command_line(pid: str) -> str:
    """What a process runs, as ps shows it: "" when it is gone or ps can't say."""
    if not pid.isdigit():
        return ""
    try:
        return subprocess.run(["ps", "-o", "args=", "-p", pid], capture_output=True, text=True, timeout=10,
                              check=False).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def manager_home(home: Path) -> Path:
    """The manager's home, also when $MANAGER_HOME names an initiative manager's (its shell's)."""
    try:
        inst = instance.load(home)
    except (OSError, ValueError):
        return home
    return inst.parent if inst.kind == "initiative" and inst.parent else home


def _layout_error(args: argparse.Namespace, home: Path) -> str:
    """Keep normal launch and setup out of a checkout. An old manager can still start its guide."""
    if args.cmd not in {"new", "run", "start", "restart", "profile", "context", "skills", "views"}:
        return ""
    portfolio = manager_home(home)
    try:
        kind = layout.check(portfolio, CODE)
    except (OSError, ValueError) as exc:
        return str(exc)
    if kind == "uninstalled" and portfolio.resolve() == CODE:
        return f"this is a framework checkout. {layout.INSTALL}"
    if kind == "legacy" and (args.cmd in {"new", "run"} or (args.cmd == "restart" and not args.manager)):
        return f"this combined manager needs migration. Follow /{layout.MIGRATION} first."
    return ""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="cos", description=__doc__.split("\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog="A word is a part or a profile in initiatives/<i>/initiative.toml.")
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="command")
    p = sub.add_parser("run", help="start the parts the words name (none: the default profile), only what isn't running")
    p.add_argument("initiative")
    p.add_argument("words", nargs="*", help="parts or profiles")
    p.add_argument("--light", action="store_true", help="only the parts named, not what they need (space_by's part only to build a missing space)")
    p = sub.add_parser("stop", help="stop the parts the words name (none: the default profile), last first")
    p.add_argument("initiative")
    p.add_argument("words", nargs="*", help="parts or profiles")
    p.add_argument("--force", action="store_true", help="close an agent's tab even while it is working")
    winddown.arguments(p)
    p = sub.add_parser("restart", help="close an initiative manager's tab (or the manager's) and open it "
                                       "again on the same conversation, with new tools and skills")
    p.add_argument("initiative", nargs="?")
    p.add_argument("words", nargs="*", help="manager (the one part restart takes; the default)")
    p.add_argument("--manager", action="store_true", help="the manager's own tab (👑 manager), not an initiative's")
    p.add_argument("--session", default="", help="the conversation to resume (default: the one its hub registered)")
    p.add_argument("--when-idle", action="store_true", help=f"wait until its turn has ended (at most {IDLE_WAIT} s)")
    p.add_argument("--force", action="store_true", help="restart it even while it is working")
    managed_reload.arguments(p)
    p.add_argument("--detached", action="store_true", help=argparse.SUPPRESS)   # a self-restart's copy
    p = sub.add_parser("start", help="start the manager when none runs: a fresh session, in the background")
    p.add_argument("--manager", action="store_true", required=True, help="the manager (initiatives: cos run)")
    p.add_argument("--status", action="store_true", help="say as JSON whether it runs, starts or is down")
    p.add_argument("--detached", action="store_true", help=argparse.SUPPRESS)   # the process that starts it
    p = sub.add_parser("status", help="what runs: every initiative, or one part by part")
    p.add_argument("initiative", nargs="?")
    p = sub.add_parser("new", help="scaffold initiatives/<i>/ (charter, state, initiative.toml) and its Herdr space")
    p.add_argument("initiative")
    p.add_argument("--folder", help="the initiative's own folder (default: none, its notes folder)")
    p = sub.add_parser("check", help="validate initiative.toml (every initiative's when no name)")
    p.add_argument("initiative", nargs="?")
    _views_parser(sub)
    command_discovery.register(CODE / "core" / "lib" / "commands", import_module, sub.add_parser)
    args = ap.parse_args(argv)
    home = paths.home(explicit=getattr(args, "home", None) or HOME, called=__file__)
    if reason := _layout_error(args, home):
        print(f"cos: {reason}", file=sys.stderr)
        return 1
    if hasattr(args, "extra_command"):
        return args.extra_command(args, CODE, home, sys.stdout, err=sys.stderr)
    return _run_builtin(ap, args, home)


def _start_or_restart(ap: argparse.ArgumentParser, args: argparse.Namespace, cos: Cos) -> int:
    """`cos start --manager` (core/lib/manager_start.py) and `cos restart`."""
    cos.detached = args.detached
    if args.cmd == "start" and args.status:
        print(json.dumps(manager_start.status(cos), ensure_ascii=False))
        return 0
    if args.cmd == "start":
        return manager_start.start(cos, [sys.executable, str(CODE / "core/bin/cos.py")])
    if bool(args.manager) == bool(args.initiative):
        ap.error("restart: name an initiative, or --manager for the manager's own tab")
    result = managed_reload.cli(ap, args, cos, os.environ)
    if result is not None:
        return result
    mark = manager_start.marked if args.manager and args.detached else None   # the chip shows it
    with mark(manager_start.folder(cos.place), os.getpid()) if mark else contextlib.nullcontext():
        return cos.restart(None if args.manager else args.initiative, args.words, args.session,
                           args.when_idle, args.force)


def _run_builtin(ap: argparse.ArgumentParser, args: argparse.Namespace, home: Path) -> int:
    cos = Cos(manager_home(home), me=os.environ.get("HC_TERMINAL_ID", ""))
    if args.cmd == "run":
        return cos.run(args.initiative, args.words, light=args.light)
    if args.cmd == "stop":
        return winddown.from_cli(cos, args, cos.stop_run(
            force=args.force, options=winddown.Options(args.now, args.timeout, args.close_space)))
    if args.cmd in ("start", "restart"):
        return _start_or_restart(ap, args, cos)
    if args.cmd == "status":
        return cos.status(args.initiative)
    if args.cmd == "new":
        return cos.new(args.initiative, args.folder)
    views_cmd = args.cmd == "views"
    return cos.show_views(build=args.build, chats=args.chats, fix=args.fix) if views_cmd else cos.check(args.initiative)


def _views_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """`cos views`: the views, and with --chats, each manager's one chat tab."""
    p = sub.add_parser("views", help="what each space's [view] shows (docs/design/views.md)")
    p.add_argument("--build", action="store_true", help="put every view in Herdr's views layout now")
    p.add_argument("--chats", action="store_true",
                   help="whether each manager has one chat tab (a dry run: what --fix would change)")
    p.add_argument("--fix", action="store_true", help="with --chats: close the extra chats, ask for a missing one")


if __name__ == "__main__":
    sys.exit(main())
