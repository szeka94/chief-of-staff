"""The debug trace: one JSON line per agent event and per Herdr event, for whoever debugs cos.

Agents' Claude Code hooks call `core/bin/cos-trace.py hook`; the Herdr follower
(`cos-trace.py follow`, started by the first traced session) records terminal events from
`hc events` and the window's errors from `herdr-app status`. `cos logs` reads both.

Nothing here may slow an agent down or leak a secret: the hook prints nothing, always exits 0,
keeps short values only, and redacts anything shaped like a credential or an environment value.
docs/DEBUGGING.md says where every log is.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import select
import subprocess
import sys
import time
from collections.abc import Callable, Iterable, Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import IO

ROOT = Path(__file__).resolve().parents[2]
KEEP_DAYS = 14
MAX_MB = 100  # per file and day; past it the day's file stops growing
APP_LOG_MB = 20  # the window's own output, copied aside and emptied past this
SHORT = 160  # longest string value kept as is
CONTENT = {  # what an agent writes or reads: lengths only, never the text
    "content",
    "new_string",
    "old_string",
    "oldText",
    "newText",
    "prompt",
    "message",
    "body",
    "text",
    "edits",
    "new_source",
    "query_text",
    "data",
    "html",
    "markdown",
    "patch",
    "diff",
    "stdin",
    "input",
}
LONG = {"command", "url", "file_path", "path"}  # kept up to 300 characters
SECRET_KEY = re.compile(r"(?i)(token|secret|passw|pwd|api[-_]?key|apikey|auth|credential|cookie|private)")
HUB_HEADS = ("[cos hub]", "<channel", "<hc")
Record = dict[str, object]

_REDACTIONS = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(-----END [A-Z ]*PRIVATE KEY-----|$)"), "<private-key>"),
    (re.compile(r"(?i)\b(bearer|basic|token)\s+[A-Za-z0-9._~+/=-]{8,}"), r"\1 <redacted>"),
    (
        re.compile(
            r"(?i)(?<![\w-])(\w*-(?=[\w-]*(?:token|secret|passw|api[-_]?key|credential|cookie))[\w-]*)(=|\s+)"
            r"(\"[^\"]*\"|'[^']*'|\S+)"
        ),
        r"\1\2<redacted>",
    ),
    (
        re.compile(
            r"(?i)(?<![\w.-])((?=[\w.-]*(?:token|secret|password|passwd|api[-_]?key|authorization|cookie))[\w.-]*\"?"
            r"\s*[:=]\s*)(\"[^\"]*\"|'[^']*'|[^\s,;&|]+)"
        ),
        r"\1<redacted>",
    ),
    (re.compile(r"\b([A-Z][A-Z0-9_]{1,})=(\"[^\"]*\"|'[^']*'|[^\s;&|]+)"), r"\1=<v>"),  # env values
    (re.compile(r"(://)[^/\s:@]+:[^@\s/]+@"), r"\1<redacted>@"),
    (re.compile(r"([?&][^=\s&#]+=)[^&\s#\"']+"), r"\1<v>"),  # URL query values
    (
        re.compile(
            r"\b(sk-[A-Za-z0-9_-]{12,}|gh[opsur]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|xox[abposr]-[\w-]{10,}"
            r"|AKIA[0-9A-Z]{16}|AIza[\w-]{30,}|eyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,})"
        ),
        "<redacted>",
    ),
]
_DENSE = re.compile(r"[A-Za-z0-9_+=-]{32,}")


# --- settings ------------------------------------------------------------------------------------


def log_dir() -> Path:
    """`COS_TRACE_DIR`, else `$XDG_STATE_HOME/cos/trace`: outside every git tree."""
    if os.environ.get("COS_TRACE_DIR"):
        return Path(os.environ["COS_TRACE_DIR"]).expanduser()
    state = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(state) / "cos" / "trace"


def _section(home: Path, name: str) -> dict[str, str]:
    """One table of the home's manager.toml, read by hand: the hook runs on every tool call."""
    try:
        text = (home / "manager.toml").read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return {}
    found: dict[str, str] = {}
    inside = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if line.startswith("["):
            inside = line == f"[{name}]"
        elif inside and "=" in line:
            key, _, value = line.partition("=")
            found[key.strip()] = value.strip().strip('"')
    return found


def _debug_section(home: Path) -> dict[str, str]:
    return _section(home, "debug")


def switch_home(home: Path | None = None) -> Path:
    """The manager home whose `[debug]` is the switch.

    The given home, else `MANAGER_HOME`, else this checkout; an initiative manager's home gives way
    to the parent it names. The checkout is the home only in a clone run in place: with the code
    apart from the home, its manager.toml is not the one the owner edits.
    """
    found = home or (Path(os.environ["MANAGER_HOME"]) if os.environ.get("MANAGER_HOME") else ROOT)
    instance = _section(found, "instance")
    if instance.get("kind") == "initiative" and instance.get("parent"):
        return Path(instance["parent"])
    return found


def enabled(home: Path = ROOT) -> bool:
    """The one switch: `COS_TRACE=0|1` wins, else manager.toml `[debug] trace` (default off)."""
    env = os.environ.get("COS_TRACE", "").strip().lower()
    if env:
        return env not in ("0", "false", "off", "no")
    return _debug_section(home).get("trace", "false").lower() == "true"


def _number(home: Path, key: str, default: int) -> int:
    try:
        return max(1, int(_debug_section(home).get(key, default)))
    except ValueError:
        return default


# --- redaction and summaries --------------------------------------------------------------------


def redact(text: str, limit: int = SHORT) -> str:
    """Credentials, env values and dense key-like strings out; then cut to `limit`."""
    for pattern, repl in _REDACTIONS:
        text = pattern.sub(repl, text)
    text = _DENSE.sub(lambda m: f"<redacted:{len(m.group(0))}>" if _keylike(m.group(0)) else m.group(0), text)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _keylike(word: str) -> bool:
    """Mixed case and digits: a token, not a branch name, a SHA or a uuid."""
    return any(c.isupper() for c in word) and any(c.islower() for c in word) and any(c.isdigit() for c in word)


def _size(value: object) -> int:
    return len(value) if isinstance(value, (str, list, dict)) else len(json.dumps(value, default=str))


def _value(key: str, value: object) -> object:
    """One input value as the trace keeps it."""
    if SECRET_KEY.search(key) and value not in (None, "", False):
        result: object = "<redacted>"
    elif key in CONTENT:
        result = {"len": _size(value)}
    elif value is None or isinstance(value, (bool, int, float)):
        result = value
    elif isinstance(value, str):
        result = redact(value, 300 if key in LONG else SHORT)
    elif isinstance(value, list):
        result = {"items": len(value)}
    elif isinstance(value, dict):
        result = {"keys": sorted(value)[:12]}
    else:
        result = type(value).__name__
    return result


def summarize_input(data: object) -> object:
    """Every key the tool got, each value short and safe."""
    if not isinstance(data, dict):
        return _value("input", data)
    return {k: _value(k, v) for k, v in data.items() if not str(k).startswith("_")}


def summarize_output(data: object) -> Record:
    """Sizes and flags of a tool's result, never its text."""
    if data is None:
        return {}
    if not isinstance(data, dict):
        return {"len": _size(data)}
    out: Record = {key: len(data[key]) for key in ("stdout", "stderr") if isinstance(data.get(key), str)}
    for key in ("interrupted", "is_error", "isError", "exit_code", "exitCode", "code"):
        if isinstance(data.get(key), (bool, int)):
            out[key] = data[key]
    if isinstance(data.get("status"), str):
        out["status"] = redact(data["status"], 40)
    if isinstance(data.get("error"), str):
        out["error"] = redact(data["error"], 300)
    return out or {"len": _size(data)}


# --- identity ------------------------------------------------------------------------------------


def _labels(terminal: str) -> dict[str, str]:
    """The terminal's cos labels from Herdr core; empty when it can't say."""
    try:
        res = subprocess.run(["hc", "get", terminal, "--json"], capture_output=True, text=True, timeout=2, check=False)
        labels = json.loads(res.stdout).get("labels", {}) if res.returncode == 0 else {}
    except (OSError, ValueError, subprocess.SubprocessError, AttributeError):
        return {}
    if not isinstance(labels, dict):
        return {}
    return {k: str(v) for k, v in labels.items() if k.startswith("cos") or k == "where"}


def identity(session: str, role: str, home: Path | None, *, refresh: bool) -> dict[str, str]:
    """Who this session is: its Herdr terminal and labels, cached per session."""
    cache = log_dir() / "sessions" / f"{re.sub(r'[^A-Za-z0-9-]', '', session)[:64] or 'unknown'}.json"
    if not refresh:
        try:
            cached = json.loads(cache.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cached = None
        if isinstance(cached, dict):
            return cached
    terminal = os.environ.get("HC_TERMINAL_ID", "")
    labels = _labels(terminal) if terminal else {}
    initiative = labels.get("cos.initiative", "")
    if not initiative and home is not None and role == "initiative-manager":
        initiative = _instance_initiative(home)
    who_role = labels.get("cos.role") or role or "agent"
    if who_role == "manager":
        who = "manager"
    elif who_role == "initiative-manager":
        who = f"im:{initiative or '?'}"
    else:
        who = f"{who_role}:{initiative}" if initiative else who_role
    ident = {"who": who, "term": terminal, "where": labels.get("where", "")}
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(ident), encoding="utf-8")
    except OSError:
        pass
    return ident


def _instance_initiative(home: Path) -> str:
    try:
        text = (home / "manager.toml").read_text(encoding="utf-8")
    except OSError:
        return home.name
    m = re.search(r'(?m)^\s*initiative\s*=\s*"([^"]+)"', text)
    return m.group(1) if m else home.name


# --- writing -------------------------------------------------------------------------------------


def now_iso() -> str:
    """Local time with milliseconds and offset: what every record's `t` holds."""
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="milliseconds")


def day_file(kind: str, day: str | None = None) -> Path:
    """`<trace>/<kind>-<day>.jsonl`; today when no day is given."""
    return log_dir() / f"{kind}-{day or time.strftime('%Y-%m-%d')}.jsonl"


def append(kind: str, record: Record, home: Path = ROOT) -> None:
    """One line, appended whole (O_APPEND), unless the day's file is past its cap."""
    path = day_file(kind)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        if path.stat().st_size > _number(home, "max_mb", MAX_MB) * 1_000_000:
            return
    except FileNotFoundError:
        pass
    line = json.dumps(record, ensure_ascii=False, separators=(",", ":"), default=str) + "\n"
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, line.encode("utf-8"))
    finally:
        os.close(fd)


def _unlink_before(path: Path, cutoff: float) -> None:
    try:
        if path.stat().st_mtime < cutoff:
            path.unlink()
    except OSError:
        pass


def prune(home: Path = ROOT) -> None:
    """Drop day files and session caches older than `[debug] keep_days`."""
    cutoff = time.time() - _number(home, "keep_days", KEEP_DAYS) * 86400
    folder = log_dir()
    for path in [*folder.glob("*-????-??-??.jsonl"), *folder.glob("sessions/*.json")]:
        _unlink_before(path, cutoff)


def _fail(exc: BaseException) -> None:
    """A broken hook must not break the agent: note it beside the logs and carry on."""
    try:
        folder = log_dir()
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / "trace-errors.log").open("a", encoding="utf-8") as fh:
            fh.write(f"{now_iso()} {type(exc).__name__}: {redact(str(exc), 300)}\n")
    except OSError:
        pass


# --- the hook ------------------------------------------------------------------------------------

_EVENTS = {
    "PreToolUse": "tool.pre",
    "PostToolUse": "tool.ok",
    "PostToolUseFailure": "tool.fail",
    "UserPromptSubmit": "prompt",
    "Stop": "stop",
    "SubagentStop": "subagent.stop",
    "PreCompact": "compact",
    "SessionStart": "session.start",
    "SessionEnd": "session.end",
    "Notification": "notify",
}


def _failure(payload: dict[str, object], _ident: dict[str, str]) -> Record:
    rec: Record = {"err": redact(str(payload.get("error", "")), 300)}
    if payload.get("is_interrupt"):
        rec["interrupted"] = True
    return rec


def _prompt(payload: dict[str, object], _ident: dict[str, str]) -> Record:
    """A prompt's length; a hub message's first line too, never the owner's words."""
    text = str(payload.get("prompt", ""))
    rec: Record = {"len": len(text)}
    head = text.lstrip()[:200]
    if head.startswith(HUB_HEADS):
        rec["hub"] = redact(head.splitlines()[0], 160)
    return rec


def _session_start(payload: dict[str, object], ident: dict[str, str]) -> Record:
    return {
        "source": payload.get("source", ""),
        "cwd": payload.get("cwd", ""),
        "where": ident.get("where", ""),
        "transcript": payload.get("transcript_path", ""),
        "mode": payload.get("permission_mode", ""),
        "model": payload.get("model", ""),
        "pid": os.getppid(),
    }


_DETAILS: dict[str, Callable[[dict[str, object], dict[str, str]], Record]] = {
    "PreToolUse": lambda p, _i: {"in": summarize_input(p.get("tool_input"))},
    "PostToolUse": lambda p, _i: {"out": summarize_output(p.get("tool_response"))},
    "PostToolUseFailure": _failure,
    "UserPromptSubmit": _prompt,
    "SessionStart": _session_start,
    "SessionEnd": lambda p, _i: {"reason": p.get("reason", "")},
    "PreCompact": lambda p, _i: {"trigger": p.get("trigger", "")},
    "Notification": lambda p, _i: {"msg": redact(str(p.get("message", "")), 160)},
    "SubagentStop": lambda p, _i: {"agent_id": p.get("agent_id", "")},
}


def hook_record(payload: dict[str, object], ident: dict[str, str]) -> Record:
    """The trace line for one hook call."""
    event = str(payload.get("hook_event_name", ""))
    rec: Record = {
        "t": now_iso(),
        "ev": _EVENTS.get(event, event),
        "who": ident.get("who", "agent"),
        "term": ident.get("term", ""),
        "sid": payload.get("session_id", ""),
    }
    if payload.get("agent_type"):
        rec["sub"] = payload["agent_type"]
    if payload.get("tool_name"):
        rec["tool"] = payload["tool_name"]
        rec["id"] = str(payload.get("tool_use_id", ""))
    detail = _DETAILS.get(event)
    if detail is not None:
        rec.update(detail(payload, ident))
    return rec


def run_hook(
    stdin: str, role: str, home: Path | None, *, if_untraced: bool = False, switch: Path | None = None
) -> None:
    """Called by Claude Code; prints nothing and never raises.

    `switch`: the manager home the hook was called for (switch_home), when the caller knows it.
    """
    try:
        switch = switch_home(switch or home)
        if not enabled(switch) or (if_untraced and _traced_elsewhere()):
            return
        payload = json.loads(stdin or "{}")
        event = payload.get("hook_event_name", "")
        session = str(payload.get("session_id", ""))
        ident = identity(session, role, home, refresh=event in ("SessionStart", "UserPromptSubmit"))
        append("agents", hook_record(payload, ident), switch)
        if event == "SessionStart":
            prune(switch)
            start_follower(switch)
    except Exception as exc:  # noqa: BLE001 - a hook must never fail the agent
        _fail(exc)


def _traced_elsewhere() -> bool:
    """For a user-level hook: the session's own settings already trace it (manager, initiative manager)."""
    if os.environ.get("MANAGER_HOME"):
        return True
    project = os.environ.get("CLAUDE_PROJECT_DIR", "")
    try:
        return "cos-trace.py" in Path(project, ".claude", "settings.json").read_text(encoding="utf-8")
    except OSError:
        return False


# --- the Herdr follower --------------------------------------------------------------------------


def start_follower(home: Path = ROOT) -> None:
    """Start `cos-trace.py follow` for this home's switch in the background unless one already runs."""
    if follower_pid():
        return
    script = ROOT / "core" / "bin" / "cos-trace.py"
    subprocess.Popen(
        [sys.executable, str(script), "follow", "--home", str(home)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def follower_pid() -> int:
    """The running follower's pid, or 0."""
    try:
        pid = int((log_dir() / "follow.pid").read_text().strip())
        os.kill(pid, 0)
    except (OSError, ValueError):
        return 0
    return pid


_TERMINAL_FIELDS = {
    "created": ("state", "cwd", "parent"),
    "finished": ("exit_code", "reason", "signal"),
    "foreground": ("name",),
}
_HERDR_LABELS = ("where", "herdr.space", "herdr.tab")


def _command(argv: object) -> str:
    """The program's name only: arguments can hold anything."""
    if not isinstance(argv, list) or not argv:
        return ""
    name = Path(str(argv[0])).name
    return f"{name} -c" if name in ("zsh", "bash", "sh") and "-c" in argv else name


def _herdr_detail(kind: str, data: dict[str, object]) -> Record:
    rec: Record = {}
    for key in _TERMINAL_FIELDS.get(kind, ()):
        value = data.get(key)
        if value is not None:
            rec[key] = redact(value, 200) if isinstance(value, str) else value
    if kind == "created":
        rec["cmd"] = _command(data.get("argv"))
    labels = data.get("labels")
    if isinstance(labels, dict):
        rec["labels"] = {k: v for k, v in labels.items() if k.startswith("cos") or k in _HERDR_LABELS}
    status = data.get("status")
    if kind == "status" and isinstance(status, dict):
        rec.update(
            app=status.get("app", ""), state=status.get("state", ""), msg=redact(str(status.get("msg", "")), 120)
        )
    if kind == "title":
        rec["title"] = redact(str(data.get("title", "")), 80)
    return rec


def herdr_record(event: dict[str, object]) -> Record | None:
    """One `hc events` notification as a short line; None for noise (heartbeats, sizes)."""
    params = event.get("params") if event.get("method") == "event" else None
    if not isinstance(params, dict):
        return None
    kind, data = str(params.get("type", "")), params.get("data") or {}
    if kind in ("size", "seen") or not isinstance(data, dict):
        return None
    rec: Record = {"t": now_iso(), "ev": f"hc.{kind}", "term": params.get("terminal", ""), "seq": params.get("seq")}
    rec.update(_herdr_detail(kind, data))
    return rec


def _window_errors() -> list[str] | None:
    try:
        res = subprocess.run(["herdr-app", "status"], capture_output=True, text=True, timeout=5, check=False)
        errors = json.loads(res.stdout).get("errors") if res.returncode == 0 else None
    except (OSError, ValueError, subprocess.SubprocessError, AttributeError):
        return None
    return [redact(e if isinstance(e, str) else json.dumps(e, ensure_ascii=False), 400) for e in errors or []]


def _cap_app_log() -> None:
    """Copy the window's output aside and empty it once it passes the cap (its writer appends)."""
    path = log_dir() / "herdr-app.log"
    try:
        if path.stat().st_size > APP_LOG_MB * 1_000_000:
            path.with_suffix(".log.1").write_bytes(path.read_bytes()[-APP_LOG_MB * 500_000 :])
            os.truncate(path, 0)
    except OSError:
        pass


class _Titles:
    """Track only the leading spinner, retaining meaningful title changes per terminal."""

    def __init__(self) -> None:
        self.last: dict[str, str] = {}
        self.skipped = 0

    def keep(self, rec: Record) -> bool:
        term = str(rec["term"])
        if rec["ev"] == "hc.title":
            title = re.sub(r"^[⠀-⣿]\s*", "", str(rec["title"]))
            if self.last.get(term) == title:
                self.skipped += 1
                return False
            self.last[term] = title
        elif rec["ev"] in ("hc.removed", "hc.finished", "hc.created"):
            self.last.pop(term, None)
        return True

    def report(self, home: Path) -> None:
        if self.skipped:
            append("herdr", {"t": now_iso(), "ev": "hc.title.coalesced", "count": self.skipped}, home)
            self.skipped = 0


def _record_event(line: bytes, home: Path, titles: _Titles | None = None) -> None:
    try:
        event = json.loads(line)
    except ValueError:
        return
    if not isinstance(event, dict):
        return
    if "terminals" in event:  # the snapshot each connection starts with
        live = [t for t in event["terminals"] if isinstance(t, dict) and t.get("state") != "finished"]
        roles = {t.get("address"): (t.get("labels") or {}).get("cos.role", "") for t in live}
        append("herdr", {"t": now_iso(), "ev": "hc.snapshot", "live": len(live), "terminals": roles}, home)
        return
    rec = herdr_record(event)
    if rec is not None and (titles is None or titles.keep(rec)):
        append("herdr", rec, home)


class _Window:
    """The checks the follower makes every 30 seconds: the switch, window errors, the caps."""

    def __init__(self, home: Path) -> None:
        self.home = home
        self.errors: list[str] | None = None
        self.next = 0.0

    def tick(self) -> bool:
        """False when the switch went off."""
        if time.time() < self.next:
            return True
        self.next = time.time() + 30
        if not enabled(self.home):
            return False
        errors = _window_errors()
        if errors is not None and errors != self.errors:
            append("herdr", {"t": now_iso(), "ev": "app.errors", "errors": errors}, self.home)
            self.errors = errors
        _cap_app_log()
        prune(self.home)
        return True


def _pump(stream: IO[bytes], window: _Window, home: Path) -> None:
    """Record one `hc events` connection until it ends or the switch goes off."""
    titles = _Titles()
    try:
        _consume(stream, window, home, titles)
    finally:
        titles.report(home)


def _consume(stream: IO[bytes], window: _Window, home: Path, titles: _Titles) -> None:
    pending = b""
    report = time.monotonic() + 30
    while window.tick():
        if time.monotonic() >= report:
            titles.report(home)
            report = time.monotonic() + 30
        ready, _, _ = select.select([stream], [], [], 30)
        if not ready:
            continue
        chunk = os.read(stream.fileno(), 1 << 16)
        if not chunk:
            return  # the core went away
        pending += chunk
        *lines, pending = pending.split(b"\n")
        for line in lines:
            _record_event(line, home, titles)


def follow(home: Path = ROOT) -> int:
    """Record Herdr terminal events and window errors until the switch goes off."""
    folder = log_dir()
    folder.mkdir(parents=True, exist_ok=True)
    lock = (folder / "follow.lock").open("w")  # held for the process's life
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return 0  # another follower runs
    (folder / "follow.pid").write_text(str(os.getpid()))
    append("herdr", {"t": now_iso(), "ev": "follow.start", "pid": os.getpid()}, home)
    window = _Window(home)
    while enabled(home):
        proc = subprocess.Popen(
            ["hc", "events", "--json"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            bufsize=0,
        )
        try:
            if proc.stdout is not None:
                _pump(proc.stdout, window, home)
        finally:
            proc.kill()
            proc.wait()
        if enabled(home):
            append("herdr", {"t": now_iso(), "ev": "follow.reconnect"}, home)
            time.sleep(5)
    append("herdr", {"t": now_iso(), "ev": "follow.stop", "why": "trace off"}, home)
    return 0


# --- reading -------------------------------------------------------------------------------------


def parse_since(text: str) -> datetime:
    """`10m`, `2h`, `1d`, `90s`, or an ISO time."""
    m = re.fullmatch(r"(\d+)([smhd])", text.strip())
    if m:
        unit = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days"}[m.group(2)]
        return datetime.now(timezone.utc).astimezone() - timedelta(**{unit: int(m.group(1))})
    parsed = datetime.fromisoformat(text)
    return parsed if parsed.tzinfo else parsed.astimezone()


def _rows(path: Path, kind: str, since: datetime) -> Iterator[Record]:
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            row = _parse(line)
            if row is not None and datetime.fromisoformat(str(row["t"])) >= since:
                row["_kind"] = kind
                yield row


def _parse(line: str) -> Record | None:
    try:
        row = json.loads(line)
    except ValueError:
        return None
    return row if isinstance(row, dict) and "t" in row else None


def read(kinds: Iterable[str], since: datetime) -> Iterator[Record]:
    """Records of those kinds from `since` on, in time order across files."""
    rows: list[Record] = []
    day = since.date()
    today = datetime.now(timezone.utc).astimezone().date()
    while day <= today:
        for kind in kinds:
            path = day_file(kind, day.isoformat())
            if path.exists():
                rows.extend(_rows(path, kind, since))
        day += timedelta(days=1)
    rows.sort(key=lambda r: str(r["t"]))
    return iter(rows)
