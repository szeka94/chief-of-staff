"""The tool servers an initiative's Claude launcher loads, and which of them a Codex worker may have.

The launcher is the one source: it runs with a stand-in `claude` that only writes down what it was
given, so no second list can fall behind. It runs in the initiative's own folder, never in a worker's
worktree: some launchers read their list from the folder they run in, and a worker can edit that.

What a worker may call is named, tool by tool, in the initiative's `codex-tools.toml`. A server or a
tool that isn't there is refused, a new one included: neither a server's name nor what it says about
its own tools is enough to go by.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import urlsplit

import toml_lite

Server = dict[str, Any]
LIST = "codex-tools.toml"  # in the initiative's notes, which a worker can't read or write
TOOL = re.compile(r"[\w.-]{1,128}")
RECORDED = "COS_RECORDED_SERVERS"
TIMEOUT = 180.0  # a launcher may first start its own gateway
LOCAL = {"127.0.0.1", "localhost", "::1"}
PROD = re.compile(r"(?:^|[^a-z])(?:prod|production|live)(?:[^a-z]|$)", re.IGNORECASE)
STAND_IN = """#!{python}
import json, os, sys
args, found = sys.argv[1:], []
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
    text = value if value.lstrip().startswith("{{") else open(value, encoding="utf-8").read()
    servers.update(json.loads(text).get("mcpServers", {{}}))
with open(os.environ["{recorded}"], "w", encoding="utf-8") as out:
    json.dump(servers, out)
"""


class LeftOut(NamedTuple):
    """A server a Codex worker doesn't get on purpose, and why."""

    name: str
    why: str


class Listed(NamedTuple):
    """The tools of one server a Codex worker may call."""

    tools: list[str]  # run when the server declares them reads
    checked: list[str]  # run whatever the server declares: a person read what they do

    def names(self) -> list[str]:
        """All of them."""
        return [*self.tools, *self.checked]


def record(launcher: Sequence[str], folder: Path, env: Mapping[str, str]) -> dict[str, Server]:
    """Run the launcher up to where it would start Claude, and return the servers it would load."""
    with tempfile.TemporaryDirectory(prefix="cos-servers-") as tmp:  # mode 700: the list may hold keys
        stand_in, out = Path(tmp) / "claude", Path(tmp) / "servers.json"
        stand_in.write_text(STAND_IN.format(python=sys.executable, recorded=RECORDED), encoding="utf-8")
        stand_in.chmod(0o700)
        shown = {**env, "PATH": f"{tmp}{os.pathsep}{env.get('PATH', os.defpath)}", RECORDED: str(out)}
        try:
            done = subprocess.run(
                list(launcher),
                cwd=folder,
                env=shown,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=TIMEOUT,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ValueError(f"{launcher[0]} could not be asked for its tool servers: {type(exc).__name__}") from None
        if not out.is_file():
            # Its output may hold a key, so it is not repeated here.
            raise ValueError(
                f"{launcher[0]} ended ({done.returncode}) before it started Claude: run it by hand to see why"
            )
        found: dict[str, Server] = json.loads(out.read_text(encoding="utf-8"))
        return found


def allowed(notes: Path) -> dict[str, Listed]:
    """The tools a Codex worker may call, by server: `[servers.<name>]` with `tools` and `checked`, lists of names."""
    path = notes / LIST
    if not path.is_file():
        return {}
    servers = toml_lite.loads(path.read_text(encoding="utf-8")).get("servers", {})
    found: dict[str, Listed] = {}
    for name, entry in servers.items():
        rows = entry if isinstance(entry, dict) else {}
        lists = [rows.get("tools"), rows.get("checked", [])]
        for tools in lists:
            if not isinstance(tools, list) or not all(isinstance(t, str) and TOOL.fullmatch(t) for t in tools):
                raise ValueError(f"{path}: [servers.{name}] needs tools, a list of tool names (no patterns)")
        if unknown := rows.keys() - {"tools", "checked"}:
            raise ValueError(f"{path}: [servers.{name}] has {', '.join(sorted(unknown))}: only tools and checked count")
        found[name] = Listed(*lists)
    return found


def why_not(name: str, server: Server) -> str:
    """Why an unattended worker doesn't get this server; empty when it does."""
    words = [name, str(server.get("url", "")), str(server.get("command", "")), *map(str, server.get("args", []))]
    if any(PROD.search(word) for word in words):
        return "production: an unattended worker has nobody to check its calls"
    if "url" in server and urlsplit(str(server["url"])).hostname not in LOCAL:
        return "a server on the internet, outside what an unattended worker may reach"
    if "url" not in server and not server.get("command"):
        return "neither a command nor an address"
    return ""


def split(servers: Mapping[str, Server], tools: Mapping[str, Listed]) -> tuple[dict[str, Server], list[LeftOut]]:
    """What a Codex worker gets, and what it doesn't on purpose."""
    unlisted = f"no tool of it is listed in {LIST}"
    whys = {
        name: why_not(name, server) or ("" if name in tools and tools[name].names() else unlisted)
        for name, server in servers.items()
    }
    return (
        {name: server for name, server in servers.items() if not whys[name]},
        [LeftOut(name, why) for name, why in whys.items() if why],
    )


def codex_settings(servers: Mapping[str, Server], tools: Mapping[str, Listed] | None, folder: Path) -> str:
    """The servers as Codex settings, for a file only the owner reads (never argv: they may hold keys).

    A server that runs a program runs it in the initiative's own folder. Only its listed
    tools exist for the worker, and of those only the checked ones and the ones that declare themselves reads run.
    Without `tools` all of them show: for the check, which starts no worker.
    """

    def value(item: object) -> str:
        if isinstance(item, dict):
            return "{" + ",".join(f"{json.dumps(str(k))}={value(v)}" for k, v in item.items()) + "}"
        if isinstance(item, list):
            return "[" + ",".join(value(v) for v in item) + "]"
        return json.dumps(str(item), ensure_ascii=False)

    lines: list[str] = []
    for name, server in servers.items():
        lines += ["", f"[mcp_servers.{json.dumps(name)}]", 'default_tools_approval_mode = "writes"']
        if tools is not None:
            lines.append(f"enabled_tools = {value(tools[name].names())}")
        if "url" in server:
            lines.append(f"url = {value(server['url'])}")
            if server.get("headers"):
                lines.append(f"http_headers = {value(server['headers'])}")
            continue
        lines += [f"command = {value(server['command'])}", f"args = {value(list(server.get('args', [])))}"]
        lines.append(f"cwd = {value(str(folder))}")
        if server.get("env"):
            lines.append(f"env = {value(server['env'])}")
    checked = [(name, tool) for name in servers for tool in (tools[name].checked if tools else ())]
    for name, tool in checked:
        lines += ["", f"[mcp_servers.{json.dumps(name)}.tools.{json.dumps(tool)}]", 'approval_mode = "approve"']
    return "\n".join(lines) + "\n" if lines else ""
