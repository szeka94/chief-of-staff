"""Link the chat window into Herdr, by the Attention panel's rules, and say whether it is linked.

`<herdr home>/mods/chat` becomes a link to `<home>/core/herdr/chat`. Like `attention.install_mod`,
it never replaces a link or a folder that isn't a chat mod, and it makes the panel token. It also
records this Herdr home in the manager's home and makes the read token there (chat/owner.py): the
window's secrets count only in the Herdr home it was linked into. That record is written once: run
from another Herdr home, install-mod refuses and changes nothing, and moving the window is the
owner's (delete the record, then install again). The `cos-home` pointer is the Attention panel's
too, so it is written only when there is none and the Attention panel runs from this home; one
naming another home is left alone, and so is the link. Nothing runs this by itself: the owner asks
for it (`chat.py install-mod`).

The mods the chat works with are linked the same way, by the same rules: the file viewer (`doc`)
and the space view's header (`space-view`, core/lib/views/). A mod's own keys.json is merged into
Herdr's: its sections and keys are added, and a key the owner already uses is never replaced.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import attention
import instance
from chat import owner, settings

MOD_FOLDER = Path("core/herdr/chat")
MOD_NAME = "chat"
SIBLINGS = {"doc": Path("core/herdr/doc"), "space-view": Path("core/herdr/space-view")}   # linked with it


def link_path(herdr: Path) -> Path:
    """Where Herdr finds the chat mod."""
    return herdr / "mods" / MOD_NAME


def _manager_home(home: Path) -> None:
    if not (home / "manager.toml").is_file():
        raise ValueError(f"{home} is not a manager's home (no manager.toml): run install-mod in the manager's home")
    if instance.load(home).kind != "manager":
        raise ValueError(f"{home} is an initiative manager's home: run install-mod in the manager's home")


def _pointer_missing(home: Path, herdr: Path) -> bool:
    """Whether the pointer must be written; ValueError when it, or the Attention panel, is another home's."""
    panel = attention.mod_link(home, herdr)
    if panel["pointer_problem"]:
        raise ValueError(f"{panel['pointer_problem']}; the Attention panel reads it too, so it was left alone")
    if (herdr / attention.MOD_POINTER).exists():
        return False
    if panel["installed"] and not panel["link_ours"]:
        raise ValueError(
            f"the Attention panel ({panel['link']}) runs from {panel['target']}, not this home, and "
            f"a {attention.MOD_POINTER} pointer here would move it: left it alone"
        )
    return True


def _write_pointer(path: Path, home: Path) -> None:
    text = str(home)
    if not text.startswith("/") or "\n" in text or "\r" in text or "\0" in text:
        raise ValueError("the chat window's home must be one absolute path")
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        tmp = Path(folder) / path.name
        tmp.write_text(f"{text}\n", encoding="utf-8")
        tmp.replace(path)


def install(home: Path, herdr: Path) -> dict[str, object]:
    """Link the mod and reload it: {"link", "target", "changed"}.

    Raises ValueError, having changed nothing, when something there isn't ours.
    """
    home = home.absolute()
    _manager_home(home)
    mod, link = home / MOD_FOLDER, link_path(herdr)
    if not herdr.is_dir():
        raise ValueError(f"there is no Herdr home at {herdr}")
    if not mod.is_dir():
        raise ValueError(f"there is no chat mod at {mod}")
    owner.recordable(home, herdr)  # before anything is written: a record for another Herdr home stops it
    current = link.readlink() if link.is_symlink() else None
    if current is not None and not current.as_posix().endswith(MOD_FOLDER.as_posix()):
        raise ValueError(f"{link} links to {current}, not a chat mod: left it alone")
    if current is None and link.exists():
        raise ValueError(f"{link} is a folder of its own: left it alone")
    siblings = [(herdr / "mods" / name, home / folder) for name, folder in SIBLINGS.items()]
    for other, target in siblings:      # checked before anything is written
        _ours(other, target.relative_to(home))
    if _pointer_missing(home, herdr):
        _write_pointer(herdr / attention.MOD_POINTER, home)
    if current != mod:
        _relink(link, mod)
    os.utime(link, follow_symlinks=False)  # Herdr reloads a mod whose link changed
    also = []
    for other, target in siblings:
        if target.is_dir() and (not other.is_symlink() or other.readlink() != target):
            _relink(other, target)
            also.append(str(other))
        keys = merge_keys(herdr / "keys.json", target / "keys.json")
        also += [f"{herdr / 'keys.json'}: {k}" for k in keys]
    attention.make_token(attention.token_path(herdr))
    owner.record(home, herdr)
    return {"link": str(link), "target": str(mod), "changed": current != mod, "also": also}


def _ours(link: Path, folder: Path) -> None:
    """ValueError unless the link is missing or points at a copy of this mod's folder."""
    now = link.readlink() if link.is_symlink() else None
    if now is not None and not now.as_posix().endswith(folder.as_posix()):
        raise ValueError(f"{link} links to {now}, not this mod: left it alone")
    if now is None and link.exists():
        raise ValueError(f"{link} is a folder of its own: left it alone")


def _relink(link: Path, target: Path) -> None:
    link.unlink(missing_ok=True)
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(target)


def merge_keys(keys: Path, extra: Path) -> list[str]:
    """Add a mod's keys.json to Herdr's: its sections and keys, never replacing one already bound.

    What was added ("section key"). Nothing when the mod has none; a keys.json that isn't JSON is
    left alone (ValueError).
    """
    if not extra.is_file():
        return []
    wanted = json.loads(extra.read_text(encoding="utf-8"))
    try:
        have = json.loads(keys.read_text(encoding="utf-8")) if keys.is_file() else {}
    except ValueError:
        raise ValueError(f"{keys} isn't JSON: its keys were left alone") from None
    added = []
    for section, bindings in wanted.items():
        table = have.setdefault(section, {})
        if not isinstance(table, dict) or not isinstance(bindings, dict):
            continue
        for key, action in bindings.items():
            if key not in table:
                table[key] = action
                added.append(f"{section} {key}")
    if added:
        tmp = keys.with_name(f".{keys.name}.tmp")
        tmp.write_text(json.dumps(have, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(keys)
    return added


def check(home: Path, herdr: Path) -> dict[str, object]:
    """What is linked, changing nothing.

    {"link", "target", "installed", "ours", "pointer_problem", "owner_problem", "enabled", "ok"}; ok
    when the link is this home's mod, the pointer is right, this Herdr home is the one recorded for
    the window with its read token made, and chat is on.
    """
    home = home.absolute()
    link = link_path(herdr)
    target = Path(os.path.normpath(link.parent / link.readlink())) if link.is_symlink() else link
    ours = link.is_symlink() and link.is_dir() and target == home / MOD_FOLDER
    problem = attention.mod_link(home, herdr)["pointer_problem"]
    on = settings.enabled(home)
    secrets = _owner_problem(home, herdr)
    return {
        "link": str(link),
        "target": str(target),
        "installed": link.is_symlink() or link.exists(),
        "ours": ours,
        "pointer_problem": problem,
        "owner_problem": secrets,
        "enabled": on,
        "ok": ours and not problem and not secrets and on,
    }


def _owner_problem(home: Path, herdr: Path) -> str:
    """Why the window's secrets wouldn't count for this Herdr home, in plain words; "" when they would."""
    try:
        owner.herdr_home(home, herdr)
    except ValueError as exc:
        return str(exc)
    if not (herdr / owner.READ_FILE).is_file():
        return "the window's read token is missing: run core/bin/chat.py install-mod"
    return ""
