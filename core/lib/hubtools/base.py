"""Share the session state and the tool schema helpers."""

from __future__ import annotations

import fcntl
import importlib.util
import os
import re
import sys
import threading
import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from functools import lru_cache
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any, Callable, Dict, List, Optional, TypeVar

import attention
import callbacks
import code_stamp
import hub
import instance
import one_manager
import paths
import place
from herdr import Herdr, HerdrError
from hub import AGENT, INITIATIVE_MANAGER, MANAGER, Agent, Directory
from usage import ledger

from . import catalog, specialist_role
from .catalog import ToolSpec

CODE = paths.ROOT
COS_PATH = CODE / "core" / "bin" / "cos.py"
_Hub = TypeVar("_Hub", bound="HubBase")


@lru_cache(maxsize=1)
def load_cos_cli(path: Path) -> ModuleType:
    """Load the command module once, without starting the command."""
    spec = importlib.util.spec_from_file_location("cos", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load the cos command from {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _CosCommand:
    """Give the moved methods their old module without loading it on package import."""

    def __getattr__(self, name: str) -> Any:
        return getattr(load_cos_cli(COS_PATH), name)


cos_cli = _CosCommand()


class Refused(Exception):
    """A tool call that can't be done as asked; the message says why, for the agent."""

def _schema(props: Dict[str, dict], required: List[str]) -> dict[str, object]:
    return {"type": "object", "properties": props, "required": required, "additionalProperties": False}


S = {"type": "string"}
ID = {"type": "string", "description": "the agent's id, from list_agents (e.g. t1x2)"}
WORDS = {"type": "array", "items": S, "description": "parts or profiles from its initiative.toml; none: its default profile"}


_ToolEntry = tuple[str, str, dict[str, object], Callable[..., str]]


def _specs(entries: Iterable[_ToolEntry]) -> dict[str, ToolSpec]:
    return {n: {"name": n, "description": d, "inputSchema": s, "handler": h} for n, d, s, h in entries}


class HubBase:
    """Identity and shared state for one hub session."""

    tool_folder = CODE / "core" / "lib" / "hubtools"
    load_tool_module = staticmethod(import_module)

    def __init__(self, home: Path, herdr=None, notify: Optional[Callable[[str, Dict[str, str]], None]] = None,
                 sleep=time.sleep, clock=time.monotonic, poll: float = 1.0, me: str = "",
                 role: Optional[str] = None, channel: bool = False, opened_by: str = "", initiative: str = "",
                 spool: Optional["hub.Spool"] = None, now: Callable[[], float] = time.time,
                 *, Herdr: Callable[[place.Place], Herdr] = Herdr) -> None:
        self.code = code_stamp.Stamp.take(CODE)  # the code this hub has loaded, or will load later
        self.inst = instance.load(home)
        self.manager_home = home if self.inst.kind == "manager" else self.inst.parent
        self.codex_model_changes: dict[str, Any] = {}  # codex_models.Change by initiative
        self.place = place.current(self.manager_home)
        self.herdr = herdr if herdr is not None else Herdr(self.place)
        env = os.environ
        me = self.place.terminal(me, env)
        self.notify = notify or (lambda content, meta: None)
        self.sleep, self.clock, self.poll, self.now = sleep, clock, poll, now
        self.me, self.channel, self.opened_by = me, channel, opened_by
        self.initiative = initiative  # an agent's, given at its start (an Attention assistant's)
        self.role = role
        self.specialist: specialist_role.Identity | None = None
        hub.ROLE_MESSAGE_RULES.setdefault(hub.SPECIALIST, specialist_role.may_message)
        self.spool = spool or hub.Spool(hub.default_spool(self.place))
        self.session_home = env.get("MANAGER_HOME")
        self.claude_session = env.get("CLAUDE_CODE_SESSION_ID")
        self.bridge_session = self.claude_session is None and env.get("COS_HARNESS") == "pi"
        self.finished_reviews: set = set()       # immutable request ids that no longer need a timer
        self.registered_session: Optional[str] = None
        self.refused = ""            # another live initiative manager of the same initiative: this one closed itself
        self.session_lock = threading.Lock()  # a last refresh must not race unregistering
        self.dispatch = hub.Dispatcher(self.herdr, self.manager_home, self.spool, me,
                                       push=(lambda c, m: self.notify(c, m)) if channel else None, now=now)
        self.lock = threading.Lock()
        self.spawn = None             # cos's detach (tests pass a stand-in)
        self.pid = os.getpid()        # whose verdicts this hub sends (attention.verdict_dir)
        self.prompts: Dict[str, dict] = {}       # request id -> {id: the item, blocked, clear}
        self.verdict: Callable[[str, str], None] = lambda request_id, behavior: None
        self.swept = False
        # an agent stopped at a dialog nothing relays (relay.py waiting_pass): since when (monotonic
        # s, None: not blocked), its item, passes clear since, when it last looked, and whether the
        # owner already closed this spell's item
        self.waiting: dict = {"since": None, "id": "", "clear": 0, "looked": None, "closed": False,
                              "swept": False}
        # notify_when: conditions this session's hub checks for it, kept per terminal across a restart
        self.waits = (callbacks.Waits.kept(self.spool.root / "waits" / me)
                      if hub.TERMINAL_ID.fullmatch(me) else callbacks.Waits())
        self.left: set = set()        # pending answers for an initiative manager that runs: its own
        try:                          # which prompts are relayed: none unless the session is on the channel
            self.relay = attention.relay_rules(self.manager_home) if channel else []
        except (OSError, ValueError) as exc:
            print(f"cos-mcp: no permission prompts relayed: {exc}", file=sys.stderr)
            self.relay = []

    @classmethod
    def session(cls: type[_Hub], home: Path, agent: bool, **kw: Any) -> _Hub:
        """The hub of a session Claude Code started: its role from --home and --agent."""
        h = cls(home, **kw)
        h.role = AGENT if agent else (MANAGER if h.inst.kind == "manager" else INITIATIVE_MANAGER)
        if agent and (identity := specialist_role.identity(os.environ, h.initiative)) is not None:
            h.specialist, h.role = identity, hub.SPECIALIST
        return h

    @contextmanager
    def _registry_lock(self) -> Iterator[None]:
        """Serialize terminal label checks and writes across stdio processes."""
        if not hub.TERMINAL_ID.fullmatch(self.me):
            raise HerdrError("invalid terminal id for hub registration")
        folder = self.spool.root / "registry"
        try:
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            with (folder / self.me).open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                yield
        except OSError as exc:
            raise HerdrError(f"hub registration: {exc}") from exc

    def _other_tools_owner(self) -> bool:
        """A temporary second tools connection must leave the original binding alone."""
        if self.channel or self.bridge_session or self.claude_session is not None:
            return False
        labels = self.herdr.labels_of(self.me)
        pid = labels.get("cos.pid", "")
        return bool(labels.get("cos") == "1" and labels.get("cos.hub") == "tools"
                    and re.fullmatch(r"[1-9][0-9]{0,8}", pid)
                    and int(pid) != self.pid and hub.pid_alive(int(pid)))

    def register(self) -> None:
        with self._registry_lock():
            if self._other_tools_owner():
                return
            if self.role != INITIATIVE_MANAGER:
                self._register()
                return
            with self._manager_lock():         # two managers starting at once: one of them registers
                twin = one_manager.live_twin(self.herdr, self.inst.initiative, self.me, self.pid)
                if not twin:
                    self._register()
                    return
            self.refused = twin
        self._refuse_twin(twin)

    @contextmanager
    def _manager_lock(self) -> Iterator[None]:
        """Serialize initiative manager registrations of one initiative across processes."""
        folder = self.spool.root / "registry"
        try:
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            with (folder / f"manager-{self.inst.initiative}").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                yield
        except OSError as exc:
            raise HerdrError(f"hub registration: {exc}") from exc

    def _refuse_twin(self, twin: str) -> None:
        """A second initiative manager: close this session, or ask the owner to (one_manager.py)."""
        name = self.inst.initiative
        sys.stderr.write(f"cos-mcp: {name}'s initiative manager already runs in {twin}; closing {self.me}\n")
        why = one_manager.close(self.herdr, self.me)
        if why and self.manager_home is not None:
            one_manager.raise_unclosed(self.manager_home, name, self.me, twin, why)

    def _register(self) -> None:
        session = self.claude_session
        if hub.read_session(self.spool.root, self.me, hub.CLAUDE_SESSIONS) not in ("", session):
            # An earlier session's record in this terminal. A Claude Code session's own SessionStart
            # hook writes the id it starts with, its environment's, so no fresh record is lost.
            hub.forget_session(self.spool.root, self.me)
        if session is None:
            session = hub.read_session(self.spool.root, self.me)
        hub.register(self.herdr, self.me, self.role, self.channel, self.opened_by,
                     self.inst.initiative if self.role == INITIATIVE_MANAGER else self.initiative,
                     session, (str(self.code.code), self.code.digest))
        if self.specialist is not None:
            self.herdr.label(self.me, self.specialist.labels())
        self.registered_session = session
        self.note_session(session)
        self.take_handed_waits()

    def note_session(self, session: str | None) -> None:
        """Keep who this conversation is in the usage ledger (usage/ledger.py).

        The ledger outlives the runtime registry. A failure is logged and never stops the hub.
        """
        if not session or self.manager_home is None:
            return
        try:
            found = attention.locate(self.herdr.snapshot().spaces, self.me)
            space, tab = (str(found[0].get("name") or ""), str(found[1].get("name") or "")) if found else ("", "")
            spec = self.specialist
            harness = "claude-code" if self.claude_session is not None else "pi" if self.bridge_session else ""
            ledger.note(self.manager_home, self.now(), session=session, terminal=self.me, role=self.role or "",
                        harness=harness, space=space, tab=tab, opened_by=self.opened_by,
                        initiative=self.inst.initiative if self.role == INITIATIVE_MANAGER else self.initiative,
                        specialist=spec.name if spec else "", job=spec.job if spec else "")
        except (OSError, ValueError, HerdrError) as exc:
            sys.stderr.write(f"cos-mcp: usage ledger: {exc}\n")

    def take_handed_waits(self) -> None:
        """A manager's waits its restart carried from the terminal it closed (callbacks.hand_over)."""
        if self.role not in (MANAGER, INITIATIVE_MANAGER) or self.waits.path is None:
            return
        self.waits.adopt(callbacks.handoff_path(self.waits.path.parent, self.role, self.inst.home))

    def refresh_session(self) -> None:
        """Follow the terminal onto a new conversation.

        pi's bridge says so on every session start, Claude Code's SessionStart hook on /clear and
        /resume too, which don't restart this server. The label moves (the chat follows it), and so
        does `claude_session`, which this server's environment froze at its start.
        """
        if self.registered_session is None:
            return
        claude = self.claude_session is not None
        session = hub.read_session(self.spool.root, self.me, hub.CLAUDE_SESSIONS if claude else hub.PI_SESSIONS)
        with self.session_lock:
            if not (session and self.registered_session is not None and session != self.registered_session):
                return
            with self._registry_lock():
                if self.herdr.labels_of(self.me).get("cos.pid") != str(self.pid):
                    return
                self.herdr.label(self.me, {"cos.session": session})
                self.registered_session = session
                if claude:
                    self.claude_session = session
        self.note_session(session)

    def unregister(self) -> None:
        with self.session_lock, self._registry_lock():
            self.registered_session = None
            if self.herdr.labels_of(self.me).get("cos.pid") != str(self.pid):
                return
            extra = specialist_role.LABELS if self.specialist is not None else ()
            hub.unregister(self.herdr, self.me, extra_labels=extra)
            if self.claude_session is not None:
                hub.forget_session(self.spool.root, self.me)

    # --- who is asking ------------------------------------------------------------------------

    def directory(self) -> Directory:
        if not self.herdr.available():
            raise Refused("herdr-app and hc aren't on PATH: agents live in the Herdr GUI")
        try:
            return hub.discover(self.herdr, self.manager_home)
        except HerdrError as exc:
            raise Refused(f"Herdr: {exc}") from None

    def me_or_role(self) -> Agent:
        """This session as an agent; AttentionTools has it, before this in the Hub's bases."""
        raise NotImplementedError

    def whoami(self, d: Directory) -> Agent:
        found = d.get(self.me) if self.me else None
        role = self.role or (found.role if found else None)
        if role is None:
            raise Refused("this isn't a Herdr terminal (no HC_TERMINAL_ID): the hub can't tell who you are")
        initiative = (self.inst.initiative if self.inst.kind == "initiative"
                      else "" if role == MANAGER else self.initiative or (found.initiative if found else ""))
        return Agent(self.me, role, initiative, found.space if found else "", found.tab if found else "",
                     found.status if found else "", "channel" if self.channel else "",
                     os.getpid(), self.opened_by or (found.opened_by if found else ""))

    @property
    def durable_messages(self) -> bool:
        """Whether this install hands off messages from the durable queue."""
        return self.dispatch.queue is not None

    @property
    def manages(self) -> bool:
        return self.role in (MANAGER, INITIATIVE_MANAGER)


    def updated_fix(self) -> str:
        """What this session can do once the framework was updated under its hub (code_stamp.guard)."""
        if self.role == INITIATIVE_MANAGER and not self.opened_by:
            return (f"run `cos restart {self.inst.initiative} manager` from your shell at a quiet moment "
                    "(journal first, last thing in your turn)")
        return "ask the owner to reconnect it: /mcp in this tab, pick cos, then Reconnect (the conversation stays)"

    def tools(self) -> List[ToolSpec]:
        """List tools available to this session in wire order."""
        return catalog.tools(self)

    def call(self, name: str, args: dict) -> str:
        if name == "request_permission" and not self.bridge_session:
            raise Refused("request_permission is for pi. Claude Code has permission prompts.")
        tool = next((t for t in self.tools() if t["name"] == name), None)
        if tool is None:
            raise Refused(f"no tool {name!r} here")
        with self.lock:
            return tool["handler"](**args)
