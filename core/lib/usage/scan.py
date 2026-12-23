"""An incremental index of the usage coding agents log, read-only on their logs.

Claude Code writes one transcript per conversation (`<config>/projects/<folder>/<session>.jsonl`,
a subagent's under `<session>/subagents/`), with the API's usage on each assistant message. A
message streamed in parts repeats its id and its usage on adjacent lines: each id counts once. pi
logs usage on each assistant message too (`~/.pi/agent/sessions/`). Codex logs a running total
(`~/.codex/sessions/**/rollout-*.jsonl`, `token_count` events): the index counts what each one
adds.

The index keeps, per log file, the byte offset it has read to and the usage it found there, summed
by hour, model and pricing tier. A later call reads only what was appended since, and only the
files written in the window asked about. Nothing of a conversation's text is kept: ids, the folder
it ran in, its launch setting (`--agent`), timestamps and numbers.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, cast

import codex_home
import paths
from usage.prices import LONG_PROMPT

VERSION = 1
RECENT_IDS = 64  # message ids remembered per file, to drop a streamed message's repeats
CLAUDE, PI, CODEX = "claude-code", "pi", "codex"
_UUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
_PI_NAME = re.compile(r".*_([0-9a-fA-F-]{36})\.jsonl$")
_LONG_MODELS = ("claude-haiku-5-5",)
_CODEX_TOTALS = ("input_tokens", "cached_input_tokens", "cache_write_input_tokens", "output_tokens")

# A bucket: [messages, input, output, write_5m, write_1h, write_unknown, read, largest prompt]
Bucket = list[int]


def state_home(env: Mapping[str, str]) -> Path:
    """`$XDG_STATE_HOME`, else `~/.local/state`."""
    return Path(env.get("XDG_STATE_HOME") or paths.user_home(env) / ".local" / "state")


def state_dir(env: Mapping[str, str]) -> Path:
    """COS_USAGE_DIR, else `$XDG_STATE_HOME/cos/usage`: the index survives a reboot, outside any git tree."""
    if env.get("COS_USAGE_DIR"):
        return Path(env["COS_USAGE_DIR"])
    return state_home(env) / "cos" / "usage"


@dataclass(frozen=True)
class Roots:
    """Where each harness keeps its logs."""

    claude: Path
    pi: Path
    codex: Path
    codex_workers: list[Path]  # one per initiative

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Roots:
        """Each harness's own folder, as it finds it: CLAUDE_CONFIG_DIR, PI_CODING_AGENT_DIR, CODEX_HOME."""
        home = paths.user_home(env)
        claude = Path(env["CLAUDE_CONFIG_DIR"]) if env.get("CLAUDE_CONFIG_DIR") else home / ".claude"
        pi = Path(env["PI_CODING_AGENT_DIR"]) if env.get("PI_CODING_AGENT_DIR") else home / ".pi" / "agent"
        codex = Path(env["CODEX_HOME"]) if env.get("CODEX_HOME") else home / ".codex"
        return cls(claude / "projects", pi / "sessions", codex / "sessions", codex_home.stores(home)[:-1])


@dataclass
class Log:
    """What the index knows of one log file."""

    path: str
    harness: str
    session: str = ""  # the conversation's id
    parent: str = ""  # a subagent's: its main conversation's id
    cwd: str = ""
    agent: str = ""  # Claude Code's --agent setting (manager, initiative-manager, …)
    entry: str = ""  # how it was started (cli, sdk-cli, …)
    first: float = 0.0
    last: float = 0.0
    size: int = 0
    offset: int = 0
    inode: int = 0
    ids: list[str] = field(default_factory=list)
    buckets: dict[str, Bucket] = field(default_factory=dict)
    model: str = ""  # codex: the model its turns run on now
    totals: list[int] = field(default_factory=list)  # codex: the running total last seen

    def to_json(self) -> dict[str, object]:
        """The record as the index file keeps it."""
        return {k: v for k, v in self.__dict__.items() if v not in ("", 0, 0.0, [], {})}

    @classmethod
    def from_json(cls, data: dict[str, object]) -> Log:
        """A record from the index file."""
        known = cls.__dataclass_fields__
        return cls(**cast("dict[str, Any]", {k: v for k, v in data.items() if k in known}))

    def add(self, when: float, model: str, tier: str, tokens: tuple[int, int, int, int, int, int]) -> None:
        """Count one message: (input, output, write_5m, write_1h, write_unknown, read)."""
        key = f"{int(when // 3600)}|{model}|{tier}"
        bucket = self.buckets.setdefault(key, [0, 0, 0, 0, 0, 0, 0, 0])
        bucket[0] += 1
        for i, value in enumerate(tokens):
            bucket[i + 1] += value
        prompt = tokens[0] + tokens[2] + tokens[3] + tokens[4] + tokens[5]
        bucket[7] = max(bucket[7], prompt)
        self.first = min(self.first, when) if self.first else when
        self.last = max(self.last, when)


def epoch(stamp: object) -> float:
    """An ISO timestamp as epoch seconds; 0 for none."""
    if not isinstance(stamp, str) or not stamp:
        return 0.0
    try:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _int(value: object) -> int:
    return value if isinstance(value, int) and value > 0 else 0


# --- reading one harness's lines -----------------------------------------------------------------


def _claude_meta(log: Log, line: bytes) -> None:
    """The folder, entry point and session from the first line that has them; the --agent setting."""
    if not log.cwd and b'"cwd"' in line:
        rec = _json(line)
        if isinstance(rec.get("cwd"), str):
            log.cwd = rec["cwd"]
            log.entry = str(rec.get("entrypoint") or "")
            if not log.parent:
                log.session = str(rec.get("sessionId") or log.session)
    if b'"agent-setting"' in line and not log.agent:
        rec = _json(line)
        if rec.get("type") == "agent-setting" and isinstance(rec.get("agentSetting"), str):
            log.agent = rec["agentSetting"]


def _first_time(log: Log, mid: str) -> bool:
    """Whether this message id is new here; a streamed message repeats its id on adjacent lines."""
    if mid and mid in log.ids:
        return False
    if mid:
        log.ids = [*log.ids, mid][-RECENT_IDS:]
    return True


def _claude_line(log: Log, line: bytes) -> None:
    _claude_meta(log, line)
    if b'"usage"' not in line or b'"assistant"' not in line:
        return
    rec = _json(line)
    msg = rec.get("message")
    if rec.get("type") != "assistant" or not isinstance(msg, dict) or not isinstance(msg.get("usage"), dict):
        return
    if not _first_time(log, str(msg.get("id") or rec.get("requestId") or "")):
        return
    model = str(msg.get("model") or "")
    if not model or model.startswith("<"):  # <synthetic>: Claude Code's own, no API call
        return
    u = msg["usage"]
    split = u.get("cache_creation") if isinstance(u.get("cache_creation"), dict) else None
    written = _int(u.get("cache_creation_input_tokens"))
    w5 = _int(split.get("ephemeral_5m_input_tokens")) if split else 0
    w1 = _int(split.get("ephemeral_1h_input_tokens")) if split else 0
    tokens = (
        _int(u.get("input_tokens")),
        _int(u.get("output_tokens")),
        w5,
        w1,
        max(written - w5 - w1, 0),
        _int(u.get("cache_read_input_tokens")),
    )
    tier = []
    if u.get("speed") == "fast":
        tier.append("fast")
    if u.get("inference_geo") == "us":
        tier.append("us")
    if model in _LONG_MODELS and sum(tokens) - tokens[1] > LONG_PROMPT:
        tier.append("long")
    log.add(epoch(rec.get("timestamp")), model, ",".join(tier), tokens)


def _pi_line(log: Log, line: bytes) -> None:
    if b'"session"' in line and not log.cwd:
        rec = _json(line)
        if rec.get("type") == "session":
            log.cwd = str(rec.get("cwd") or "")
            log.session = str(rec.get("id") or log.session)
    if b'"usage"' not in line:
        return
    rec = _json(line)
    msg = rec.get("message")
    if rec.get("type") != "message" or not isinstance(msg, dict) or msg.get("role") != "assistant":
        return
    u = msg.get("usage")
    if not isinstance(u, dict):
        return
    if not _first_time(log, str(rec.get("id") or "")):
        return
    model = str(msg.get("model") or "")
    if not model:
        return
    # pi doesn't say how long a cache write is kept: counted, never priced.
    tokens = (_int(u.get("input")), _int(u.get("output")), 0, 0, _int(u.get("cacheWrite")), _int(u.get("cacheRead")))
    log.add(epoch(rec.get("timestamp")), model, "", tokens)


def _codex_line(log: Log, line: bytes) -> None:
    if b'"session_meta"' in line and not log.cwd:
        rec = _json(line)
        payload = rec.get("payload")
        if rec.get("type") == "session_meta" and isinstance(payload, dict):
            log.session = str(payload.get("id") or log.session)
            log.cwd = str(payload.get("cwd") or "")
    if b'"turn_context"' in line:
        rec = _json(line)
        payload = rec.get("payload")
        if rec.get("type") == "turn_context" and isinstance(payload, dict) and payload.get("model"):
            log.model = str(payload["model"])
    if b'"token_count"' not in line:
        return
    rec = _json(line)
    payload = rec.get("payload")
    info = payload.get("info") if isinstance(payload, dict) and payload.get("type") == "token_count" else None
    total = info.get("total_token_usage") if isinstance(info, dict) else None
    if not isinstance(total, dict):
        return
    now = [_int(total.get(k)) for k in _CODEX_TOTALS]
    before = log.totals if len(log.totals) == len(_CODEX_TOTALS) else [0] * len(_CODEX_TOTALS)
    delta = [max(a - b, 0) for a, b in zip(now, before)]
    log.totals = now
    if not any(delta):
        return
    cached, written = delta[1], delta[2]
    tokens = (max(delta[0] - cached - written, 0), delta[3], 0, 0, written, cached)
    log.add(epoch(rec.get("timestamp")), log.model or "unknown", "", tokens)


_READERS = {CLAUDE: _claude_line, PI: _pi_line, CODEX: _codex_line}


def _json(line: bytes) -> dict[str, Any]:
    try:
        rec = json.loads(line)
    except ValueError:
        return {}
    return rec if isinstance(rec, dict) else {}


# --- finding the logs ----------------------------------------------------------------------------


def _walk(root: Path, since: float, pattern: re.Pattern[str]) -> Iterator[tuple[str, os.stat_result]]:
    """Every file under root whose name matches, written at or after `since`."""
    if not root.is_dir():
        return
    stack = [str(root)]
    while stack:
        for entry in _entries(stack.pop()):
            kind, st = _kind(entry)
            if kind == "dir":
                stack.append(entry.path)
            elif kind == "file" and st is not None and pattern.fullmatch(entry.name) and st.st_mtime >= since:
                yield entry.path, st


def _entries(folder: str) -> list[os.DirEntry[str]]:
    try:
        return list(os.scandir(folder))
    except OSError:
        return []


def _kind(entry: os.DirEntry[str]) -> tuple[str, os.stat_result | None]:
    """What the entry is: a dir, a file with its stat, or "" (anything else, or a file gone meanwhile)."""
    try:
        if entry.is_dir(follow_symlinks=False):
            return "dir", None
        if entry.is_file(follow_symlinks=False):
            return "file", entry.stat(follow_symlinks=False)
    except OSError:
        pass
    return "", None


def _new_log(path: str, harness: str) -> Log:
    p = Path(path)
    log = Log(path, harness)
    if harness == CLAUDE:
        if p.parent.name == "subagents":
            log.parent, log.session = p.parent.parent.name, p.stem
        else:
            log.session = p.stem
    elif harness == PI:
        m = _PI_NAME.match(p.name)
        log.session = m.group(1) if m else ""
    elif harness == CODEX:
        m = _UUID.search(p.name)
        log.session = m.group(0) if m else ""
    return log


def _read(log: Log, st: os.stat_result) -> None:
    """Read what was appended since the offset; a file that shrank or was replaced, from the start."""
    if st.st_ino != log.inode or st.st_size < log.offset:
        fresh = _new_log(log.path, log.harness)
        log.__dict__.update(fresh.__dict__)
        log.inode = st.st_ino
    if st.st_size == log.offset:
        log.size = st.st_size
        return
    reader = _READERS[log.harness]
    try:
        fd = os.open(log.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return
    with os.fdopen(fd, "rb") as src:
        src.seek(log.offset)
        for line in src:
            if not line.endswith(b"\n"):  # a line still being written: next time
                break
            log.offset += len(line)
            reader(log, line)
    log.size = st.st_size


@contextmanager
def _locked(folder: Path) -> Iterator[None]:
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (folder / "index.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _load(path: Path) -> dict[str, Log]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or data.get("version") != VERSION or not isinstance(data.get("logs"), dict):
        return {}
    return {k: Log.from_json(v) for k, v in data["logs"].items() if isinstance(v, dict)}


def _save(path: Path, logs: dict[str, Log]) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}")
    try:
        tmp.write_text(
            json.dumps({"version": VERSION, "logs": {k: v.to_json() for k, v in logs.items()}}, separators=(",", ":")),
            encoding="utf-8",
        )
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


_PATTERNS = {CLAUDE: re.compile(r"^.+\.jsonl"), PI: re.compile(r"^.+\.jsonl"), CODEX: re.compile(r"^rollout-.+\.jsonl")}


def update(since: float, roots: Roots, folder: Path) -> list[Log]:
    """Bring the index up to date for every log written at or after `since`, and return those logs.

    One process updates at a time (a lock beside the index); a log that disappeared leaves it.
    """
    path = folder / f"index-v{VERSION}.json"
    with _locked(folder):
        logs = _load(path)
        found: list[Log] = []
        changed = False
        for harness, root in ((CLAUDE, roots.claude), (PI, roots.pi), (CODEX, roots.codex),
                              *((CODEX, store) for store in roots.codex_workers)):
            for name, st in _walk(root, since, _PATTERNS[harness]):
                log = logs.get(name)
                if log is None:
                    log = logs[name] = _new_log(name, harness)
                if st.st_size != log.size or st.st_ino != log.inode:
                    _read(log, st)
                    changed = True
                found.append(log)
        gone = [name for name in logs if not Path(name).exists()]
        for name in gone:
            del logs[name]
        if changed or gone:
            _save(path, logs)
    return found
