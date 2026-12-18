"""The hub: which agents there are, who may message whom, and how a message reaches a session.

**Agents.** Every agent is a live Herdr terminal running a coding agent; its id is the terminal's
address (`t1x2`, what Herdr puts in `HC_TERMINAL_ID`). The **registry** is Herdr's own labels on
those terminals: each `cos` MCP server (core/bin/cos-mcp.py) labels its session's terminal when it
starts (`cos=1`, `cos.role`, `cos.initiative`, `cos.hub`, `cos.pid`, `cos.opened_by`, and
`cos.session`, the session id that `cos restart` resumes) and clears them when it ends,
so the registry lives and dies with the terminals. An agent that never loaded the hub (a ticket
agent a project's loop started) is still found, from where it runs:

    manager              the "manager" tab of the "👑 manager" space
    initiative-manager   the `manager` part's tab in an initiative's space
    agent                opened through the hub (`open_agent`), by the agent in cos.opened_by
    ticket-agent         any other agent of an initiative: in its space, or in a space of its own
                         that is in the initiative's folder (a ticket run on its worktree)
    other                an agent outside every initiative

**Which initiative** (Folders): a space named as an initiative's space is that initiative's. Any
other space is an initiative's when its folder (its first terminal's working folder, else the folder
it was opened in) is in the initiative's `folder` or one of its `repos`, or is a git worktree of a
repository there: the worktree's git common dir is in that folder, or is the common dir of the
checkout the folder is. So a ticket run in its own space, on a worktree anywhere, still belongs to
its initiative. The deepest folder wins when two initiatives' folders hold the same place.

**Who may message whom** (may_message): the manager, anyone; an initiative manager, the manager
and every agent of its initiative; an agent opened through the hub, the manager, its initiative
manager and whoever opened it; a ticket agent, the manager and its initiative manager; an agent
outside every initiative, the manager. A message says how to answer only when its receiver may.
`list_agents` shows exactly the agents one may message.

**Delivery.** Every message is a file in the spool (`$XDG_RUNTIME_DIR/cos-hub/mail/<id>/`), so it
is never lost to a busy or blocked receiver:

- a receiver whose hub listens on a channel (`cos.hub=channel`, its server's pid alive): its own
  server pushes it in as a Claude Code channel message (`notifications/claude/channel`), which
  wakes an idle session;
- any other receiver: it is typed into its terminal (`hc send`: pasted, then Enter). Herdr waits
  for the owner's unfinished draft and never types into a dialog; a blocked receiver gets it on a
  later try. Every live hub server tries, each message is claimed by one (a rename), and a
  receiver that has gone is reported back to the sender.

The mailbox files (docs/GUIDE.md section 12) stay the record between the manager and an initiative
manager; one written by hand is delivered too, once (the ledger in the spool). An initiative
manager's `report` is the exception (instance.QUEUED): low priority, it is filed and never pushed,
and the manager's signal watch brings it in with its next wake or briefing.

    python3 core/lib/hub.py args <home>          the claude arguments, one per line (bin/manager)
    python3 core/lib/hub.py confirm <terminal>   pass the channels warning in that terminal

The arguments are written with `=`: each option takes a list, and Herdr appends a tab's first
message to its argv. The channels option shows a warning when the session starts; its default
answer goes on, so one Enter passes it (herdr.pass_channels_warning).

Python 3.9+, standard library only.
"""

from __future__ import annotations

import datetime
import json
import os
import re
import subprocess
import sys
import time
import typing
from functools import partial
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from action_grants import hook_settings
from message_import import configure_messages, legacy_envelope
from message_log import ShadowLog, listener
from message_queue import addresses

CODE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(CODE / "core" / "lib"))

import initiative as ini_lib  # noqa: E402
import instance  # noqa: E402
from herdr import Herdr, HerdrError, pass_channels_warning  # noqa: E402

if typing.TYPE_CHECKING:
    from herdr import Snapshot
    from place import Place

SERVER = "cos"
CHANNELS = f"--dangerously-load-development-channels=server:{SERVER}"
CONFIRM_WAIT = 30            # seconds a new session has to show the channels warning
RETRY = 15                   # seconds before a message that couldn't be typed is tried again
GIT_TIMEOUT = 5              # seconds one `git rev-parse` may take when placing a space
MANAGER_SPACE, MANAGER_TAB = "👑 manager", "manager"     # where bin/manager starts the manager
CLI = f"python3 {CODE / 'core' / 'bin' / 'cos-mcp.py'}"

MANAGER, INITIATIVE_MANAGER, AGENT, TICKET_AGENT, OTHER = (
    "manager", "initiative-manager", "agent", "ticket-agent", "other")
SPECIALIST = "specialist"
ROLE_NAMES = {SPECIALIST: "specialist", MANAGER: "manager", INITIATIVE_MANAGER: "initiative manager", AGENT: "agent",
              TICKET_AGENT: "ticket agent", OTHER: "agent outside the initiatives"}
LABELS = ("cos", "cos.role", "cos.initiative", "cos.hub", "cos.pid", "cos.opened_by", "cos.session", "cos.reload.tools")
# Senders that aren't agents, so nobody answers them with send: the hub itself, and the owner's
# answers from Attention (core/lib/attention.py).
NO_REPLY = ("hub", "", "owner")


def claude_args(
    home: Path, opened_by: str | None = None, initiative: str = "", *, at: Place | None = None,
    launch_env: typing.Mapping[str, str] | None = None,
) -> list[str]:
    """What a session needs to have the hub: its tools, and a channel the hub pushes messages into.
    `opened_by` (an id, or "" when unknown) makes it an agent opened through the hub; `initiative`
    names its initiative when its place won't (an Attention assistant sits in the owner's tab)."""
    args = [str(CODE / "core" / "bin" / "cos-mcp.py"), "--home", str(home), "--channel"]
    if opened_by is not None:
        args += ["--agent"] + (["--opened-by", opened_by] if opened_by else []) + \
            (["--initiative", initiative] if initiative else [])
    config: dict[str, dict[str, dict[str, object]]] = {"mcpServers": {SERVER: {"command": "python3", "args": args}}}
    exported = (at or instance.place_for(home)).env().get("COS_HUB_DIR")
    env = {"COS_HUB_DIR": exported} if exported else {}
    if launch_env is not None:
        env.update(launch_env)
    if env:
        config["mcpServers"][SERVER]["env"] = env
    return ["--mcp-config=" + json.dumps(config, separators=(",", ":"), ensure_ascii=False), CHANNELS]


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


# --- the agents -----------------------------------------------------------------------------------

class Agent:
    def __init__(self, id: str, role: str, initiative: str = "", space: str = "", tab: str = "",
                 status: str = "", hub: str = "", pid: int = 0, opened_by: str = "",
                 space_id: str = "", tab_id: str = "", app: str = "", cwd: str = "",
                 session: str = "") -> None:
        self.id, self.role, self.initiative = id, role, initiative
        self.space, self.tab, self.status = space, tab, status
        self.hub, self.pid, self.opened_by = hub, pid, opened_by
        self.space_id, self.tab_id = space_id, tab_id      # names repeat across spaces; ids don't
        self.app, self.cwd, self.session = app, cwd, session

    @property
    def listens(self) -> bool:
        """Its own hub pushes messages into it."""
        return self.hub == "channel" and pid_alive(self.pid)

    def describe(self) -> str:
        role = ROLE_NAMES.get(self.role, self.role)
        if self.initiative and self.role != MANAGER:
            role += f" of {self.initiative}"
        if self.opened_by:
            role += f", opened by {self.opened_by}"
        return role

    def __repr__(self) -> str:
        return f"Agent({self.id}, {self.role}, {self.initiative or '-'})"


ROLE_MESSAGE_RULES: dict[str, Callable[[Agent, Agent], str]] = {}


def may_message(me: Agent, to: Agent) -> str:
    """Why `me` may not message `to`; "" when it may."""
    if to.id == me.id or me.role == SPECIALIST:
        return _registered_message_rule(me, to)
    if me.role == MANAGER:
        return ""
    if me.role == INITIATIVE_MANAGER:
        if to.role == MANAGER or (to.initiative == me.initiative and me.initiative):
            return ""
        return f"an initiative manager messages the manager and {me.initiative}'s agents only"
    if to.role == INITIATIVE_MANAGER and me.initiative and to.initiative == me.initiative:
        return ""
    if me.opened_by and to.id == me.opened_by:
        return ""
    if me.role in (OTHER, AGENT, TICKET_AGENT) and to.role == MANAGER:
        return ""
    if me.role == TICKET_AGENT:
        return "a ticket agent messages the manager and its initiative manager only"
    if me.role == OTHER:
        return "an agent outside the initiatives messages the manager (and whoever opened it) only"
    return "an agent messages the manager, its initiative manager and whoever opened it only"


def _registered_message_rule(me: Agent, to: Agent) -> str:
    if to.id == me.id:
        return "that is you"
    rule = ROLE_MESSAGE_RULES.get(me.role)
    return rule(me, to) if rule is not None else "this hub has no message rule for a specialist"


class Directory:
    """Every live agent, by id, read from Herdr once."""

    def __init__(self, agents: List[Agent]) -> None:
        self.agents = {a.id: a for a in agents}

    def get(self, id: str) -> Optional[Agent]:
        return self.agents.get(id)

    def manager(self) -> Optional[Agent]:
        return self._first(lambda a: a.role == MANAGER)

    def initiative_manager(self, initiative: str) -> Optional[Agent]:
        return self._first(lambda a: a.role == INITIATIVE_MANAGER and a.initiative == initiative)

    def _first(self, match) -> Optional[Agent]:
        """The one that has the hub when there are two (a copy started by hand), else the first."""
        found = sorted((a for a in self.agents.values() if match(a)), key=lambda a: not a.hub)
        return found[0] if found else None

    def visible_to(self, me: Agent) -> List[Agent]:
        return [a for a in self.agents.values() if not may_message(me, a)]


def initiatives(home: Path) -> Dict[str, "ini_lib.Initiative"]:
    return {name: ini_lib.load(home, name) for name in ini_lib.names(home)}


def known(home: Path) -> List[str]:
    """Every initiative the hub can name: those with an initiative.toml, and those with an
    initiative manager's home (initiatives/<i>/manager.toml) but no initiative.toml yet."""
    return sorted(set(ini_lib.names(home)) | set(instance.initiative_managers(home)))


GitInfo = Optional[Tuple[Path, Path]]      # (git common dir, top level) of a checkout


def git_info(path: Path) -> GitInfo:
    """The checkout `path` is in; None when it is in none, or git fails or is slow."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        proc = subprocess.run(["git", "-C", str(path), "rev-parse", "--git-common-dir", "--show-toplevel"],
                              capture_output=True, text=True, timeout=GIT_TIMEOUT, env=env)
    except (OSError, subprocess.SubprocessError):
        return None
    lines = proc.stdout.splitlines()
    if proc.returncode != 0 or len(lines) < 2:
        return None
    common = Path(lines[0]) if os.path.isabs(lines[0]) else path / lines[0]
    return Path(os.path.realpath(common)), Path(os.path.realpath(lines[1]))


class Folders:
    """Which initiative a place belongs to, by the initiatives' folders (`folder` and `repos` in
    initiative.toml). Built once per discover, so each git lookup runs at most once per call."""

    def __init__(self, roots: Dict[str, List[Path]], git: Callable[[Path], GitInfo] = git_info) -> None:
        self.roots = [(name, Path(os.path.realpath(r))) for name in sorted(roots) for r in roots[name]]
        self.git = git
        self.cache: Dict[Path, GitInfo] = {}

    def info(self, path: Path) -> GitInfo:
        if path not in self.cache:
            self.cache[path] = self.git(path) if path.is_dir() else None
        return self.cache[path]

    def holding(self, path: Path) -> str:
        """The initiative whose folder holds `path`, the deepest folder first; "" when none does."""
        held = [(len(root.parts), name) for name, root in self.roots if path == root or root in path.parents]
        return max(held, key=lambda h: h[0])[1] if held else ""

    def initiative(self, folders: List[str]) -> str:
        for folder in folders:
            path = Path(os.path.realpath(os.path.expanduser(folder)))
            found = self.holding(path)
            if found:
                return found
            info = self.info(path)
            if info is None:
                continue
            found = self.holding(info[0])           # a worktree of a repository in the folder
            if found:
                return found
            for name, root in self.roots:           # a worktree of the checkout the folder is
                ri = self.info(root)
                if ri is not None and ri[1] == root and ri[0] == info[0]:
                    return name
        return ""


def own_spaces(home: Path, inis: dict[str, ini_lib.Initiative] | None = None) -> dict[str, str]:
    """Map each initiative's own space's name to the initiative.

    The space is `space` in initiative.toml, or the initiative's name for an initiative manager
    with no initiative.toml.
    """
    inis = initiatives(home) if inis is None else inis
    by_space = {ini.space: name for name, ini in inis.items()}
    for name in instance.initiative_managers(home):
        if name not in inis:
            by_space.setdefault(name, name)
    return by_space


def own_space_ids(snap: Snapshot, by_space: dict[str, str]) -> dict[str, str]:
    """Map the id of each open own space to its initiative: one whose name has changed is still its own."""
    return {str(space.get("id") or ""): ini for name, ini in by_space.items() if (space := snap.space(name))}


def space_owners(herdr: Herdr, home: Path, git: Callable[[Path], GitInfo] = git_info) -> list[dict]:
    """List every space in Herdr's order with the initiative it belongs to, as discover() places agents.

    Each is {id, name, initiative, own}; `own`: it is that initiative's own space. Else an agent's
    `cos.initiative` label in it, else its folder (an initiative's folder or repo, or a worktree of
    one) says whose it is: a ticket run's space, or another one opened for that initiative. The
    manager's space, and a space nobody's, have initiative "".
    """
    snap = herdr.snapshot()
    registered = herdr.labeled()
    inis = initiatives(home)
    by_space = own_spaces(home, inis)
    by_id = own_space_ids(snap, by_space)
    folders = Folders({name: [ini.folder, *ini.repos] for name, ini in inis.items()}, git)
    out = []
    for space in snap.spaces:
        name = space.get("name") or ""
        ini = by_space.get(name) or by_id.get(space.get("id") or "", "")
        own = bool(ini)
        if not ini and name != MANAGER_SPACE:
            labels = [registered.get(t.get("terminal") or "", {}) for tab in space.get("tabs", [])
                      for t in snap.live_terminals(tab)]
            ini = next((lab["cos.initiative"] for lab in labels if lab.get("cos.initiative")), "") \
                or folders.initiative(snap.folders(space))
        out.append({"id": space.get("id") or "", "name": name, "initiative": ini, "own": own})
    return out


def discover(herdr, home: Path, git: Callable[[Path], GitInfo] = git_info) -> Directory:
    """The live agents: the registry's labels where an agent has the hub, its place where not. An
    agent Discuss moved below an Attention item is placed by the home on its labels (its space's and
    tab's names), so an initiative manager there is still its initiative's."""
    snap = herdr.snapshot()
    registered = herdr.labeled()
    inis = initiatives(home)
    by_space = own_spaces(home, inis)
    by_id = own_space_ids(snap, by_space)
    im_tab = {name: ini.parts[ini_lib.MANAGER].tab for name, ini in inis.items() if ini_lib.MANAGER in ini.parts}
    folders = Folders({name: [ini.folder] + ini.repos for name, ini in inis.items()}, git)
    found: List[Agent] = []
    for space in snap.spaces:
        sname = space.get("name") or ""
        placed: Optional[str] = None            # by folder, looked up once, when an agent needs it
        for tab in space.get("tabs", []):
            tname = tab.get("name") or ""
            for term in snap.live_terminals(tab):
                tid = term.get("terminal") or ""
                labels = registered.get(tid, {})
                if not term.get("app") and not labels:
                    continue                    # a shell or a server: not an agent
                hname, htab = sname, tname      # its own place: where it is, or where Discuss took it from
                if labels.get("attention.space_name") and labels.get("attention.name"):
                    hname, htab = labels["attention.space_name"], labels["attention.name"]
                own = by_space.get(hname, "")   # the initiative whose own space that is
                if not own and hname == sname:
                    own = by_id.get(space.get("id") or "", "")
                ini = labels.get("cos.initiative") or own
                if not ini and hname == sname != MANAGER_SPACE:
                    if placed is None:
                        placed = folders.initiative(snap.folders(space))
                    ini = placed
                role = labels.get("cos.role") or (
                    MANAGER if hname == MANAGER_SPACE and htab == MANAGER_TAB else
                    INITIATIVE_MANAGER if own and ini == own and htab == im_tab.get(ini) else
                    TICKET_AGENT if ini else OTHER)
                ini = labels.get("cos.initiative", "") if role == SPECIALIST else ini
                try:
                    pid = int(labels.get("cos.pid") or 0)
                except ValueError:
                    pid = 0
                live = snap.live[tid]
                found.append(Agent(tid, role, "" if role == MANAGER else ini, sname, tname,
                                   term.get("status") or "", labels.get("cos.hub", ""), pid,
                                   labels.get("cos.opened_by", ""), space.get("id") or "", tab.get("id") or "",
                                   app=live.get("agent") or "", cwd=live.get("cwd") or "",
                                   session=labels.get("cos.session") or ""))
    return Directory(found)


def register(herdr, address: str, role: str, channel: bool, opened_by: str = "", initiative: str = "",
             session: str = "") -> None:
    herdr.label(address, {"cos": "1", "cos.role": role, "cos.initiative": initiative,
                          "cos.hub": "channel" if channel else "tools", "cos.pid": str(os.getpid()),
                          "cos.opened_by": opened_by, "cos.session": session, "cos.reload.tools": ""})


def unregister(herdr: Herdr, address: str, *, extra_labels: tuple[str, ...] = ()) -> None:
    """Clear the terminal registry labels, including any supplied launch identity."""
    herdr.label(address, dict.fromkeys((*LABELS, *extra_labels), ""))


PI_SESSIONS = "sessions"          # pi's bridge writes its terminal's conversation here (cos-bridge.ts)
CLAUDE_SESSIONS = "claude-sessions"  # Claude Code's SessionStart hook does (core/bin/cos-session.py)
UUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
TERMINAL_ID = re.compile(r"[A-Za-z0-9_-]+")


def read_session(root: Path, terminal: str, folder: str = PI_SESSIONS) -> str:
    """The conversation a terminal's harness says it is on (one UUID line); "" before a valid one.

    pi's bridge writes PI_SESSIONS; Claude Code's hook CLAUDE_SESSIONS, on every SessionStart (a
    start, /clear, /resume, a compaction).
    """
    if not TERMINAL_ID.fullmatch(terminal):
        return ""
    path = root / folder / terminal
    try:
        if path.is_file():
            with path.open("rb") as src:
                data = src.read(38).removesuffix(b"\n")  # 36 for a UUID, plus room to detect extra data
            if re.fullmatch(rb"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", data):
                return data.decode("ascii")
    except OSError:
        pass
    return ""


def save_session(root: Path, terminal: str, session: str, folder: str = CLAUDE_SESSIONS) -> bool:
    """Record the conversation a terminal is on, as read_session reads it.

    Written whole, then renamed into place; False for an id or terminal that isn't one.
    """
    if not TERMINAL_ID.fullmatch(terminal) or not UUID.fullmatch(session):
        return False
    where = root / folder
    where.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = where / f".{terminal}-{os.getpid()}"
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="ascii") as out:
            out.write(session + "\n")
        temporary.replace(where / terminal)
    finally:
        temporary.unlink(missing_ok=True)
    return True


def forget_session(root: Path, terminal: str, folder: str = CLAUDE_SESSIONS) -> None:
    """Drop a terminal's record (one left by an earlier session in the same terminal)."""
    if TERMINAL_ID.fullmatch(terminal):
        (root / folder / terminal).unlink(missing_ok=True)


# --- the spool ------------------------------------------------------------------------------------

def default_spool(at: Place | None = None) -> Path:
    """The runtime folder for this hub or the one exported to this process."""
    return instance.hub_dir(at)


class Spool:
    """Messages waiting for their receiver, one JSON file each, in the order they were sent."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def put(self, to: str, msg: dict, *, name: str = "") -> Path:
        """Publish a message, optionally under its deterministic handoff name."""
        box = self.root / "mail" / to
        box.mkdir(parents=True, exist_ok=True)
        name = name or f"{time.time_ns()}-{os.getpid()}.json"
        tmp = box / f".tmp-{name}"
        tmp.write_text(json.dumps(msg, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, box / name)
        return box / name

    def waiting(self, now: float) -> Dict[str, List[Path]]:
        """Receiver → its messages that are due (a retried one waits until its mtime)."""
        out: Dict[str, List[Path]] = {}
        mail = self.root / "mail"
        if not mail.is_dir():
            return out
        for box in sorted(mail.iterdir()):
            if not box.is_dir():
                continue
            self.recover(box)
            files = sorted(p for p in box.iterdir() if p.suffix == ".json" and not p.name.startswith("."))
            try:
                if files and files[0].stat().st_mtime <= now:
                    out[box.name] = files
            except FileNotFoundError:
                continue  # Another dispatcher claimed the head. Preserve order until the next pass.
        return out

    def claim(self, path: Path) -> Optional[Path]:
        """Take one message for delivery; None when another hub took it first."""
        claimed = path.with_name(f".claim-{os.getpid()}-{path.name}")
        try:
            os.rename(path, claimed)
        except FileNotFoundError:
            return None
        return claimed

    def release(self, claimed: Path, retry_at: Optional[float] = None) -> None:
        back = claimed.with_name(claimed.name.split("-", 2)[2])
        os.rename(claimed, back)
        if retry_at is not None:
            os.utime(back, (retry_at, retry_at))

    def recover(self, box: Path) -> None:
        """Claims of a hub that died while delivering go back in the queue."""
        for p in box.glob(".claim-*"):
            try:
                pid = int(p.name.split("-")[1])
            except (IndexError, ValueError):
                continue
            if not pid_alive(pid):
                try:
                    self.release(p)
                except FileNotFoundError:
                    pass

    def mark(self, key: str) -> bool:
        """Note `key` as handled; False when it already was (by any hub)."""
        seen = self.root / "seen"
        seen.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(seen / instance.ledger_name(key), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            return False
        os.close(fd)
        return True

    def baseline(self, home: Path) -> None:
        """On a spool's first sight of a manager home, its mailbox entries count as handled already."""
        if self.mark(f"baseline:{home}"):
            for path in mailbox_entries(home):
                self.mark(str(path))


def mailbox_entries(home: Path) -> List[Path]:
    out = []
    for folder in instance.initiative_managers(home).values():
        for box in (folder / "inbox", folder / "outbox"):
            if box.is_dir():
                out += sorted(p for p in box.iterdir() if p.suffix == ".md" and not p.name.startswith("."))
    return out


# --- messages ---------------------------------------------------------------------------------------

def message(sender: Agent, to: str, body: str, kind: str = "", title: str = "", file: str = "") -> dict:
    return {"from": sender.id or sender.role, "from_desc": sender.describe(), "to": to,
            "kind": kind or "message", "title": " ".join(title.split()), "body": body.strip(),
            "file": file, "sent": datetime.datetime.now().isoformat(timespec="seconds")}


def render(msg: dict, typed: bool, receiver_has_hub: bool, can_answer: bool = True) -> str:
    head = f"{msg['kind']} from {msg['from']} ({msg['from_desc']})"
    if msg.get("title"):
        head += f": {msg['title']}"
    lines = [("[cos hub] " if typed else "") + head, "", msg["body"]]
    if msg.get("file"):
        lines += ["", f"(record: {msg['file']})"]
    if msg.get("reply_hint"):
        lines += ["", msg["reply_hint"]]
    elif msg["from"] not in NO_REPLY and can_answer:
        how = f'send to "{msg["from"]}"'
        if not receiver_has_hub:
            how += f" (without the hub's tools: {CLI} send {msg['from']} \"<text>\")"
        lines += ["", f"Answer, if it needs one: {how}."]
    return "\n".join(lines)


class Dispatcher:
    """Delivers what waits in the spool. `push` is this session's channel (None: it has none)."""

    def __init__(self, herdr, home: Path, spool: Spool, me: str = "",
                 push: Optional[Callable[[str, Dict[str, str]], None]] = None,
                 now: Callable[[], float] = time.time) -> None:
        self.herdr, self.home, self.spool, self.me = herdr, home, spool, me
        self.push, self.now = push, now
        self.shadow = ShadowLog(home, now)
        self.message_mode = instance.message_mode(home)
        self.queue = configure_messages(home, spool, now, mode=self.message_mode)
        self.before_typed_review: Optional[Callable[[], bool]] = None

    def run_once(self) -> int:
        """One pass: new mailbox entries, this session's channel, everything typed. Returns how many
        messages it delivered."""
        self.mailbox()
        directory = discover(self.herdr, self.home) if self.queue is not None else None
        if self.queue is not None and directory is not None:
            live = addresses(directory.agents.values())
            self.queue.expire(live)
            self.queue.handoff(live, self.spool)
        done = 0
        waiting = self.spool.waiting(self.now())
        if self.push and self.me in waiting:
            done += self.push_mine(waiting.pop(self.me))
        if waiting:
            done += self.type_out(waiting, directory or discover(self.herdr, self.home))
        return done

    def can_answer(self, receiver: str, msg: dict, directory: Optional[Directory]) -> bool:
        """Whether the receiver may message the sender back: only then does the message say how."""
        if directory is None:
            return True
        to, sender = directory.get(receiver), directory.get(msg["from"])
        return to is None or sender is None or not may_message(to, sender)

    def push_mine(self, files: List[Path]) -> int:
        push = typing.cast("Callable[[str, dict[str, str]], None]", self.push)
        try:
            directory: Optional[Directory] = discover(self.herdr, self.home)
        except (HerdrError, OSError):
            directory = None
        n = 0
        for path in files:
            pending = self._claim_message(path)
            if pending is None:
                continue
            claimed, msg = pending
            meta = {"sender": msg["from"], "kind": msg["kind"]}
            if msg.get("file"):
                meta["file"] = msg["file"]
            if self.queue is not None and "queue_id" in msg:
                meta["message_id"] = msg["queue_id"]
            content = render(msg, typed=False, receiver_has_hub=True,
                             can_answer=self.can_answer(self.me, msg, directory))
            sent = self._transmit(msg, directory, claimed, partial(push, content, meta))
            if sent is None:
                self.spool.release(claimed)
                break
            claimed.unlink()
            n += sent
        return n

    def _claim_message(self, path: Path) -> tuple[Path, dict[str, str]] | None:
        claimed = self.spool.claim(path)
        if claimed is None:
            return None
        msg = json.loads(claimed.read_text(encoding="utf-8"))
        if self.message_mode == "log" and legacy_envelope(self.home, msg):
            claimed.unlink()
            return None
        return claimed, msg

    def type_out(self, waiting: Dict[str, List[Path]], directory: Directory) -> int:
        n = 0
        for to, files in waiting.items():
            agent = directory.get(to)
            if agent is not None and agent.listens and to != self.me:
                continue                        # its own hub pushes these
            for path in files:
                pending = self._claim_message(path)
                if pending is None:
                    continue
                claimed, msg = pending
                if agent is None:
                    if self.queue is not None and "queue_listener" in msg:
                        claimed.unlink()
                        continue
                    self.bounce(msg, "its agent has ended", recipient=directory.get(msg["from"]))
                    claimed.unlink()
                    continue
                if (msg.get("permission_review") and agent.hub == "tools" and pid_alive(agent.pid) and
                        (to != self.me or not self.before_typed_review or not self.before_typed_review())):
                    # Let the reviewer's hub announce the change before waking it.
                    self.spool.release(claimed)
                    break
                try:
                    content = render(msg, typed=True, receiver_has_hub=bool(agent.hub),
                                     can_answer=self.can_answer(to, msg, directory))
                    sent = self._transmit(msg, directory, claimed, partial(self.herdr.send, to, content))
                except HerdrError:              # blocked on a dialog, or busy with the owner's draft
                    self.spool.release(claimed, retry_at=self.now() + RETRY)
                    break                       # keep the order: the rest waits behind it
                if sent is None:
                    self.spool.release(claimed)
                    break
                claimed.unlink()
                n += sent
        return n

    def _transmit(self, msg: dict, directory: Directory | None, claimed: Path, send: Callable[[], None]) -> bool | None:
        if self.queue is not None and "queue_listener" in msg:
            if directory is None:
                return None
            try:
                return self.queue.transmit(msg, listener(directory.get(msg["to"])), self.spool, send)
            except Exception as exc:
                if not isinstance(exc, HerdrError):
                    self.spool.release(claimed)
                raise
        send()
        self.delivered(msg)
        return True

    def delivered(self, msg: dict) -> None:
        """A mailbox entry is in its receiver's session: its signal source passes it over."""
        if msg.get("file"):
            self.spool.mark(f"delivered:{Path(msg['file']).resolve()}")

    def bounce(self, msg: dict[str, str], why: str, *, recipient: Agent | None = None) -> None:
        """Queue and shadow-log the non-recursive notice of failed delivery."""
        if msg["from"] in NO_REPLY or msg["kind"] == "undelivered":
            return
        title = msg.get("title") or (msg["body"].splitlines()[0][:60] if msg["body"] else "")
        sent = datetime.datetime.now(datetime.timezone.utc).astimezone().replace(tzinfo=None)
        notice = {
            "from": "hub",
            "from_desc": "the cos hub",
            "to": msg["from"],
            "kind": "undelivered",
            "title": f"to {msg['to']}: {title}",
            "body": f"Not delivered: {why}. It said:\n\n{msg['body']}",
            "file": msg.get("file", ""),
            "sent": sent.isoformat(timespec="seconds"),
        }
        self.spool.put(msg["from"], notice)
        self.shadow.append(None, recipient, notice)

    def mailbox(self) -> int:
        """Queue the mailbox entries not written through the hub (by hand, or by a session without it)."""
        if self.message_mode == "log":
            return 0
        self.spool.baseline(self.home)          # a lost ledger is a first sight again, not a replay
        fresh = [p for p in mailbox_entries(self.home)
                 if self.now() - p.stat().st_mtime >= instance.SETTLE and not self.seen(p)]
        if not fresh:
            return 0
        directory = discover(self.herdr, self.home)
        n = 0
        for path in fresh:
            if self.queue is None and not self.spool.mark(str(path)):
                continue
            box, initiative = path.parent.name, path.parent.parent.name
            try:
                meta = instance.read_entry(path, box)
            except (OSError, ValueError):
                continue                        # the signal watch reports a broken entry
            sender, receiver = ((directory.manager(), directory.initiative_manager(initiative))
                                if box == "inbox" else
                                (directory.initiative_manager(initiative), directory.manager()))
            if self.queue is not None:
                self.queue.ingest_file(path, meta, sender)
                self.spool.mark(str(path))
                continue
            if receiver is None or meta["kind"] in instance.QUEUED.get(box, ()):
                self.shadow.mailbox(path, meta, sender, receiver)
                continue                        # quiet or down: the receiver's watch or mailbox brings it in
            if sender is None:
                sender = Agent("", MANAGER if box == "inbox" else INITIATIVE_MANAGER,
                               "" if box == "inbox" else initiative)
            body = path.read_text(encoding="utf-8").split("---", 2)[-1].strip()
            msg = message(sender, receiver.id, body, meta["kind"], meta["title"], str(path))
            self.spool.put(receiver.id, msg)
            self.shadow.append(sender, receiver, msg)
            n += 1
        return n

    def seen(self, path: Path) -> bool:
        return (self.spool.root / "seen" / instance.ledger_name(str(path))).exists()


def main(argv: List[str]) -> int:
    if argv[:1] == ["action-grants-settings"] and len(argv[1:]) == 1:
        entry = CODE / "core" / "bin" / "attention.py"
        sys.stdout.write(json.dumps(hook_settings(entry, Path(argv[1]).resolve()), indent=2) + "\n")
        return 0
    if len(argv) == 2 and argv[0] == "args":
        print("\n".join(claude_args(Path(argv[1]).resolve())))
        return 0
    if len(argv) == 2 and argv[0] == "confirm":
        result = pass_channels_warning(Herdr(), argv[1], CONFIRM_WAIT, time.sleep, time.monotonic)
        if result == "trust":
            print(f"hub: {argv[1]} asks whether to trust its folder; that answer is the owner's", file=sys.stderr)
        return 0 if result == "passed" else 1
    print("usage: hub.py args <home> | hub.py confirm <terminal>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
