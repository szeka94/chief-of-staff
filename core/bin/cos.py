#!/usr/bin/env python3
"""cos: start, stop and look at an initiative, the same words everywhere.

    cos run <i> [word…]        start the parts the words name (no words: the default profile);
                               only what isn't running, each part's needs first (--light: only
                               the parts named, not what they need, and the space_by part only
                               when the space isn't open; Discuss starts a stopped initiative
                               manager so)
    cos stop <i> [word…] [--force]
                               stop them, last first (no words: the default profile); a working
                               agent's tab only with --force
    cos restart <i> [manager]  close <i>'s initiative manager's tab and open it again on the same
                               conversation (--manager: the manager's own tab), so it has the
                               hub's new tools and the current skills; run from inside that
                               session, it waits until the session's turn has ended
    cos status [<i>]           what runs: one line per initiative, or part by part
    cos new <i> [--folder F]   scaffold initiatives/<i>/ (charter, state, initiative.toml) and its space
    cos check [<i>]            validate initiative.toml (every initiative's when no name)
    cos mcp install [--check]  add the MCP guard hook to ~/.claude/settings.json, showing the change
                               (--check: only say whether it is there and current)

A word is a part or a profile from initiatives/<i>/initiative.toml (docs/design/cos-cli.md has the
schema). The manager's home is found from this file's place, or $MANAGER_HOME. A part Discuss moved
below an Attention item counts as running; stop and restart send it home first.
"""

from __future__ import annotations

import argparse
import datetime
import difflib
import fcntl
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Optional, Tuple

CODE = Path(os.path.abspath(__file__)).resolve().parents[2]      # this checkout: libs, templates
HOME = Path(os.environ.get("MANAGER_HOME") or CODE)              # the manager's home: initiatives/
sys.path.insert(0, str(CODE / "core" / "lib"))

import attention  # noqa: E402
import hub  # noqa: E402
import initiative as ini_lib  # noqa: E402
import instance  # noqa: E402
import mcp_scope  # noqa: E402
import watch  # noqa: E402
from herdr import Herdr, HerdrError, Snapshot, clean_env, pass_channels_warning  # noqa: E402
from initiative import Initiative, Part  # noqa: E402

UP_TIMEOUT = 10          # seconds an `up` check may take
TAB_TIMEOUT = 15         # seconds a new tab's program has to show up live
STOP_WAIT = 30           # seconds `up` has to fail after `stop`
CONFIRM_WAIT = 30        # seconds an initiative manager's tab has to show the hub's channels warning
FIRST_SETTLE = 3         # seconds the manager's tab must stay first before cos stops watching the order
FIRST_TIMEOUT = 30       # seconds cos keeps moving it back to the front
IDLE_WAIT = 300          # seconds `restart --when-idle` waits for the agent's turn to end
IDLE_SETTLE = 2          # polls in a row the agent must be seen not working
CLAUDE_WAIT = 60         # seconds a restarted tab has to run Claude Code (hc ls: its agent)
CLAUDE = "claude-code"   # what hc calls a terminal running Claude Code; a shell is "zsh", "bash"…
SCREEN_LINES = 3         # the tab's last lines a failed restart reports
RESUMED = ("cos restart: this session was closed and opened again on the same conversation, so it "
           "has the hub's tools and the skills as they are now. Arm the signal watch again (the "
           "signals skill), journal the restart, and carry on where you left off.")
RESUMED_PLAIN = "cos restart: this session was closed and opened again on the same conversation. Carry on."
MANAGER_TASK = "Load the session-start skill and follow it."     # as bin/manager starts it
RUNNING, STOPPED, UNKNOWN = "running", "stopped", "unknown"


class Cos:
    def __init__(self, home: Path, herdr=None, out=None, child_out=None, sleep=time.sleep,
                 clock=time.monotonic, poll: float = 1.0, me: str = "", spawn=None,
                 proc: Path = Path("/proc")) -> None:
        self.home, self.herdr = home, herdr if herdr is not None else Herdr()
        self.me = me                         # the Herdr terminal cos runs in, if any (HC_TERMINAL_ID)
        self.spawn = spawn or detach         # starts the restart that outlives this session
        self.proc = proc                     # where the session lookup reads processes (Linux)
        self.out = out or sys.stdout
        self.child_out = child_out           # where commands print (None: this terminal)
        self.sleep, self.clock, self.poll = sleep, clock, poll

    def say(self, text: str = "") -> None:
        print(text, file=self.out, flush=True)

    # --- reading state ---------------------------------------------------------------------

    def snapshot(self, ini: Initiative, parts: List[Part]) -> Optional[Snapshot]:
        """The window, when any of the parts lives in a tab; None without Herdr."""
        if not any(p.in_tab for p in parts) or not self.herdr.available():
            return None
        return self.herdr.snapshot()

    def up(self, part: Part) -> bool:
        try:
            return subprocess.run(part.up, shell=True, cwd=str(part.folder), env=clean_env(part.env),
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, timeout=UP_TIMEOUT).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False

    def state(self, ini: Initiative, part: Part, snap: Optional[Snapshot]) -> Tuple[str, str]:
        """(running | stopped | unknown, a few words on why)."""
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
        if busy and away["status"] == "working" and away["terminal"] != self.me:
            self.say(f"{label}: its agent is working {below(away)}; left it ({busy})")
            return False
        try:
            attention.send_back(self.herdr, away["terminal"], self.sleep, self.clock)
        except HerdrError as exc:
            self.say(f"{label}: it is {below(away)} and didn't go back to tab {part.tab} ({exc}); "
                     f"nothing done. End the discussion in the Attention pane, then try again")
            return False
        found = attention.locate(self.herdr.snapshot().spaces, away["terminal"])
        if not found or found[0].get("name") != ini.space or found[1].get("name") != part.tab:
            self.say(f"{label}: it was {below(away)} and didn't come back to tab {part.tab} in the "
                     f"{ini.space} space; nothing done")
            return False
        self.say(f"{label}: it was {below(away)}; sent it back to tab {part.tab} first")
        return True

    def load(self, name: str) -> Optional[Initiative]:
        ini = ini_lib.load(self.home, name)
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
        names = ini_lib.names(self.home)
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
            ini = ini_lib.load(self.home, n)
            if ini.problems:
                self.say(f"{n:<{width}}  {len(ini.problems)} problem(s) in initiative.toml: cos check {n}")
                continue
            states = {p.name: self.state(ini, p, snap)[0] for p in ini.parts.values()}
            running = [p for p, s in states.items() if s == RUNNING]
            space = "" if snap is None else (" · space open" if snap.space(ini.space) else "")
            self.say(f"{n:<{width}}  {len(running)}/{len(states)} running"
                     + (f" ({', '.join(running)})" if running else "") + space)
        return 0

    def status_one(self, name: str) -> int:
        ini = ini_lib.load(self.home, name)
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
            self.say(f"  {part.name:<{width}}  {state:<8} {part.kind}, {why}")
        if snap is not None and snap.space(ini.space):
            ours = {p.tab for p in ini.parts.values() if p.in_tab}
            others = [t.get("name") or "?" for t in snap.space(ini.space).get("tabs", [])
                      if t.get("name") not in ours]
            if others:
                self.say(f"  other tabs (not parts; cos leaves them alone): {', '.join(others)}")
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
            try:
                snap = self.snapshot(ini, [part])
                state, why = self.state(ini, part, snap)
                if state == RUNNING:
                    self.say(f"{name} {part.name}: already running ({why})")
                    continue
                if state == UNKNOWN:
                    self.say(f"{name} {part.name}: not started, it may be running: {why}")
                    failed.append(part.name)
                    continue
                ok = self.start_tab(ini, part, snap) if part.in_tab else self.start_command(name, part)
            except HerdrError as exc:
                self.say(f"{name} {part.name}: Herdr: {exc}")
                ok = False
            if not ok:
                failed.append(part.name)
        return 1 if failed else 0

    def start_command(self, name: str, part: Part) -> bool:
        self.say(f"{name} {part.name}: starting: {part.run}")
        try:
            rc = subprocess.run(part.run, shell=True, cwd=str(part.folder), env=clean_env(part.env),
                                stdin=subprocess.DEVNULL, stdout=self.child_out,
                                stderr=self.child_out).returncode
        except OSError as exc:
            self.say(f"{name} {part.name}: could not run it: {exc}")
            return False
        if rc != 0:
            self.say(f"{name} {part.name}: the command exited {rc}")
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
        env = [f"{k}={v}" for k, v in part.env.items()]
        if part.kind == "command":
            cmd = ["sh", "-c", part.run]
        else:
            cmd = shlex.split(part.launcher)
            servers = {s: ini.mcp[s] for s in part.mcp if s in ini.mcp}
            if servers:   # `=`: the option takes a list, and Herdr appends the first message to argv
                cmd.append("--mcp-config=" + json.dumps({"mcpServers": servers}, separators=(",", ":")))
            if part.name == ini_lib.MANAGER:
                cmd += home_args(cmd, ini.notes)
                cmd += hub.claude_args(ini.notes)  # it talks to the manager through the hub
            cmd += mcp_scope.hide_args(self.home, ini.name)   # the scoped MCP tools it may not use, removed
        return (["env"] + env + cmd) if env else cmd

    def start_tab(self, ini: Initiative, part: Part, snap: Snapshot, argv: Optional[List[str]] = None,
                  task: Optional[str] = None) -> bool:
        label = f"{ini.name} {part.name}"
        old = snap.tab(ini.space, part.tab)
        if old is not None:                       # its program ended: the tab is ours, by name
            self.herdr.do("tab.close", {"id": old["id"], "confirmed": True})
            snap = self.herdr.snapshot()          # its space is gone too if that was its last tab
        spec = {"name": part.tab, "folder": str(part.folder), "argv": argv or self.argv(ini, part), "focus": False}
        task = part.first_message() if task is None else task
        if task:
            spec["task"] = task
        space = snap.space(ini.space)
        if space is None and ini.space_by:
            space = self.space_from_maker(ini, label)
            if space is None:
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
            if snap.is_live(tab):
                break
            if self.clock() >= deadline:
                self.say(f"{label}: tab {part.tab} opened, but its program isn't running "
                         f"after {TAB_TIMEOUT} s (look at the tab)")
                return False
            self.sleep(self.poll)
        if any(a == hub.CHANNELS for a in spec["argv"]):      # the hub's channel: pass its startup warning
            address = snap.live_terminals(tab)[0]["terminal"]
            if pass_channels_warning(self.herdr, address, CONFIRM_WAIT, self.sleep, self.clock,
                                     self.poll) == "trust":
                self.say(f"{label}: tab {part.tab} asks whether to trust {part.folder}: the owner answers that")
        if part.name == ini_lib.MANAGER and space is not None:
            self.keep_first(ini, tab["id"], label)
        self.say(f"{label}: running (tab {part.tab})")
        return True

    def twin_space(self, ini: Initiative, snap: Snapshot) -> Optional[dict]:
        """A space open on the initiative's folder under another name: most likely a stack CLI
        built it. cos then makes no second space beside it, and says what to set instead."""
        mine = os.path.realpath(ini.folder)
        twin = next((s for s in snap.spaces if s.get("name") != ini.space and s.get("folder")
                     and os.path.realpath(s["folder"]) == mine), None)
        if twin is not None:
            makers = [p.name for p in ini.parts.values() if not p.in_tab]
            by = makers[0] if len(makers) == 1 else "<the part whose command builds it>"
            self.say(f"{ini.name}: space {twin.get('name')} is already open on {ini.folder}, so cos "
                     f"makes no second space {ini.space}. If a stack CLI builds it, set "
                     f'space = "{twin.get("name")}" and space_by = "{by}" in initiative.toml')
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
        if state != RUNNING and not self.start_command(ini.name, maker):
            return None
        space = self.herdr.snapshot().space(ini.space)
        if space is None:
            self.say(f"{label}: {ini.space_by} runs, but there is no space {ini.space}: cos doesn't "
                     f"make it (space_by); check what {maker.run!r} builds")
        return space

    # --- restart ---------------------------------------------------------------------------

    def restart(self, name: Optional[str], words: List[str], session: str = "", when_idle: bool = False,
                force: bool = False) -> int:
        """Close an initiative manager's tab (name None: the manager's) and open it again with
        `--resume <session>`, so it comes back with new tools and skills, and its context.

        The session id is the one its hub registered on its terminal (`cos.session`), or --session.
        Run from inside that very session (its terminal is `me`), the restart would kill its own
        caller mid-call: it starts a copy of itself detached instead, which waits until the
        session's turn has ended (--when-idle) and then restarts it."""
        target = self.restart_target(name, words)
        if target is None:
            return 1
        ini, part, argv, home = target
        label = f"{ini.name} {part.name}"
        if not self.herdr.available():
            self.say(f"{label}: herdr-app and hc aren't on PATH; it runs in a Herdr tab")
            return 1
        if not self.bring_home(ini, part, label, "" if when_idle or force else
                               "--when-idle waits, --force restarts it now"):
            return 1
        snap = self.herdr.snapshot()
        tab = snap.tab(ini.space, part.tab)
        terms = snap.live_terminals(tab)
        term = terms[0]["terminal"] if terms else ""
        if not term and name is None:
            self.say(f"{label}: not running in the {ini.space} space's {part.tab} tab. In a terminal, "
                     "exit it and run `manager --resume <its session id>` there")
            return 1
        if term and term == self.me and not when_idle:
            session = session or os.environ.get("CLAUDE_CODE_SESSION_ID", "")
            if not session:
                self.say(f"{label}: no session id (CLAUDE_CODE_SESSION_ID) to resume; nothing done")
                return 1
            cmd = [sys.executable, str(CODE / "core" / "bin" / "cos.py"), "restart"]
            cmd += [name, *words] if name else ["--manager"]
            log = instance.hub_dir() / "restart" / f"{name or ini_lib.MANAGER}.log"
            self.spawn(cmd + ["--session", session, "--when-idle"], clean_env({"MANAGER_HOME": str(self.home)}), log)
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
        if term and not session:
            session = self.herdr.labeled().get(term, {}).get("cos.session", "")
        if term and not session:              # its hub started before it registered one
            session, why = session_from_proc(term, self.proc)
            if not session:
                self.say(f"{label}: its hub registered no session id (it started before cos restart "
                         f"existed), and {why}, so cos can't resume it. From inside it, `cos restart` "
                         f"knows its own; --session <id> gives one; or `cos stop` and `cos run` start "
                         f"it afresh")
                return 1
            self.say(f"{label}: its hub registered no session id; its cos-mcp process says {session}")
        if term and when_idle:
            self.wait_quiet(ini, part, label)
        elif term and snap.working(tab) and not force:
            self.say(f"{label}: its agent is working in tab {part.tab}; left it (--when-idle waits, "
                     f"--force restarts it now)")
            return 1
        snap = self.herdr.snapshot()
        tab = snap.tab(ini.space, part.tab)
        place = 1 if part.name == ini_lib.MANAGER else 0      # where it comes back: the manager's first
        if tab is not None:
            if not place:
                ids = [t.get("id") for t in (snap.space(ini.space) or {}).get("tabs", [])]
                place = ids.index(tab["id"]) + 1
            self.herdr.do("tab.close", {"id": tab["id"], "confirmed": True})
            self.say(f"{label}: closed tab {part.tab}")
        self.end_old_watch(home, label)
        if not session:
            self.say(f"{label}: not running; starting it afresh")
        elif not part.resume:
            self.say(f"{label}: its launcher won't resume a conversation (resume = false in "
                     f"initiative.toml): starting it afresh, NOT on {session}, with its first message")
        else:
            self.say(f"{label}: resuming conversation {session}")
            # Arming the watch and journaling are for a session whose home says where it is (its
            # settings set MANAGER_HOME). One without would look for a home and find the wrong one.
            resumed = RESUMED if (home / ".claude" / "settings.json").is_file() else RESUMED_PLAIN
            ok, why = self.start_claude(ini, part, argv + [f"--resume={session}"], resumed)
            if ok:
                self.keep_place(ini, part, label, place)
                return 0
            self.say(f"{label}: it didn't come back on its conversation ({why}); starting it afresh, "
                     f"NOT on {session}, with its first message. If its launcher refuses --resume, "
                     f"set resume = false on parts.{part.name} in initiative.toml")
        ok, why = self.start_claude(ini, part, argv)
        if ok:
            self.keep_place(ini, part, label, place)
            if session:
                self.say(f"{label}: came back fresh, not resumed: its old conversation is {session}")
            return 0
        self.restart_failed(name, part, label, why)
        return 1

    def keep_place(self, ini: Initiative, part: Part, label: str, place: int) -> None:
        """Once Claude Code runs in the reopened tab, put the tab back where it was (the manager's:
        first). Checked again then, not only when the tab opened: a launcher can open or move tabs
        of its own while it starts, after start_tab's check has passed."""
        tab = self.herdr.snapshot().tab(ini.space, part.tab) if place else None
        if tab is not None:
            self.keep_first(ini, tab["id"], label, place)

    def start_claude(self, ini: Initiative, part: Part, argv: List[str],
                     task: Optional[str] = None) -> Tuple[bool, str]:
        """Open the part's tab and wait until its terminal runs Claude Code: (True, "") or (False,
        why). A launcher that exits (one that refuses --resume, say) leaves the tab's shell live,
        which Herdr counts as running, so a live terminal is not enough."""
        deadline = self.clock() + CLAUDE_WAIT
        if not self.start_tab(ini, part, self.herdr.snapshot(), argv, task):
            return False, f"its program isn't running after {TAB_TIMEOUT} s"
        while True:
            snap = self.herdr.snapshot()
            terms = snap.live_terminals(snap.tab(ini.space, part.tab))
            info = snap.live.get(terms[0]["terminal"], {}) if terms else {}
            if terms and info.get("agent", CLAUDE) == CLAUDE:    # no `agent`: this Herdr can't tell
                return True, ""
            if self.clock() >= deadline:
                break
            self.sleep(self.poll)
        if not terms:
            return False, "its tab is gone or its program ended"
        why = f"its terminal runs {info.get('agent') or 'no agent'}, not Claude Code"
        try:
            screen = [line.strip() for line in self.herdr.read(terms[0]["terminal"]).splitlines() if line.strip()]
        except HerdrError:
            screen = []
        return False, why + (f"; it shows: {' / '.join(screen[-SCREEN_LINES:])}" if screen else "")

    def restart_failed(self, name: Optional[str], part: Part, label: str, why: str) -> None:
        """Say it, and leave a line for the manager's signal watch: whoever asked for the restart may
        have ended its turn (the detached copy is nobody's), and the part is down until restarted."""
        again = f"cos run {name} {part.name}" if name else "start it again: bin/manager in its home"
        self.say(f"{label}: the restart failed, it is down ({why}). Start it with: {again}")
        try:
            watch.drop(self.home / ".signals", watch.Signal(
                "restart_failed", f"{label}: cos restart left tab {part.tab} without a Claude session: {why}",
                again, tag=name or "", level=watch.IMPORTANT))
            self.say(f"{label}: told the manager's signal watch (restart_failed)")
        except (OSError, ValueError) as exc:
            self.say(f"{label}: could NOT tell the manager's signal watch: {exc}")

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
            return ini, part, ["claude"] + hub.claude_args(self.home), self.home
        ini = self.load(name)
        if ini is None:
            return None
        part = ini.parts.get(ini_lib.MANAGER)
        if part is None:
            self.say(f"cos: {name} has no manager part in initiative.toml: no initiative manager to restart")
            return None
        return ini, part, self.argv(ini, part), ini.notes

    def end_old_watch(self, home: Path, label: str) -> None:
        """A signal watch the closed session left running still holds its home's lock: the new
        session's watch would exit 3, and the old one's lines would go nowhere. Only that session
        runs its home's watch, so the one holding the lock now is the old one: end it. It saved its
        queue before it waited, so nothing is lost."""
        lock = home / ".signals" / "watch.lock"
        if not lock.is_file():
            return
        with open(lock, "a+") as fh:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return                            # nobody holds it: the old watch ended with its session
            except OSError:
                pass
            fh.seek(0)
            pid = fh.read().strip()
        try:
            args = subprocess.run(["ps", "-o", "args=", "-p", pid], capture_output=True, text=True,
                                  timeout=10).stdout if pid.isdigit() else ""
        except (OSError, subprocess.TimeoutExpired):
            args = ""
        if "signals.py" not in args:
            self.say(f"{label}: something holds {lock} that isn't a signal watch; left it")
            return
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
        ini = self.load(name)
        if ini is None:
            return 1
        try:
            names = list(reversed(ini.words(words)))
        except ValueError as exc:
            self.say(f"cos: {exc}")
            return 1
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
        except HerdrError:
            pass
        return 1 if failed else 0

    def stop_part(self, ini: Initiative, part: Part, force: bool) -> bool:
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
                rc = subprocess.run(part.stop, shell=True, cwd=str(part.folder), env=clean_env(part.env),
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
        self.herdr.do("tab.close", {"id": tab["id"], "confirmed": True})
        self.say(f"{label}: stopped (closed tab {part.tab})")
        return True

    # --- check -----------------------------------------------------------------------------

    def check(self, name: Optional[str]) -> int:
        bad = 0
        scoped = mcp_scope.problems(self.home) if (self.home / "manager.toml").is_file() else []
        if scoped:                     # the scoped MCP servers (guide section 16): only when listed
            bad += 1
            self.say(f"manager.toml [{mcp_scope.SECTION}]: {len(scoped)} problem(s):")
            for p in scoped:
                self.say(f"  - {p}")
        names = [name] if name else ini_lib.names(self.home)
        if not names:
            self.say(f"cos: no initiative has an initiative.toml yet (in {self.home}/initiatives)")
            return 1 if bad else 0
        for n in names:
            ini = ini_lib.load(self.home, n)
            if not ini.problems:
                default = " ".join(ini.profiles.get(ini_lib.DEFAULT, [])) or "none (cos run needs words)"
                self.say(f"{n}: ok · parts: {', '.join(ini.parts)} · default: {default}")
                continue
            bad += 1
            self.say(f"{n}: {len(ini.problems)} problem(s) in {ini.path}:")
            for p in ini.problems:
                self.say(f"  - {p}")
        return 1 if bad else 0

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
        toml = (templates / "initiative.toml").read_text(encoding="utf-8")
        toml = toml.replace("{{name}}", name)
        toml = toml.replace("{{folder_line}}", f'folder = "{own}"' if own else
                            '# folder = "~/src/<it>"     # its own folder; default: this notes folder')
        files = {
            "charter.md": lambda: fill(templates / "charter.md", values),
            "state.md": lambda: fill(templates / "initiative-state.md", values),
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


def session_from_proc(terminal: str, proc: Path) -> Tuple[str, str]:
    """(the session id, "") of the Claude Code session in `terminal`, read from its hub's process,
    or ("", why not). A hub that started before it labelled its terminal with `cos.session` still
    has the id: Claude Code gives its MCP servers CLAUDE_CODE_SESSION_ID, and Herdr gives every
    process in the terminal HC_TERMINAL_ID. Linux only (/proc)."""
    if not proc.is_dir():
        return "", f"this system has no {proc} to find it in"
    found = set()
    for pid in proc.iterdir():
        if not pid.name.isdigit():
            continue
        try:
            if b"cos-mcp.py" not in (pid / "cmdline").read_bytes():
                continue
            env = dict(item.split(b"=", 1) for item in (pid / "environ").read_bytes().split(b"\0")
                       if b"=" in item)
        except OSError:                       # gone, or not ours to read
            continue
        if env.get(b"HC_TERMINAL_ID", b"").decode() == terminal and env.get(b"CLAUDE_CODE_SESSION_ID"):
            found.add(env[b"CLAUDE_CODE_SESSION_ID"].decode())
    if len(found) == 1:
        return found.pop(), ""
    if found:
        return "", f"its terminal's cos-mcp processes name {len(found)} sessions ({', '.join(sorted(found))})"
    return "", f"no cos-mcp process of terminal {terminal} has a CLAUDE_CODE_SESSION_ID"


def detach(cmd: List[str], env: dict, log: Path) -> None:
    """Start cmd in a session of its own, its output in log: closing the tab it was started from
    (and the agent in it) doesn't end it."""
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a", encoding="utf-8") as out:
        out.write(f"--- {datetime.datetime.now().isoformat(timespec='seconds')}: {shlex.join(cmd)}\n")
        out.flush()
        subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                         start_new_session=True, close_fds=True)


def mcp_install(home: Path, path: Path, check: bool, out) -> int:
    """Put the MCP guard hook in the owner's settings (once, replacing an older copy), showing the
    change; with check, only say whether it is there as it should be now."""
    try:
        config = mcp_scope.load(home)
    except mcp_scope.ConfigError as exc:
        print(f"cos mcp: {exc}", file=out)
        return 1
    try:
        text = path.read_text(encoding="utf-8") if path.exists() else "{}"
        settings = json.loads(text or "{}")
        if not isinstance(settings, dict):
            raise ValueError("not a JSON object")
    except (OSError, ValueError) as exc:
        print(f"cos mcp: {path} can't be read ({exc}); left it as it is", file=out)
        return 1
    want = mcp_scope.hook_entry(home, config) if config.scoped else None
    wrong = mcp_scope.installed(settings, want)
    if check:
        if not wrong:
            print(f"cos mcp: installed in {path}" if want else
                  f"cos mcp: manager.toml scopes no MCP server, and no hook is installed", file=out)
        else:
            print(f"cos mcp: {wrong} ({path})", file=out)
        return 1 if wrong else 0
    if want is None:
        print(f"cos mcp: manager.toml scopes no MCP server ([{mcp_scope.SECTION}]), so there is nothing "
              "to install (guide section 16)", file=out)
        return 1
    if not wrong:
        print(f"cos mcp: already installed in {path}; nothing changed", file=out)
        return 0
    new = json.dumps(mcp_scope.with_hook(settings, want), indent=2, ensure_ascii=False) + "\n"
    old = text if path.exists() else ""
    out.writelines(difflib.unified_diff(old.splitlines(True), new.splitlines(True), str(path), str(path)))
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".cos-tmp")
    tmp.write_text(new, encoding="utf-8")
    os.replace(tmp, path)
    print(f"cos mcp: installed in {path}. Sessions started from now on run it before every call to "
          f"{', '.join(sorted(config.scoped))}.", file=out)
    return 0


def manager_home(home: Path) -> Path:
    """The manager's home, also when $MANAGER_HOME names an initiative manager's (its shell's)."""
    try:
        inst = instance.load(home)
    except (OSError, ValueError):
        return home
    return inst.parent if inst.kind == "initiative" and inst.parent else home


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
    p = sub.add_parser("restart", help="close an initiative manager's tab (or the manager's) and open it "
                                       "again on the same conversation, with new tools and skills")
    p.add_argument("initiative", nargs="?")
    p.add_argument("words", nargs="*", help="manager (the one part restart takes; the default)")
    p.add_argument("--manager", action="store_true", help="the manager's own tab (👑 manager), not an initiative's")
    p.add_argument("--session", default="", help="the conversation to resume (default: the one its hub registered)")
    p.add_argument("--when-idle", action="store_true", help=f"wait until its turn has ended (at most {IDLE_WAIT} s)")
    p.add_argument("--force", action="store_true", help="restart it even while it is working")
    p = sub.add_parser("status", help="what runs: every initiative, or one part by part")
    p.add_argument("initiative", nargs="?")
    p = sub.add_parser("new", help="scaffold initiatives/<i>/ (charter, state, initiative.toml) and its Herdr space")
    p.add_argument("initiative")
    p.add_argument("--folder", help="the initiative's own folder (default: none, its notes folder)")
    p = sub.add_parser("check", help="validate initiative.toml (every initiative's when no name)")
    p.add_argument("initiative", nargs="?")
    p = sub.add_parser("mcp", help="the MCP guard hook in ~/.claude/settings.json (docs/design/mcp-scoping.md)")
    p.add_argument("action", choices=["install"])
    p.add_argument("--check", action="store_true", help="only say whether it is installed and current; exit 1 if not")
    args = ap.parse_args(argv)
    if args.cmd == "mcp":
        return mcp_install(manager_home(HOME), mcp_scope.settings_path(), args.check, sys.stdout)
    cos = Cos(manager_home(HOME), me=os.environ.get("HC_TERMINAL_ID", ""))
    if args.cmd == "run":
        return cos.run(args.initiative, args.words, light=args.light)
    if args.cmd == "stop":
        return cos.stop(args.initiative, args.words, args.force)
    if args.cmd == "restart":
        if bool(args.manager) == bool(args.initiative):
            ap.error("restart: name an initiative, or --manager for the manager's own tab")
        return cos.restart(None if args.manager else args.initiative, args.words, args.session,
                           args.when_idle, args.force)
    if args.cmd == "status":
        return cos.status(args.initiative)
    if args.cmd == "new":
        return cos.new(args.initiative, args.folder)
    return cos.check(args.initiative)


if __name__ == "__main__":
    sys.exit(main())
