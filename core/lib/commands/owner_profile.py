"""Keep the owner profile in the selected manager home."""

from __future__ import annotations

import json
from argparse import ArgumentParser, Namespace
from collections.abc import Mapping
from pathlib import Path
from typing import TextIO

import instance
import paths
from owner import clock, model, reminders, store, zones

NAME = "profile"
HELP = "show or edit the owner profile"


def arguments(parser: ArgumentParser) -> None:
    """Select the home and an operation on its profile."""
    parser.add_argument("--home", type=Path, help="use this manager home")
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("init", help="create owner.toml if missing")
    actions.add_parser("show", help="show the profile and effective zone as JSON")
    view = actions.add_parser("slice", help="show the fields a role receives as JSON")
    view.add_argument("--role", choices=model.ROLES, required=True)
    change = actions.add_parser("set", help="set one field; use a JSON array for tools")
    change.add_argument("field", choices=model.FIELDS)
    change.add_argument("value")


def _set(path: Path, profile: model.Profile, field: str, raw: str, *, machine: Path) -> None:
    value = json.loads(raw) if field == "tools" else raw
    profile.update(model.profile_fields({field: value}))
    if field == "timezone" and profile[field] and not zones.known_zone(str(profile[field]), machine):
        raise ValueError("set timezone to a named zone, or clear it to infer from the machine")
    store.write(path, profile)
    tools = profile.get("tools")
    if field == "tools" and isinstance(tools, list) and tools:
        reminders.connect_asks(path.parent, tools, clock.local_day())


def _show(
    profile: model.Profile | None, role: str | None, out: TextIO, *, machine: Path, env: Mapping[str, str]
) -> None:
    if role is not None and profile is None:
        out.write("{}\n")
        return
    fields = profile or {}
    zone, source = zones.timezone(str(fields.get("timezone", "")), env, machine, clock.local_offset)
    visible = {**fields, "timezone": zone}
    data = {**visible, "timezone_source": source} if role is None else model.visible_fields(visible, role)
    out.write(json.dumps(data, ensure_ascii=False) + "\n")


def run(args: Namespace, root: Path, home: Path, out: TextIO, *, err: TextIO) -> int:
    """Run the selected profile operation and report any file or input error."""
    try:
        home = instance.load(home).parent or home
        path = home / "owner.toml"
        if args.action == "init":
            store.init(path, root / "core/templates/owner.toml", home / "mission.md")
        elif args.action == "set":
            _set(path, store.read(path) or {}, args.field, args.value, machine=Path("/"))
        else:
            _show(store.read(path), getattr(args, "role", None), out, machine=Path("/"), env=paths.machine()[0])
    except (OSError, TypeError, ValueError) as exc:
        err.write(f"cos profile: {exc}\n")
        return 1
    return 0
