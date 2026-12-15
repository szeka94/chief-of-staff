"""Render the existing archive jobs and menu launchers into a Prefix."""

from __future__ import annotations

import json
import plistlib
import re
from pathlib import Path
from shlex import quote

from wiring.items import File
from wiring.prefix import Prefix

_ARCHIVE = "chief-of-staff-archive"
_MAC_ARCHIVE = "com.chief-of-staff.archive.plist"


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _systemd_arg(path: Path) -> str:
    return json.dumps(str(path).replace("%", "%%").replace("$", "$$"), ensure_ascii=False)


def archive_items(root: Path, home: Path, prefix: Prefix, python: Path) -> list[File]:
    """Render unit paths through the install's stable core link."""
    templates = root / "core/scheduling"
    if prefix.system == "Darwin":
        text = _archive_mac(templates / "launchd" / _MAC_ARCHIVE, home, python)
        return [File(f"unit {_MAC_ARCHIVE}", prefix.units / _MAC_ARCHIVE, text)]
    linux = templates / "systemd"
    names = [f"{_ARCHIVE}.{kind}" for kind in ("path", "service", "timer")]
    return [
        File(f"unit {name}", prefix.units / name, _archive_linux(_text(linux / name), home, python)) for name in names
    ]


def _archive_mac(template: Path, home: Path, python: Path) -> str:
    fields = plistlib.loads(template.read_bytes())
    values = {"{{home}}": str(home), "{{python3}}": str(python)}
    for key in ("ProgramArguments", "WatchPaths"):
        fields[key] = [_substitute(value, values) for value in fields[key]]
    fields["StandardErrorPath"] = str(home / ".cos" / f"{_ARCHIVE}.log")
    return plistlib.dumps(fields, sort_keys=False).decode("utf-8")


def _substitute(text: str, values: dict[str, str]) -> str:
    pattern = "|".join(re.escape(key) for key in sorted(values, key=len, reverse=True))
    return re.sub(pattern, lambda match: values[match[0]], text)


def _archive_linux(text: str, home: Path, python: Path) -> str:
    return _substitute(
        text,
        {
            "{{home}}/core/bin/archive.py": _systemd_arg(home / "core/bin/archive.py"),
            "{{home}}": str(home).replace("%", "%%"),
            "{{python3}}": _systemd_arg(python),
        },
    )


def activation(prefix: Prefix) -> tuple[str, ...]:
    """Return commands the owner can choose to run, never run them here."""
    if prefix.system == "Darwin":
        return (f'launchctl bootstrap "gui/$(id -u)" {quote(str(prefix.units / _MAC_ARCHIVE))}',)
    return (
        "systemctl --user daemon-reload",
        f"systemctl --user enable --now {_ARCHIVE}.path {_ARCHIVE}.timer",
    )


def _desktop_arg(path: Path) -> str:
    value = str(path).replace("%", "%%")
    for char in '\\"`$':
        value = value.replace(char, "\\" + char)
    return '"' + value.replace("\\", "\\\\").replace("\t", "\\t") + '"'


def launcher_items(root: Path, home: Path, prefix: Prefix) -> list[File]:
    """Render the platform launcher, leaving the demo launcher alone."""
    templates = root / "core/launchers"
    entry = home / "bin/manager"
    if prefix.system == "Darwin":
        source = templates / "macos"
        contents = prefix.apps / "Manager.app/Contents"
        script = _text(source / "manager").replace('"{{home}}/bin/manager"', quote(str(entry)))
        return [
            File("launcher Info.plist", contents / "Info.plist", _text(source / "Info.plist")),
            File("launcher manager", contents / "MacOS/manager", script, executable=True),
        ]
    name = "chief-of-staff.desktop"
    text = _text(templates / "linux" / name).replace("{{home}}/bin/manager", _desktop_arg(entry))
    return [File(f"launcher {name}", prefix.apps / name, text)]
