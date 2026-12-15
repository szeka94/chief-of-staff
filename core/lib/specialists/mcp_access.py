"""Bind class MCP slots and enforce exact tool lists for read access."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from fnmatch import fnmatchcase

from .manifest import McpSlot

_NAME = re.compile(r"[A-Za-z0-9_-]+")


@dataclass(frozen=True)
class Access:
    """A concrete server and its tool ceiling; None means all tools."""

    server: str
    tools: tuple[str, ...] | None


def bind(slots: Mapping[str, McpSlot], bindings: Mapping[str, str]) -> dict[str, Access]:
    """Bind slots to distinct server names already resolved by the interface reader."""
    if extra := bindings.keys() - slots.keys():
        raise ValueError(f"unknown MCP slot {min(extra)}")
    _unique_servers(tuple(bindings.values()))
    result = {}
    for name, slot in slots.items():
        if name in bindings:
            result[name] = _access(bindings[name], slot)
        elif slot.required:
            raise ValueError(f"MCP slot {name} needs a binding")
    return result


def _unique_servers(servers: tuple[str, ...]) -> None:
    # The policy accepts both server_tool and mcp__server__tool spellings.
    prefixes: list[str] = []
    for server in servers:
        aliases = (f"{server}_", f"mcp__{server}__")
        if any(a.startswith(b) or b.startswith(a) for a in aliases for b in prefixes):
            raise ValueError("MCP slots must bind to distinct, unambiguous servers")
        prefixes.extend(aliases)


def _access(server: str, slot: McpSlot) -> Access:
    if not _NAME.fullmatch(server):
        raise ValueError(f"invalid MCP server name {server!r}")
    if slot.access == "all" and not slot.tools:
        return Access(server, None)
    if slot.access != "read" or not slot.tools or not all(_NAME.fullmatch(tool) for tool in slot.tools):
        raise ValueError("read access needs exact tool names; all access takes no tool list")
    return Access(server, slot.tools)


def rule_patterns(rule: str, names: tuple[str, ...]) -> tuple[str, str]:
    """Split a validated MCP rule, preferring the longest explicit slot or server name."""
    for name in sorted(names, key=len, reverse=True):
        prefix = f"mcp__{name}__"
        if rule.startswith(prefix):
            return name, rule[len(prefix) :]
    body = rule[5:]
    # Like the legacy matcher, try the longest server pattern that names a known server.
    for split in range(len(body) - 3, 0, -1):
        if body.startswith("__", split) and any(fnmatchcase(name, body[:split]) for name in names):
            return body[:split], body[split + 2 :]
    server, _, method = body.partition("__")
    return server, method


def rewrite(rule: str, slots: tuple[str, ...], bound: Mapping[str, Access], *, positive: bool) -> tuple[str, ...]:
    """Expand slot patterns; intersect positive rules with exact tools for read slots."""
    server, method = rule_patterns(rule, slots)
    if not any(fnmatchcase(slot, server) for slot in slots) and "*" not in server:
        raise ValueError(f"MCP rule names unknown slot {server!r}")
    return tuple(
        concrete
        for name, access in bound.items()
        if fnmatchcase(name, server)
        for concrete in _server_rules(access, method, positive=positive)
    )


def _server_rules(access: Access, method: str, *, positive: bool) -> tuple[str, ...]:
    prefix = f"mcp__{access.server}__"
    if positive and access.tools is not None:
        return tuple(prefix + tool for tool in access.tools if fnmatchcase(tool, method))
    return (prefix + method,)
