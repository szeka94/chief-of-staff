"""The tool servers an initiative's Claude launcher loads, and which of them a Codex worker may have.

The launcher is the one source: it runs with a stand-in `claude` that only writes down what it was
given, so no second list can fall behind. It runs in the initiative's own folder, where no worker writes.

What a worker may call is in the initiative's `codex-tools.toml`: per server the environment it is, its
exact address, and the tools by name. A server that isn't there, isn't local or dev, or is defined
otherwise than when it was listed, is refused.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

import codex_proxy
import paths
import toml_lite

Server = dict[str, Any]
LIST = "codex-tools.toml"  # in the initiative's notes, which a worker can't read or write
TOOL = re.compile(r"[\w.-]{1,128}")
RECORDED = "COS_RECORDED_SERVERS"
TIMEOUT = 180.0  # a launcher may first start its own gateway
LOCAL = {"127.0.0.1", "localhost", "::1"}
WEB = re.compile(r"\b(?:https?|wss?):[/\\]*([^/\\?#\s]*)", re.IGNORECASE)  # also http:/host and http:host
PROD = re.compile(r"(?:^|[^a-z])(?:prod|production|live)(?:[^a-z]|$)", re.IGNORECASE)
SITE = re.compile(r"[a-z][a-z0-9+.-]{0,30}:[/\\]{2}([^/\\?#\s]*)", re.IGNORECASE)  # to where the address's path starts
ENVIRONMENTS = ("local", "dev")
KEYS = {"environment", "at", "tools", "checked"}
STAND_IN = """#!{python}
import json, os, sys
args, found, files = sys.argv[1:], [], []
for n, arg in enumerate(args):
    if arg == "--mcp-config":
        for value in args[n + 1:]:
            if value.startswith("-"):
                break
            found.append(value)
    elif arg.startswith("--mcp-config="):
        found.append(arg.split("=", 1)[1])
servers = {{}}
for value in found:
    text = value
    if not value.lstrip().startswith("{{"):
        files.append(os.path.abspath(value))
        text = open(value, encoding="utf-8").read()
    servers.update(json.loads(text).get("mcpServers", {{}}))
with open(os.environ["{recorded}"], "w", encoding="utf-8") as out:
    json.dump({{"servers": servers, "files": files}}, out)
"""


class LeftOut(NamedTuple):
    """A server a Codex worker doesn't get on purpose, and why."""

    name: str
    why: str


class Listed(NamedTuple):
    """What the initiative's list says of one server."""

    environment: str
    at: str  # its address, or for one that runs a program the mark `where` gives
    tools: list[str]  # run when the server declares them reads
    checked: list[str]  # run whatever the server declares: a person read what they do

    def names(self) -> list[str]:
        """All its listed tools."""
        return [*self.tools, *self.checked]


def where(server: Server) -> str:
    """What to list as `at`: the address, or a mark of the program and its arguments (they may hold a password).

    Variables and headers can lead elsewhere too, so a mark of those goes with it.
    """

    def mark(value: object) -> str:
        return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:16]

    more = {key: server[key] for key in ("env", "headers") if server.get(key)}
    if "url" in server:
        return str(server["url"]) + (f" {mark(more)}" if more else "")
    return f"program:{mark([server.get('command'), *server.get('args', []), *([more] if more else [])])}"


def _host(site: str) -> str:
    """The host of an address's `user@host:port` part."""
    host = site.rsplit("@", 1)[-1]
    return host[1:].split("]", 1)[0] if host.startswith("[") else host.split(":", 1)[0]


def _end(mark: str) -> None:
    """End every process with this mark in its environment: a launcher's children may have left its group."""
    for path in Path("/proc").glob("[0-9]*/environ"):
        with contextlib.suppress(OSError):  # not the owner's, or gone
            if f"{RECORDED}={mark}\0".encode() in path.read_bytes():
                os.kill(int(path.parent.name), signal.SIGKILL)


def record(launcher: Sequence[str], folder: Path, env: Mapping[str, str]) -> dict[str, Server]:
    """The servers a launcher started there would load."""
    servers: dict[str, Server] = _run(launcher, folder, env)["servers"]
    return servers


def loaded(launcher: str, folder: Path, env: Mapping[str, str]) -> tuple[list[Path], dict[str, Server]]:
    """What a launcher started there would load: the files it names, and every server."""
    found = _run(shlex.split(launcher), folder, env)
    return [Path(name) for name in found["files"]], found["servers"]


def _run(launcher: Sequence[str], folder: Path, env: Mapping[str, str]) -> dict[str, Any]:
    """Run the launcher up to where it would start Claude, and return what it was given."""
    with tempfile.TemporaryDirectory(prefix="cos-servers-") as tmp:  # mode 700: the list may hold keys
        stand_in, out, nobody = Path(tmp) / "claude", Path(tmp) / "servers.json", Path(tmp) / "signed-out"
        stand_in.write_text(STAND_IN.format(python=sys.executable, recorded=RECORDED), encoding="utf-8")
        stand_in.chmod(0o700)
        nobody.mkdir()
        shown = {**env, "PATH": f"{tmp}{os.pathsep}{env.get('PATH', os.defpath)}", RECORDED: str(out)}
        # A launcher that finds the real Claude all the same starts one without a sign-in, which ends.
        shown["CLAUDE_CONFIG_DIR"] = str(nobody)
        quiet = subprocess.DEVNULL  # not a pipe: what a launcher leaves running would hold it open
        try:
            process = subprocess.Popen(
                list(launcher), cwd=folder, env=shown, stdin=quiet, stdout=quiet, stderr=quiet, start_new_session=True
            )
        except OSError as exc:
            raise ValueError(f"{launcher[0]} could not be asked for its tool servers: {type(exc).__name__}") from None
        try:
            code = process.wait(TIMEOUT)
        except subprocess.TimeoutExpired:
            _end(str(out))
            with contextlib.suppress(ProcessLookupError):  # one that cleared its environment
                os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            raise ValueError(f"{launcher[0]} did not start Claude within {TIMEOUT:.0f} s") from None
        if not out.is_file():
            raise ValueError(f"{launcher[0]} ended ({code}) before it started Claude: run it by hand to see why")
        found: dict[str, Any] = json.loads(out.read_text(encoding="utf-8"))
        return found


def allowed(notes: Path) -> dict[str, Listed]:
    """What the initiative's list says, by server. A mistake in it is an error, never a guess."""
    path = notes / LIST
    if not path.is_file():
        return {}
    servers = toml_lite.loads(path.read_text(encoding="utf-8")).get("servers", {})
    found: dict[str, Listed] = {}
    for name, entry in servers.items():
        row = entry if isinstance(entry, dict) else {}
        if unknown := row.keys() - KEYS:
            raise ValueError(
                f"{path}: [servers.{name}] has {', '.join(sorted(unknown))}: only {', '.join(sorted(KEYS))}"
            )
        one = Listed(row.get("environment", ""), row.get("at", ""), row.get("tools", ""), row.get("checked", []))
        for tools in (one.tools, one.checked):
            if not isinstance(tools, list) or not all(isinstance(t, str) and TOOL.fullmatch(t) for t in tools):
                raise ValueError(f"{path}: [servers.{name}] needs tools, a list of tool names (no patterns)")
        if one.names() and (one.environment not in ENVIRONMENTS or not one.at):
            raise ValueError(
                f"{path}: [servers.{name}] needs environment, one of {', '.join(ENVIRONMENTS)}, and at, its address"
            )
        found[name] = one
    return found


def why_not(name: str, server: Server) -> str:
    """Why no unattended worker gets this server, whatever the list says; empty when one may."""
    words = [name, str(server.get("url", "")), str(server.get("command", "")), *map(str, server.get("args", []))]
    words += [str(text) for key in ("env", "headers") for pair in server.get(key, {}).items() for text in pair]
    if any(PROD.search(word) for word in words):
        return "production: an unattended worker has nobody to check its calls"
    if any(_host(site).casefold() not in LOCAL for word in words for site in (*SITE.findall(word), *WEB.findall(word))):
        return "a server on the internet, outside what an unattended worker may reach"
    if "url" not in server and not server.get("command"):
        return "neither a command nor an address"
    return ""


def split(servers: Mapping[str, Server], lists: Mapping[str, Listed]) -> tuple[dict[str, Server], list[LeftOut]]:
    """What a Codex worker gets, and what it doesn't."""

    def why(name: str, server: Server) -> str:
        if refused := why_not(name, server):
            return refused
        if name not in lists or not lists[name].names():
            return f"no tool of it is listed in {LIST}"
        return "" if lists[name].at == where(server) else f"it is not at the address {LIST} has"

    whys = {name: why(name, server) for name, server in servers.items()}
    return (
        {name: server for name, server in servers.items() if not whys[name]},
        [LeftOut(name, why) for name, why in whys.items() if why],
    )


def proxied(servers: Mapping[str, Server], lists: Mapping[str, Listed], folder: Path) -> dict[str, codex_proxy.Server]:
    """What the proxy of each server needs. A program runs in the initiative's own folder."""
    return {
        name: codex_proxy.Server(server, lists[name].tools, lists[name].checked, str(folder))
        for name, server in servers.items()
    }


def codex_settings(servers: Mapping[str, codex_proxy.Server], home: Path) -> str:
    """The Codex settings that start a proxy for each server. The proxy alone decides what passes."""
    lines: list[str] = []
    for name in servers:
        args = [str(paths.ROOT / "core/bin/codex-tools.py"), str(home), name]
        lines += ["", f"[mcp_servers.{json.dumps(name)}]", f"command = {json.dumps(sys.executable)}"]
        lines += [f"args = {json.dumps(args, ensure_ascii=False)}", 'default_tools_approval_mode = "approve"']
    return "\n".join(lines) + "\n" if lines else ""
