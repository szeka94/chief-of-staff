#!/usr/bin/env python3
"""The hub: one MCP server through which the manager and the initiative managers talk to each other,
start and stop initiatives, and open, read, nudge and close agents.

    python3 core/bin/cos-mcp.py --home <home>

Claude Code starts it (stdio) in every manager and initiative manager session; core/lib/hub.py
builds the arguments that do that. `--home` says whose session it is: the manager's home, or an
initiative manager's `initiatives/<i>/` (its manager.toml [instance]). Every session runs the same
program on the same files, so there is one hub, not one per pair, and no daemon to keep up.

**Messages** are the mailbox files of docs/GUIDE.md section 12, written by `send`: manager →
initiative manager into `initiatives/<i>/inbox/` (task, ticket), initiative manager → manager into
its `outbox/` (report, escalation, decision). Files stay the record: git, the journal, the signal
sources that wake a session without the hub all keep working.

**Push.** The server watches the mailboxes its session receives from (the manager: every initiative
manager's outbox; an initiative manager: its inbox) and sends each new entry into the session as a
Claude Code channel message (`notifications/claude/channel`), which wakes it when idle. Entries
already there when it starts are left to `read_messages` and the signal watch.

**Scope.** An initiative manager acts on its own initiative only. Nobody types into a manager's or
an initiative manager's terminal: they get messages through `send`.

Python 3.9+, standard library only.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

CODE = Path(os.path.abspath(__file__)).resolve().parents[2]
sys.path.insert(0, str(CODE / "core" / "lib"))

import importlib.util  # noqa: E402

import hub  # noqa: E402
import initiative as ini_lib  # noqa: E402
import instance  # noqa: E402
from herdr import Herdr, HerdrError  # noqa: E402

_spec = importlib.util.spec_from_file_location("cos", CODE / "core" / "bin" / "cos.py")
cos_cli = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cos_cli)

PROTOCOL = "2025-06-18"     # answered when the client names none
POLL = 2.0                  # seconds between two looks at the mailboxes
READ_LINES = 40             # lines `read_agent` returns by default
MANAGER_SPACE = "👑 manager"


class Refused(Exception):
    """A tool call that can't be done as asked; the message says why, for the agent."""


def _schema(props: Dict[str, dict], required: List[str]) -> dict:
    return {"type": "object", "properties": props, "required": required, "additionalProperties": False}


S = {"type": "string"}
WORDS = {"type": "array", "items": S, "description": "parts or profiles from its initiative.toml; none: its default profile"}


class Hub:
    def __init__(self, home: Path, herdr=None, notify: Optional[Callable[[str, Dict[str, str]], None]] = None,
                 sleep=time.sleep, clock=time.monotonic, poll: float = 1.0) -> None:
        self.inst = instance.load(home)
        self.manager_home = home if self.inst.kind == "manager" else self.inst.parent
        self.herdr = herdr if herdr is not None else Herdr()
        self.notify = notify or (lambda content, meta: None)
        self.sleep, self.clock, self.poll = sleep, clock, poll
        self.seen = {p for p in self.incoming()}
        self.lock = threading.Lock()

    @property
    def me(self) -> str:
        return self.inst.initiative if self.inst.kind == "initiative" else "manager"

    # --- the tools ---------------------------------------------------------------------------

    def tools(self) -> List[dict]:
        manager = self.inst.kind == "manager"
        to = ("an initiative that has an initiative manager" if manager else '"manager"')
        kinds = list(instance.ENTRY_KINDS["inbox" if manager else "outbox"])
        mine = "" if manager else f" (yours: {self.inst.initiative})"
        out = [
            ("send", "Send a message: the one way to reach " + ("an initiative manager" if manager else "the manager")
             + ". It lands as a mailbox file and wakes the receiver. "
             + ("task: work to do; ticket: one to file on its board." if manager else
                "report: worth knowing; escalation: stuck or beyond your authority; decision: only the "
                "owner can decide, your recommendation in the body."),
             _schema({"to": {**S, "description": to}, "kind": {"type": "string", "enum": kinds},
                      "title": {**S, "description": "one short line"},
                      "body": {**S, "description": "what happened, the evidence, the ask or recommendation, links"}},
                     ["to", "kind", "title", "body"]), self.send),
            ("read_messages", "The newest messages sent to you, whole, newest first.",
             _schema({"limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 5}}, []),
             self.read_messages),
            ("status", "What runs: every initiative, one line each, or one initiative part by part" + mine + ".",
             _schema({"initiative": S}, []), self.status),
            ("start", "Start an initiative's parts (cos run): only what isn't running, each part's needs first" + mine + ".",
             _schema({"initiative": S, "words": WORDS}, ["initiative"]), self.start),
            ("stop", "Stop an initiative's parts (cos stop), last first; a working agent only with force" + mine + ".",
             _schema({"initiative": S, "words": WORDS, "force": {"type": "boolean", "default": False}},
                     ["initiative"]), self.stop),
            ("check", "Validate initiative.toml after you edit it (cos check)" + mine + ".",
             _schema({"initiative": S}, []), self.check),
            ("agents", "The tabs in an initiative's space: each terminal's address, program and status" + mine + ".",
             _schema({"initiative": S}, ["initiative"]), self.agents),
            ("open_agent", "Open an agent in a new tab of an initiative's space, through the initiative's "
             "launcher, with a first message (usually: Read <brief path> and follow it.)" + mine + ".",
             _schema({"initiative": S, "tab": {**S, "description": "the tab's name: the topic"},
                      "task": {**S, "description": "its first message, one line"},
                      "folder": {**S, "description": "where it starts; default: the initiative's folder"}},
                     ["initiative", "tab", "task"]), self.open_agent),
            ("read_agent", "An agent's screen (and history above it).",
             _schema({"address": {**S, "description": "its terminal, e.g. t7 (from agents)"},
                      "lines": {"type": "integer", "minimum": 0, "maximum": 2000, "default": READ_LINES}},
                     ["address"]), self.read_agent),
            ("tell_agent", "Type one message into an agent and press Enter. Not for the manager or an "
             "initiative manager: send reaches them.",
             _schema({"address": S, "text": S}, ["address", "text"]), self.tell_agent),
            ("close_agent", "Close an agent's tab when its work has landed; a working agent only with force. "
             "Parts of initiative.toml stop with stop.",
             _schema({"initiative": S, "tab": S, "force": {"type": "boolean", "default": False}},
                     ["initiative", "tab"]), self.close_agent),
        ]
        if manager:
            out.append(("new_initiative", "Scaffold initiatives/<name>/ (charter, state, initiative.toml) "
                        "and open its space (cos new).",
                        _schema({"name": S, "folder": {**S, "description": "its own folder, if it has one"}},
                                ["name"]), self.new_initiative))
        return [{"name": n, "description": d, "inputSchema": s, "handler": h} for n, d, s, h in out]

    def call(self, name: str, args: dict) -> str:
        tool = next((t for t in self.tools() if t["name"] == name), None)
        if tool is None:
            raise Refused(f"no tool {name!r} here")
        with self.lock:
            return tool["handler"](**args)

    # --- messages ----------------------------------------------------------------------------

    def boxes(self) -> List[Tuple[str, Path]]:
        """(sender, folder) for every mailbox this session receives from."""
        if self.inst.kind == "initiative":
            return [("manager", self.inst.home / "inbox")]
        return [(name, folder / "outbox")
                for name, folder in sorted(instance.initiative_managers(self.manager_home).items())]

    def incoming(self) -> List[Path]:
        return [p for _, box in self.boxes() if box.is_dir()
                for p in sorted(box.iterdir()) if p.suffix == ".md" and not p.name.startswith(".")]

    def send(self, to: str, kind: str, title: str, body: str) -> str:
        if self.inst.kind == "initiative":
            if to != "manager":
                raise Refused('an initiative manager sends only to "manager"; workers get tell_agent')
            folder, initiative = self.inst.home / "outbox", self.inst.initiative
        else:
            managers = instance.initiative_managers(self.manager_home)
            if to not in managers:
                raise Refused(f"{to!r} has no initiative manager (those that do: {', '.join(managers) or 'none'}); "
                              "for one without, open an agent there (open_agent)")
            folder, initiative = managers[to] / "inbox", to
        try:
            path = instance.write_entry(folder, kind, initiative, title, body)
        except ValueError as exc:
            raise Refused(str(exc)) from None
        return f"sent: {path}"

    def read_messages(self, limit: int = 5) -> str:
        files = sorted(self.incoming(), key=lambda p: p.name, reverse=True)[:limit]
        if not files:
            return "no messages"
        return "\n\n".join(f"## {p}\n{p.read_text(encoding='utf-8').strip()}" for p in files)

    def poll_once(self, now: Optional[float] = None) -> int:
        """Push every entry that arrived since the last look; returns how many."""
        now = time.time() if now is None else now
        pushed = 0
        for sender, box in self.boxes():
            if not box.is_dir():
                continue
            for path in sorted(box.iterdir()):
                if path in self.seen or path.suffix != ".md" or path.name.startswith("."):
                    continue
                if now - path.stat().st_mtime < instance.SETTLE:
                    continue
                self.seen.add(path)
                try:
                    meta = instance.read_entry(path, box.name)
                except (OSError, ValueError) as exc:
                    self.notify(f"A message from {sender} could not be read ({exc}): {path}",
                                {"sender": sender, "file": str(path)})
                    pushed += 1
                    continue
                body = path.read_text(encoding="utf-8").split("---", 2)[-1].strip()
                self.notify(f"{meta['kind']} from {sender}: {meta['title']}\n\n{body}\n\n(file: {path})",
                            {"sender": sender, "kind": meta["kind"], "file": str(path)})
                pushed += 1
        return pushed

    # --- initiatives, through cos ------------------------------------------------------------

    def mine(self, initiative: str) -> str:
        if self.inst.kind == "initiative" and initiative != self.inst.initiative:
            raise Refused(f"an initiative manager acts on its own initiative only ({self.inst.initiative})")
        if not ini_lib.NAME.fullmatch(initiative or ""):
            raise Refused(f"{initiative!r} is not an initiative name")
        return initiative

    def cos(self, run: Callable[["cos_cli.Cos"], int]) -> str:
        out = io.StringIO()
        with tempfile.TemporaryFile("w+") as child:      # what the stack CLIs print; never our stdout
            c = cos_cli.Cos(self.manager_home, herdr=self.herdr, out=out, child_out=child,
                            sleep=self.sleep, clock=self.clock, poll=self.poll)
            rc = run(c)
            text = out.getvalue().rstrip()
            if rc != 0:
                child.seek(0)
                tail = child.read().strip().splitlines()[-20:]
                if tail:
                    text += "\n\nits commands printed (last lines):\n" + "\n".join(tail)
                raise Refused(text or f"exit {rc}")
        return text or "done"

    def status(self, initiative: str = "") -> str:
        if self.inst.kind == "initiative":
            initiative = initiative or self.inst.initiative
        name = self.mine(initiative) if initiative else None
        return self.cos(lambda c: c.status(name))

    def start(self, initiative: str, words: Optional[List[str]] = None) -> str:
        name = self.mine(initiative)
        return self.cos(lambda c: c.run(name, list(words or [])))

    def stop(self, initiative: str, words: Optional[List[str]] = None, force: bool = False) -> str:
        name = self.mine(initiative)
        if self.inst.kind == "initiative" and ini_lib.MANAGER in self.load(name).words(list(words or [])):
            raise Refused("an initiative manager doesn't stop itself: ask the manager (send)")
        return self.cos(lambda c: c.stop(name, list(words or []), force))

    def check(self, initiative: str = "") -> str:
        if self.inst.kind == "initiative":
            initiative = initiative or self.inst.initiative
        name = self.mine(initiative) if initiative else None
        return self.cos(lambda c: c.check(name))

    def new_initiative(self, name: str, folder: str = "") -> str:
        if not ini_lib.NAME.fullmatch(name or ""):
            raise Refused(f"{name!r}: use letters, digits, - and _")
        return self.cos(lambda c: c.new(name, folder or None))

    # --- agents ------------------------------------------------------------------------------

    def load(self, name: str) -> "ini_lib.Initiative":
        ini = ini_lib.load(self.manager_home, name)
        if ini.problems:
            raise Refused(f"{name}: initiative.toml has {len(ini.problems)} problem(s): "
                          + "; ".join(ini.problems) + " (check)")
        return ini

    def snapshot(self):
        if not self.herdr.available():
            raise Refused("herdr-app and hc aren't on PATH: agents live in the Herdr GUI")
        try:
            return self.herdr.snapshot()
        except HerdrError as exc:
            raise Refused(f"Herdr: {exc}") from None

    def agents(self, initiative: str) -> str:
        ini = self.load(self.mine(initiative))
        snap = self.snapshot()
        space = snap.space(ini.space)
        if space is None:
            return f"{initiative}: its space {ini.space!r} isn't open (start, or open_agent)"
        parts = {p.tab: p.name for p in ini.parts.values() if p.in_tab}
        lines = [f"{initiative}: space {ini.space}"]
        for tab in space.get("tabs", []):
            name = tab.get("name") or "?"
            role = parts.get(name)
            role = ("initiative manager: send reaches it" if role == ini_lib.MANAGER
                    else f"part {role}" if role else "agent tab")
            terms = snap.live_terminals(tab)
            if not terms:
                lines.append(f"  {name}: its program ended ({role})")
            for t in terms:
                lines.append(f"  {name}: {t.get('terminal')} · {t.get('app') or 'no program'} · "
                             f"{t.get('status') or '?'} ({role})")
        return "\n".join(lines)

    def open_agent(self, initiative: str, tab: str, task: str, folder: str = "") -> str:
        ini = self.load(self.mine(initiative))
        if not ini.launcher:
            raise Refused(f"{initiative}: initiative.toml has no launcher, and an agent never starts as a "
                          "bare claude: add `launcher` (check)")
        if tab in ini.parts or tab == ini_lib.MANAGER:
            raise Refused(f"{tab!r} is a part of {initiative}: start it with start")
        task = " ".join(task.split())
        if not task:
            raise Refused("task is empty: the agent needs a first message")
        snap = self.snapshot()
        if snap.is_live(snap.tab(ini.space, tab)):
            raise Refused(f"{initiative} has a tab {tab!r} running already (agents); pick another name")
        part = ini_lib.Part(tab)
        part.launcher, part.task, part.tab = ini.launcher, task, tab
        part.folder = Path(os.path.expanduser(folder)).resolve() if folder else ini.folder
        part.env = dict(ini.env)
        if not part.folder.is_dir():
            raise Refused(f"{part.folder} is not a folder")
        return self.cos(lambda c: 0 if c.start_tab(ini, part, snap) else 1)

    def find(self, address: str) -> Tuple[str, dict, dict]:
        """(space name, tab, terminal) of a live terminal, checked against the scope and the rule."""
        snap = self.snapshot()
        for space in snap.spaces:
            for tab in space.get("tabs", []):
                for term in snap.live_terminals(tab):
                    if term.get("terminal") != address:
                        continue
                    name = space.get("name") or ""
                    if name == MANAGER_SPACE:
                        raise Refused("that is the manager: send reaches it")
                    owner = self.owner(name)
                    if self.inst.kind == "initiative" and owner != self.inst.initiative:
                        raise Refused(f"{address} is outside {self.inst.initiative}'s space")
                    return name, tab, term
        raise Refused(f"no live terminal {address!r} (agents lists them)")

    def owner(self, space: str) -> str:
        """The initiative whose space this is ("" when none)."""
        for name in ini_lib.names(self.manager_home):
            ini = ini_lib.load(self.manager_home, name)
            if ini.space == space:
                return name
        return space if (self.manager_home / "initiatives" / space).is_dir() else ""

    def read_agent(self, address: str, lines: int = READ_LINES) -> str:
        self.find(address)
        try:
            text = self.herdr.read(address, lines)
        except HerdrError as exc:
            raise Refused(f"Herdr: {exc}") from None
        return text.rstrip() or "(empty screen)"

    def tell_agent(self, address: str, text: str) -> str:
        space, tab, term = self.find(address)
        owner = self.owner(space)
        if owner and (tab.get("name") or "") == self.manager_tab(owner):
            raise Refused(f"that is {owner}'s initiative manager: send reaches it")
        if not term.get("app"):
            raise Refused(f"{address} runs no agent (a shell or a server): nothing typed")
        if term.get("status") == "blocked":
            raise Refused(f"{address} waits on a dialog (read_agent shows which): that is the owner's to answer")
        text = text.strip()
        if not text:
            raise Refused("text is empty")
        try:
            self.herdr.send(address, text)
        except HerdrError as exc:
            raise Refused(f"Herdr: {exc}") from None
        return f"typed into {address} ({space} / {tab.get('name')})"

    def manager_tab(self, initiative: str) -> str:
        ini = ini_lib.load(self.manager_home, initiative)
        part = ini.parts.get(ini_lib.MANAGER)
        return part.tab if part else ""

    def close_agent(self, initiative: str, tab: str, force: bool = False) -> str:
        ini = self.load(self.mine(initiative))
        if any(p.tab == tab for p in ini.parts.values() if p.in_tab):
            raise Refused(f"{tab!r} is a part of {initiative}: stop it with stop")
        snap = self.snapshot()
        found = snap.tab(ini.space, tab)
        if found is None:
            return f"{initiative} has no tab {tab!r}; nothing to close"
        if snap.working(found) and not force:
            raise Refused(f"its agent is working in {tab!r}; left it (force closes it)")
        try:
            self.herdr.do("tab.close", {"id": found["id"], "confirmed": True})
        except HerdrError as exc:
            raise Refused(f"Herdr: {exc}") from None
        return f"closed {initiative} / {tab}"


# --- MCP over stdio: one JSON-RPC message per line ----------------------------------------------

class Server:
    def __init__(self, hub: Hub, out=None) -> None:
        self.hub, self.out = hub, out or sys.stdout
        self.write_lock = threading.Lock()
        hub.notify = self.channel

    def write(self, message: dict) -> None:
        with self.write_lock:
            self.out.write(json.dumps(message, ensure_ascii=False) + "\n")
            self.out.flush()

    def channel(self, content: str, meta: Dict[str, str]) -> None:
        self.write({"jsonrpc": "2.0", "method": "notifications/claude/channel",
                    "params": {"content": content, "meta": meta}})

    def instructions(self) -> str:
        if self.hub.inst.kind == "manager":
            return ("The hub. Messages from initiative managers arrive as <channel source=\"cos\" "
                    "sender=\"<initiative>\" kind=\"…\" file=\"…\">: handle them as the initiative_report "
                    "signal says (the file is the record). Reach an initiative manager only with send.")
        return ("The hub. Messages from the manager arrive as <channel source=\"cos\" sender=\"manager\" "
                "kind=\"task|ticket\" file=\"…\">: handle them as the initiative_inbox signal says (the "
                "file is the record). Reach the manager only with send.")

    def handle(self, msg: dict) -> Optional[dict]:
        method, mid = msg.get("method"), msg.get("id")
        if mid is None:                       # a notification: nothing to answer
            return None
        if method == "initialize":
            version = (msg.get("params") or {}).get("protocolVersion") or PROTOCOL
            return {"jsonrpc": "2.0", "id": mid, "result": {
                "protocolVersion": version,
                "capabilities": {"tools": {}, "experimental": {"claude/channel": {}}},
                "serverInfo": {"name": hub.SERVER, "version": "1"},
                "instructions": self.instructions()}}
        if method == "ping":
            return {"jsonrpc": "2.0", "id": mid, "result": {}}
        if method == "tools/list":
            tools = [{k: v for k, v in t.items() if k != "handler"} for t in self.hub.tools()]
            return {"jsonrpc": "2.0", "id": mid, "result": {"tools": tools}}
        if method == "tools/call":
            params = msg.get("params") or {}
            try:
                text, error = self.hub.call(params.get("name", ""), params.get("arguments") or {}), False
            except Refused as exc:
                text, error = str(exc), True
            except TypeError as exc:          # arguments the tool doesn't take
                text, error = f"bad arguments: {exc}", True
            except Exception as exc:          # noqa: BLE001 - the session gets the reason, the server lives on
                text, error = f"{type(exc).__name__}: {exc}", True
            return {"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": text}],
                                                             "isError": error}}
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"no method {method}"}}

    def watch(self, stop: threading.Event) -> None:
        while not stop.wait(POLL):
            try:
                with self.hub.lock:
                    self.hub.poll_once()
            except Exception as exc:          # noqa: BLE001 - a bad mailbox must not end the watch
                print(f"cos-mcp: watching the mailboxes: {exc}", file=sys.stderr)

    def serve(self, lines) -> None:
        stop = threading.Event()
        threading.Thread(target=self.watch, args=(stop,), daemon=True).start()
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
        finally:
            stop.set()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--home", required=True, help="the manager's home, or an initiative manager's initiatives/<i>/")
    args = ap.parse_args(argv)
    try:
        h = Hub(Path(os.path.expanduser(args.home)).resolve())
    except (OSError, ValueError) as exc:
        print(f"cos-mcp: {exc}", file=sys.stderr)
        return 1
    Server(h).serve(sys.stdin)
    return 0


if __name__ == "__main__":
    sys.exit(main())
