"""Link the chat window into this home's Herdr, or say whether it is linked (--check)."""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from pathlib import Path

import place
from chat import install, reply

NAME = "install-mod"
HELP = "link the chat window into Herdr and reload it (--check: change nothing, say how it is)"


def arguments(parser: ArgumentParser) -> None:
    """--check, and the output format."""
    parser.add_argument(
        "--check", action="store_true", help="change nothing: say where it links and whether all is well"
    )
    parser.add_argument("--json", action="store_true", help="print a JSON record")


def _lines(found: dict[str, object]) -> str:
    lines = [
        f"link:     {found['link']} -> {found['target']}"
        if found["installed"]
        else f"link:     {found['link']} isn't there: run install-mod"
    ]
    if found["installed"] and not found["ours"]:
        lines.append("home:     not this home's chat mod: run install-mod in the manager's home")
    if found["pointer_problem"]:
        lines.append(f"pointer:  {found['pointer_problem']}")
    if found["owner_problem"]:
        lines.append(f"secrets:  {found['owner_problem']}")
    lines.append(
        "chat:     " + ("on" if found["enabled"] else "off ([chat] enabled = true in manager.toml turns it on)")
    )
    return "\n".join(lines)


def run(args: Namespace, home: Path) -> int:
    """Install (ValueError, for the entry, when something there isn't ours), or check: exit 1 unless all is well."""
    herdr = place.current(home).herdr_home
    if args.check:
        found = install.check(home, herdr)
        reply(args, found, _lines(found))
        return 0 if found["ok"] else 1
    done = install.install(home, herdr)
    said = "linked" if done["changed"] else "already linked"
    reply(args, done, f"{said} {done['link']} -> {done['target']}; reloaded")
    return 0
