"""Images the owner pastes or drops into the chat window's composer, kept where the window can draw them.

Herdr hands a mod no clipboard image, and its image() draws only files under its own home. So the
window asks `chat.py image` to save the clipboard's image (or copy a dropped file) into FOLDER under
the Herdr home the window runs in, beside the PDF viewer's cache/pdf, and gets back its path. `say`
then types those paths after the owner's words: Claude Code takes an image path in a message as the
image. Files older than KEEP_DAYS are removed when another is saved.
"""

from __future__ import annotations

import os
import secrets
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from pathlib import Path

FOLDER = Path("cache") / "chat"  # under the window's Herdr home
KINDS = {"image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif", "image/webp": ".webp"}
SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
MAX_BYTES = 5 * 1024 * 1024  # what one image in a Claude message may weigh
MAX_IMAGES = 5  # in one message
KEEP_DAYS = 30
CLIP_TIMEOUT = 10

Run = Callable[..., subprocess.CompletedProcess]


def folder(herdr_home: Path) -> Path:
    """Where the window's images are kept."""
    return herdr_home / FOLDER


def _name(suffix: str, now: float) -> str:
    return time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + f"-{secrets.token_hex(3)}{suffix}"


def _readers(env: Mapping[str, str], platform: str) -> list[tuple[list[str] | None, Callable[[str], list[str]]]]:
    """The clipboard tools to try: (how to list its types, None for a PNG-only tool; how to read one type)."""
    found = []
    if env.get("WAYLAND_DISPLAY") and shutil.which("wl-paste"):
        found.append((["wl-paste", "--list-types"], lambda kind: ["wl-paste", "--no-newline", "--type", kind]))
    if env.get("DISPLAY") and shutil.which("xclip"):
        found.append(
            (
                ["xclip", "-selection", "clipboard", "-t", "TARGETS", "-o"],
                lambda kind: ["xclip", "-selection", "clipboard", "-t", kind, "-o"],
            )
        )
    if platform == "darwin" and shutil.which("pngpaste"):
        found.append((None, lambda _kind: ["pngpaste", "-"]))
    return found


def clip(
    herdr_home: Path,
    *,
    run: Run = subprocess.run,
    env: Mapping[str, str] = os.environ,
    platform: str = sys.platform,
    now: float | None = None,
) -> Path:
    """Save the clipboard's image into the window's folder; its path. ValueError when there is none."""
    readers = _readers(env, platform)
    if not readers:
        raise ValueError(
            "the clipboard's image can't be read here: install wl-clipboard (Wayland), xclip (X11) or pngpaste (macOS)"
        )
    for list_types, read in readers:
        if list_types is None:
            kind: str | None = "image/png"
        else:
            listed = run(list_types, capture_output=True, timeout=CLIP_TIMEOUT, check=False)
            types = listed.stdout.decode("utf-8", "replace").split() if listed.returncode == 0 else []
            kind = next((k for k in KINDS if k in types), None)
        if kind is None:
            continue
        got = run(read(kind), capture_output=True, timeout=CLIP_TIMEOUT, check=False)
        if got.returncode != 0 or not got.stdout:
            continue
        return _keep(herdr_home, got.stdout, KINDS[kind], now)
    raise ValueError("the clipboard holds no image")


def add(herdr_home: Path, source: Path, *, now: float | None = None) -> Path:
    """Copy a dropped image file into the window's folder; its path. ValueError for anything else."""
    if source.suffix.lower() not in SUFFIXES:
        raise ValueError(f"{source.name} is not an image the agent can take (png, jpg, gif or webp)")
    if not source.is_file():
        raise ValueError(f"there is no file at {source}")
    data = source.read_bytes()
    return _keep(herdr_home, data, ".jpg" if source.suffix.lower() == ".jpeg" else source.suffix.lower(), now)


def _keep(herdr_home: Path, data: bytes, suffix: str, now: float | None) -> Path:
    if len(data) > MAX_BYTES:
        raise ValueError(f"the image is {len(data) // 1024} KB; the agent takes at most {MAX_BYTES // 1024 // 1024} MB")
    at = time.time() if now is None else now
    where = folder(herdr_home)
    where.mkdir(parents=True, exist_ok=True)
    prune(where, at)
    path = where / _name(suffix, at)
    path.write_bytes(data)
    return path


def prune(where: Path, now: float) -> None:
    """Remove the images older than KEEP_DAYS; nothing else in the folder."""
    cutoff = now - KEEP_DAYS * 86400
    old = [p for p in where.glob("*") if p.suffix in KINDS.values() and p.is_file() and p.stat().st_mtime < cutoff]
    for path in old:
        path.unlink(missing_ok=True)


def checked(herdr_home: Path, paths: list[str]) -> list[str]:
    """The images a message may carry: the window's own, each there and small enough; else a ValueError."""
    if len(paths) > MAX_IMAGES:
        raise ValueError(f"{len(paths)} images; one message takes at most {MAX_IMAGES}")
    where = folder(herdr_home).resolve()
    out = []
    for raw in paths:
        path = Path(raw).resolve()
        if path.parent != where or path.suffix not in KINDS.values() or not path.is_file():
            raise ValueError(f"{raw} is not an image the chat window kept")
        if path.stat().st_size > MAX_BYTES:
            raise ValueError(f"{path.name} is over {MAX_BYTES // 1024 // 1024} MB")
        out.append(str(path))
    return out
