"""Read the Claude Code launcher options accepted by both stand-ins."""

from __future__ import annotations

from collections import deque
from collections.abc import Iterator, Sequence

CHANNELS = "--dangerously-load-development-channels"
VALUES = {
    "--settings",
    "--agent",
    "--add-dir",
    "--resume",
    "--session-id",
    "--append-system-prompt",
    "--model",
    "--permission-mode",
}
LISTS = {"--mcp-config", "--tools", "--allowedTools", "--disallowedTools", CHANNELS}
FLAGS = {"--continue", "-p", "--print", "--chrome", "--fork-session"}
OPTIONAL = {"--teleport", "--from-pr"}
WARN = {"--chrome", CHANNELS, "--teleport", "--from-pr", "--fork-session"}


def _many(flag: str, attached: str, inline: str, rest: deque[str]) -> list[str]:
    values = [inline] if attached else []
    # The attached form takes one value, so cos can append a task after it.
    while not attached and rest and not rest[0].startswith("-"):
        values.append(rest.popleft())
        if flag in OPTIONAL:
            break
    if flag == "--mcp-config" and not values:
        raise ValueError(f"{flag} needs a value")
    return values


def arguments(argv: Sequence[str], *, pi: bool = False) -> Iterator[tuple[str, list[str]]]:
    """Yield (option, its values), keeping prompts and refusing unrecognised switches."""
    rest = deque(argv)
    while rest:
        arg = rest.popleft()
        if arg == "--":
            yield "", [arg, *rest]
            return
        if not arg.startswith("-"):
            yield "", [arg]
            continue
        flag, eq, inline = arg.partition("=")
        if flag in VALUES or (pi and flag == "--setting-sources"):
            if not eq and (not rest or rest[0].startswith("--")):
                raise ValueError(f"{flag} needs a value")
            yield flag, [inline if eq else rest.popleft()]
        elif flag in LISTS or flag in OPTIONAL:
            yield flag, _many(flag, eq, inline, rest)
        elif not eq and (flag in FLAGS or (pi and flag == "--strict-mcp-config")):
            yield flag, []
        else:
            raise ValueError(f"unknown argument {arg!r}; remove it from the launcher or choose Claude Code")
