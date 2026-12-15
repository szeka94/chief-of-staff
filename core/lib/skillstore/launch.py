"""Return the assembly flags for either supported harness."""

from __future__ import annotations

from .assembly import Assembly


def launch_args(assembly: Assembly, harness: str) -> list[str]:
    """Use additive skills on Claude Code; for exact pi skills, opt in via harness.wrap.

    Both take the same flags. The pi stand-in translates them and drops the
    Claude-only options. These arguments do not replace the hub's own flags.
    """
    if harness not in {"claude", "pi"}:
        raise ValueError(f"unknown harness {harness!r}")
    return list(assembly.flags)
