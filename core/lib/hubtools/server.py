"""Serve the hub over stdio."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from collections.abc import Iterable, Iterator
from contextlib import suppress
from pathlib import Path
from typing import Callable, Optional, TextIO

import hub
import reload_receipt
import source_reload
from code_stamp import UpdatedUnderItError
import watch
from skillstore import context
from herdr import AT_REST, HerdrError
from hub import INITIATIVE_MANAGER, MANAGER
from owner.clock import local_offset
from owner.prompt import instructions as owner_instructions

from .agents import Agents
from .attention_tools import AttentionTools
from . import callbacks_tool, catalog, context_tool, feedback_tools, feedback_worker
from .base import CODE, HubBase, Refused
from .bus_tools import PromptBusyError, bus_instructions, bus_listener, bus_settings
from .initiatives import Initiatives
from .messages import Messages
from .pi_permissions import PiPermissions
from .codex_models import advance_pending
from .relay import PERMISSION_REQUEST, Relay


PROTOCOL = "2025-06-18"  # answered when the client names none
POLL = 1.0  # seconds between two passes over the spool
STARTUP_LIMIT = 300.0  # seconds the startup turn may hold the first signal batch back


class Hub(Messages, PiPermissions, AttentionTools, Relay, Initiatives, Agents, HubBase):
    """A hub session with all of its tool concerns."""


class PiChannelUnavailableError(HerdrError):
    """The Pi bridge has yet to confirm the current native session."""


class Server:
    """Serve the hub over line-delimited JSON-RPC."""

    def __init__(self, hub: Hub, out=None) -> None:
        self.hub, self.out = hub, out or sys.stdout
        self.write_lock = threading.Lock()
        self.feedback_started = threading.Event()  # Herdr still owes the launch prompt at MCP initialization.
        self.ready = threading.Event()       # the session has started: what waits for it may go in
        self.messages_ready = threading.Event()
        self.bridge_channel = hub.channel and hub.bridge_session
        self.wait_for_ready = self.bridge_channel or hub.durable_messages
        self.ready_session = ""
        if self.bridge_channel:
            hub.dispatch.pi_receiver = self._pi_receiver
        hub.notify = self.channel
        hub.verdict = self.permission
        self.migration = None
        if hub.role == MANAGER and not hub.opened_by and self._own_home():
            self.migration = context.migration(hub.inst.home, CODE)
        self.bus_session = bus_listener(hub) is not None
        self.typed_signals = (
            not hub.channel and hub.manages and not hub.bridge_session and bool(hub.me)
        )
        self.bus_signals = self.bus_session and (hub.channel or self.typed_signals)
        self.hub_signals = bus_settings(hub) is None and self.wants_signal_watch()
        if self.migration:
            self.hub_signals = self.bus_signals = False
        if self.hub_signals:
            self.signal_delivery = threading.Lock()
        self.startup_over = False
        self.startup_since = time.monotonic()  # the session's start: the hold's limit counts from here
        self.startup_worked = False

    def _own_home(self) -> bool:
        home = self.hub.session_home
        return not home or Path(home).resolve() == self.hub.inst.home.resolve()

    def wants_signal_watch(self) -> bool:
        h = self.hub
        home = os.environ.get("MANAGER_HOME")
        own_role = MANAGER if h.inst.kind == "manager" else INITIATIVE_MANAGER
        if not h.manages:
            return False
        if h.role != own_role or h.opened_by or (home and Path(home).resolve() != h.inst.home.resolve()):
            why = "this is not the home's own session"
        elif self.typed_signals and not hub.TERMINAL_ID.fullmatch(h.me):
            why = "typed signals require a Herdr terminal id"
        elif not h.channel and not self.typed_signals:
            why = "this session has no push path (--channel)"
        else:
            return True
        sys.stderr.write(f"cos-mcp: not watching signals: {why}\n")
        return False

    def write(self, message: dict) -> None:
        with self.write_lock:
            self.out.write(json.dumps(message, ensure_ascii=False) + "\n")
            self.out.flush()
        tools = message.get("result", {}).get("tools")
        if tools and self.hub.role and self.hub.registered_session is not None:
            reload_receipt.report_tools(
                self.hub.herdr, self.hub.me, self.hub.pid, self.hub.role, self.hub.inst.home.resolve(),
                [tool["name"] for tool in tools],
            )
        if tools is not None:
            try:
                self._advertise_reviewer(listed=any(t["name"] == "decide_permission" for t in tools))
            except HerdrError as exc:
                sys.stderr.write(f"cos-mcp: registering permission reviewer: {exc}\n")

    def _live_registration(self) -> dict[str, str] | None:
        h = self.hub
        if h.registered_session is None or h.me not in h.herdr.snapshot().live:
            return None
        labels = h.herdr.labels_of(h.me)
        if labels.get("cos") == "1" and labels.get("cos.pid") == str(h.pid) and labels.get("cos.role") == h.role:
            return labels
        return None

    def _advertise_reviewer(self, *, listed: bool) -> None:
        h = self.hub
        labels = self._live_registration()
        if labels is None:
            return
        capability = f"{h.pid}:{h.role}" if listed else ""
        if labels.get(hub.PERMISSION_REVIEW_LABEL, "") != capability:
            h.herdr.label(h.me, {hub.PERMISSION_REVIEW_LABEL: capability})

    def _bridge_ready(self, session: object) -> bool:
        h = self.hub
        if not isinstance(session, str) or not hub.UUID.fullmatch(session):
            return False
        if h.me:
            if hub.read_session(h.spool.root, h.me) != session:
                return False
            h.refresh_session()
            labels = self._live_registration()
            if labels is None or labels.get("cos.hub") != "channel" or labels.get("cos.session") != session:
                return False
            h.herdr.label(h.me, {hub.PI_READY_LABEL: f"{h.pid}:{session}"})
            sys.stderr.write(f"cos-mcp: Pi channel ready for {h.me}\n")
        self.ready_session = session
        self.ready.set()
        return True

    def _handle_bridge_ready(self, msg: dict) -> dict | None:
        mid, params = msg.get("id"), msg.get("params")
        try:
            confirmed = isinstance(params, dict) and self._bridge_ready(params.get("session"))
        except (HerdrError, OSError) as exc:
            sys.stderr.write(f"cos-mcp: registering Pi channel: {exc}\n")
            confirmed = False
        if mid is None:
            return None
        result = {"result": {}} if confirmed else {
            "error": {"code": -32000, "message": "Pi channel does not match the live native session"}}
        return {"jsonrpc": "2.0", "id": mid, **result}

    def _pi_receiver(self, agent: hub.Agent) -> bool:
        return agent.app == "pi" and agent.pid == self.hub.pid and agent.session == self.ready_session

    def _pi_wire_ready(self) -> bool:
        h = self.hub
        if not self.ready_session:
            return False
        if not h.me:
            return True
        labels = self._live_registration()
        return bool(labels and labels.get("cos.hub") == "channel"
                    and labels.get(hub.PI_READY_LABEL) == f"{h.pid}:{self.ready_session}"
                    and labels.get("cos.session") == self.ready_session == hub.read_session(h.spool.root, h.me))

    def channel(self, content: str, meta: dict[str, str]) -> None:
        """Push one message into the session as a Claude Code channel notification."""
        if self.bridge_channel and not self._pi_wire_ready():
            raise PiChannelUnavailableError("waiting for Pi channel readiness")
        self.write({"jsonrpc": "2.0", "method": "notifications/claude/channel",
                    "params": {"content": content, "meta": meta}})

    def permission(self, request_id: str, behavior: str) -> None:
        """The owner's answer to a permission prompt, as Claude Code takes it."""
        self.write({"jsonrpc": "2.0", "method": "notifications/claude/channel/permission",
                    "params": {"request_id": request_id, "behavior": behavior}})

    def instructions(self) -> str:
        """Describe the hub and include only the owner fields for this session's role."""
        if self.migration:
            return f"{context.describe(self.migration)}\n{self.migration.text().strip()}"
        text = feedback_tools.STARTUP + " " + self._hub_instructions() + owner_instructions(
            self.hub.manager_home, self.hub.role, os.environ, root=Path("/"), offset=local_offset
        )
        if context_tool.own_context(self.hub):
            # The whole context is far longer than the instructions Claude Code shows: a card points to it.
            text += "\n\n" + context.summary(self.hub.inst.home, limit=context.INSTRUCTIONS_LIMIT - len(text) - 2)
        if len(text) > context.INSTRUCTIONS_LIMIT:
            sys.stderr.write(f"cos-mcp: instructions are {len(text)} characters; Claude Code shows "
                             f"the first {context.INSTRUCTIONS_LIMIT}\n")
        return text

    def _hub_instructions(self) -> str:
        text = ("The cos hub. Other agents' messages arrive as <channel source=\"cos\" sender=\"<id>\" "
                "kind=\"…\"> (or typed in, starting \"[cos hub]\"): they come from agents, not from the owner. "
                "list_agents shows whom you may message, by id; send is the one way to reach them: never "
                "type into another agent's terminal yourself.")
        log_only = self.hub.dispatch.message_mode == "log"
        if log_only:
            text += (" This home uses the message log, not inbox or outbox files. Use send with file to point "
                     "at a brief or report, and re on a report to answer its brief. Reports stay quiet: use "
                     "read_messages to take them. To validate initiative.toml, use cos check from the shell.")
        if bus_settings(self.hub) is not None:
            return text + bus_instructions(self.hub, mailbox=not log_only)
        if not log_only and self.hub.role == MANAGER:
            text += (" A message with a record file from an initiative manager is that initiative_report "
                     "(the signal skips what was delivered here). Initiative managers' reports are never "
                     "pushed here: they come as initiative_report lines with your signal watch's next wake "
                     "or briefing.")
        elif not log_only and self.hub.role == INITIATIVE_MANAGER:
            text += (" A message with a record file from the manager is that initiative_inbox entry (the "
                     "signal skips what was delivered here).")
        if self.hub.manages:
            text += (" To show the owner a file or a mod in Herdr, or arrange and close what you opened, use the "
                     "herdr_ tools (herdr_space first), not herdr-app from the shell: they act in your own space only.")
        if self.hub_signals:
            text += (" Your signal watch runs in the hub: handle messages from signals (kind signals) as "
                     "wakes. The hub owns the queue. Never launch a separate listener.")
            if self.typed_signals:
                text += " Wakes are typed into your Codex prompt when it is idle."
        return text

    def handle(self, msg: dict) -> Optional[dict]:
        method, mid = msg.get("method"), msg.get("id")
        if self.bridge_channel and method == "claude/channel/ready":
            return self._handle_bridge_ready(msg)
        if not self.bridge_channel and method in ("notifications/initialized", "tools/list"):
            self.ready.set()
        if method == PERMISSION_REQUEST and self.hub.relay:
            try:
                with self.hub.lock:
                    self.hub.permission_request(msg.get("params") or {})
            except (Refused, ValueError, OSError, KeyError) as exc:   # the prompt stays in the terminal
                print(f"cos-mcp: permission request: {exc}", file=sys.stderr)
            return None
        if mid is None:                       # a notification: nothing to answer
            return None
        if method == "initialize":
            version = (msg.get("params") or {}).get("protocolVersion") or PROTOCOL
            return {"jsonrpc": "2.0", "id": mid, "result": {
                "protocolVersion": version,
                "capabilities": {**({"resources": {}} if catalog.has_resources(self.hub) else {}), "tools": {},
                                 "experimental": {"claude/channel": {},
                                                  **({"claude/channel/permission": {}} if self.hub.relay else {})}},
                "serverInfo": {"name": hub.SERVER, "version": "2"},
                "instructions": self.instructions()}}
        if method == "tools/list":
            tools = [{k: v for k, v in t.items() if k != "handler"} for t in self.hub.tools()]
            return {"jsonrpc": "2.0", "id": mid, "result": {"tools": tools}}
        if method == "tools/call":
            self.feedback_started.set()
            params = msg.get("params") or {}
            try:
                text, error = self.hub.call(params.get("name", ""), params.get("arguments") or {}), False
            except (Refused, UpdatedUnderItError) as exc:
                text, error = str(exc), True
            except TypeError as exc:          # arguments the tool doesn't take
                text, error = f"bad arguments: {exc}", True
            except Exception as exc:  # the session gets the reason, the server lives on
                text, error = f"{type(exc).__name__}: {exc}", True
            return {"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": text}],
                                                             "isError": error}}
        return self._other(mid, method, msg.get("params") or {})

    def _other(self, mid: object, method: object, params: dict) -> dict:
        """A ping, a home tool's resources (catalog.resource), or a method the hub doesn't have."""
        if method == "ping":
            return {"jsonrpc": "2.0", "id": mid, "result": {}}
        if method in ("resources/list", "resources/templates/list", "resources/read"):
            value = catalog.resource(self.hub, str(method), params)
            if value is not None:
                return {"jsonrpc": "2.0", "id": mid, "result": value}
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32002, "message": "no such resource here"}}
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"no method {method}"}}

    def watch(self, stop: threading.Event) -> None:
        while not stop.wait(POLL):
            try:
                self.hub.refresh_session()
            except HerdrError as exc:
                print(f"cos-mcp: labelling its session: {exc}", file=sys.stderr)
            if self.wait_for_ready and not self.bridge_channel and not self.ready.is_set():
                continue
            if self.ready.is_set():
                feedback_tools.deliver(self.hub, started=self.feedback_started.is_set())
                try:
                    with self.hub.lock:
                        self.hub.take_pending()  # answers kept while this manager wasn't running
                except Exception as exc:  # never stops the delivery below
                    print(f"cos-mcp: pending answers: {exc}", file=sys.stderr)
            try:
                with self.hub.lock:
                    self.hub.permission_pass()
            except Exception as exc:  # another pass can retry a failed escalation
                print(f"cos-mcp: moving permission requests up: {exc}", file=sys.stderr)
            try:
                with self.hub.lock:
                    self._dispatch_messages()
                    advance_pending(self.hub)
            except Exception as exc:  # one bad message must not end the delivery
                print(f"cos-mcp: delivering: {exc}", file=sys.stderr)
            if self.hub.channel or self.hub.me:     # a dialog nothing relays: on the channel or not
                try:
                    with self.hub.lock:
                        self.hub.relay_pass()
                except Exception as exc:  # never stops the delivery
                    print(f"cos-mcp: permission prompts: {exc}", file=sys.stderr)

    def startup_turn_over(self) -> bool:
        """Hold pushed signals until the session's startup turn has ended.

        A batch pushed while Claude Code works joins that turn as a queued command; a wake should be
        a turn of its own. The hold ends when Herdr shows the terminal at rest after a turn: one that
        called a hub tool (the startup loads `feedback_guide` first), or one seen working here. A
        Herdr error is "not known yet". A typed session checks the prompt per batch instead, and pi's
        bridge queues for itself; outside Herdr, or STARTUP_LIMIT after the session started,
        nothing waits.
        """
        if self.startup_over or self.typed_signals or self.bridge_channel or not self.hub.me:
            return True
        try:
            status = self._terminal_status()
        except HerdrError:
            status = ""  # not known yet: ask again on the next attempt
        self.startup_worked = self.startup_worked or status == "working"
        turned = self.feedback_started.is_set() or self.startup_worked
        if (status is None or (turned and status in AT_REST)
                or time.monotonic() - self.startup_since >= STARTUP_LIMIT):
            self.startup_over = True
        return self.startup_over

    def _terminal_status(self) -> str | None:
        """Herdr's status of this session's terminal; None when Herdr doesn't list it as live."""
        h = self.hub
        snap = h.herdr.snapshot()
        if h.me not in snap.live:
            return None
        found = (term.get("status") for space in snap.spaces for tab in space.get("tabs", [])
                 for term in snap.live_terminals(tab) if term.get("terminal") == h.me)
        return next(found, None) or ""

    def _dispatch_messages(self) -> None:
        self.hub.dispatch.run_once()
        if self.hub.durable_messages and not self.hub.messages_waiting_to_push():
            self.messages_ready.set()

    def type_signals(self, lines: list[str]) -> bool:
        """Keep busy terminal batches in the queue."""
        return self._type_batch("\n".join(lines), "signals", "signals")

    def _bus_push(self, content: str, meta: dict[str, str]) -> None:
        if not self._type_batch(content, meta["sender"], meta["kind"]):
            raise PromptBusyError

    def _type_batch(self, content: str, sender: str, kind: str) -> bool:
        """Leave the batch on disk until the manager's own Codex prompt can take it."""
        h = self.hub
        try:
            snap = h.herdr.snapshot()
            identity = h.herdr.labels_of(h.me)
            if identity.get("cos.pid") != str(h.pid) or identity.get("cos.role") != h.role:
                return False
            if snap.live.get(h.me, {}).get("agent") != "codex":
                return False
            at_rest = any(
                term.get("terminal") == h.me and term.get("status") in AT_REST
                for space in snap.spaces for tab in space.get("tabs", [])
                for term in snap.live_terminals(tab)
            )
            if not at_rest:
                return False
            msg = hub.message(hub.Agent(sender, sender), h.me, content, kind)
            h.herdr.send(h.me, hub.render(msg, typed=True, receiver_has_hub=True, can_answer=False))
        except HerdrError as exc:
            sys.stderr.write(f"cos-mcp: typed signals still pending: {exc}\n")
            return False
        return True

    def watch_signals(self, stop: threading.Event) -> None:
        home = self.hub.inst.home

        def log(line: str) -> None:
            print(line, file=sys.stderr)

        def push(lines: list[str]) -> bool:
            if not self.startup_turn_over():
                return False  # the batch stays queued; the watch tries again a second later
            self.channel("\n".join(lines), {"sender": "signals", "kind": "signals"})
            return True

        try:
            # Homes without core sources still run only their local sources.
            defaults = (CODE / "core" / "sources",) if (home / "core" / "sources").is_dir() else ()
            # The home's own sources reload when their files change; core's wait for a restart.
            sources = source_reload.HomeSources(*defaults, folder=home / "sources", home=home, log=log)
            watcher = watch.Watch(sources.load(), home / ".signals", clock=self.hub.now, log=log,
                                  scope=self.hub.inst.scope, reload=sources.check)
            while not stop.is_set():
                with suppress(PiChannelUnavailableError):
                    watcher.wait(self.type_signals if self.typed_signals else push,
                                 stop=stop, delivery=self.signal_delivery)
                    break
                stop.wait(POLL)  # The batch stays on disk until the bridge reconnects.
        except Exception as exc:  # a failed push leaves the batch pending; the hub still serves
            print(f"cos-mcp: signal watch stopped: {exc}", file=sys.stderr)

    def _start_signal_worker(self, stop: threading.Event) -> threading.Thread:
        def after_messages() -> None:
            while self.hub.durable_messages and not self.messages_ready.is_set():
                if stop.wait(POLL):
                    return
            if self.bus_signals:
                self.hub.start_bus_connector(stop, self._bus_push if self.typed_signals else None,
                                             ready=self.startup_turn_over)
            else:
                self.watch_signals(stop)

        worker = threading.Thread(target=after_messages, daemon=True)
        worker.start()
        return worker

    def _start_workers(self, stop: threading.Event) -> threading.Thread:
        threading.Thread(target=self.watch, args=(stop,), daemon=True).start()
        threading.Thread(target=callbacks_tool.watch, args=(self.hub, stop, POLL), daemon=True).start()
        doctor = threading.Thread(target=feedback_worker.watch, args=(self.hub, stop, os.environ), daemon=True)
        doctor.start()
        return doctor

    def serve(self, lines: Iterable[str]) -> None:
        """Serve the wire while delivery and Doctor run independently."""
        stop = threading.Event()
        doctor = None if self.migration else self._start_workers(stop)
        worker = None
        try:
            for line in lines:
                if not line.strip():
                    continue
                try:
                    msg = json.loads(line)
                except ValueError:
                    self.write({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
                    continue
                reply = self.handle(msg) if isinstance(msg, dict) else None
                if reply is not None:
                    self.write(reply)
                # Herdr still has to submit the launch prompt when MCP first connects.
                started = not self.typed_signals or (
                    isinstance(msg, dict) and msg.get("method") == "tools/call"
                )
                if (self.hub_signals or self.bus_signals) and worker is None and self.ready.is_set() and started:
                    worker = self._start_signal_worker(stop)
        finally:
            stop.set()
            if doctor is not None:
                doctor.join(timeout=2)
            if worker is not None and self.bus_signals:
                worker.join()
            elif worker is not None:
                with self.signal_delivery:
                    pass  # Finish saving a written batch without waiting for a source poll.
            if not self.migration:
                self._withdraw_permissions()

    def _withdraw_permissions(self) -> None:
        if self.hub.channel or self.hub.me:
            try:
                with self.hub.lock:
                    self.hub.withdraw_all("Its session ended before it was answered.")
            except (HerdrError, OSError, ValueError) as exc:
                sys.stderr.write(f"cos-mcp: permission prompts: {exc}\n")


def take_wire() -> tuple[int, TextIO]:
    """Move the MCP wire off fds 0 and 1, so no process the hub starts inherits it.

    Every subprocess inherits fds 0-2. stdin is a socket shared with Claude Code, and a child that
    sets O_NONBLOCK on it sets it for the hub too, because the flag belongs to the open file, not
    the fd. The hub's next read then gets EAGAIN, Python's line reader takes that for EOF, and the
    hub ends cleanly, unregistering, right after its next reply (12-21: the manager's hub died twice
    this way, and Claude Code never noticed). The wire moves to fresh close-on-exec fds; children
    get /dev/null on 0 and the hub's stderr on 1.
    """
    sys.stdout.flush()
    read_fd, write_fd = os.dup(0), os.dup(1)        # os.dup: not inheritable
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)
    os.dup2(2, 1)
    for fd in (read_fd, write_fd):
        os.set_blocking(fd, True)
    return read_fd, os.fdopen(write_fd, "w", encoding="utf-8", errors="replace")


def wire_lines(fd: int) -> Iterator[str]:
    """The wire's lines until a real EOF.

    EAGAIN means something made the file non-blocking: restore blocking and read again.
    """
    buf = b""
    while True:
        try:
            chunk = os.read(fd, 65536)
        except BlockingIOError:
            sys.stderr.write("cos-mcp: the wire was made non-blocking; restored\n")
            os.set_blocking(fd, True)
            continue
        if not chunk:
            break
        buf += chunk
        *done, buf = buf.split(b"\n")
        for line in done:
            yield line.decode("utf-8", errors="replace")
    if buf:
        yield buf.decode("utf-8", errors="replace")


def serve_session(h: Hub, me: str, make_server: Callable[[Hub], Server]) -> int:
    """Register the session, serve stdio, and unregister on exit."""
    # The real process takes the wire first (register and setup start subprocesses too); a test
    # that hands in its own sys.stdin keeps its streams.
    read_fd, out = take_wire() if sys.stdin is sys.__stdin__ else (None, None)
    registered = False
    try:
        if h.me and h.herdr.available():
            try:
                h.register()
                registered = True
            except HerdrError as exc:
                sys.stderr.write(f"cos-mcp: registering {me}: {exc}\n")
        server = make_server(h)
        if read_fd is not None and out is not None:
            server.out = out
            server.serve(wire_lines(read_fd))
        elif server.hub_signals or server.bus_session:
            # Keep the wire separate from sources and Attention dispatch.
            sys.stdout.flush()
            with os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding=sys.stdout.encoding,
                           errors=sys.stdout.errors) as test_out:
                os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
                server.out = test_out
                server.serve(sys.stdin)
        else:
            server.serve(sys.stdin)
    finally:
        if registered:
            try:
                h.unregister()
            except HerdrError:
                pass
        if read_fd is not None and out is not None:
            out.close()
            os.close(read_fd)
    return 0
