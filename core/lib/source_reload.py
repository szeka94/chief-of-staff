"""Reload a home's own signal sources when their files change, so a fix needs no hub restart.

The hub's signal watch (core/lib/hubtools/server.py) loads its sources once, at its start: core's
defaults (`core/sources/`) and the home's own (`<home>/sources/`). Before this, a fix to a home's
source waited for the hub's restart, and the hub kept polling the old code meanwhile.

`HomeSources` loads both and, on every poll round (`Watch(reload=...)`), compares the size and
mtime of each `.py` and `.toml` file directly in the home's `sources/`:

- `<name>.py` or `<name>.toml` changed, or a new `<name>.py`: that file is loaded again, and its
  sources replace the ones it defined (`reloaded <name>` in the hub's log). A new home file named
  like a core default replaces the default, as it would at a start.
- a helper (`_<name>.py`) or a `.toml` of no source changed: every home source is loaded again,
  after the home's helper modules are dropped from `sys.modules`, so the sources import them anew.
- `<name>.py` removed: its sources are dropped. A core default it replaced comes back only at the
  next hub start.
- a change that won't load (an import error, a class that won't build, a name another source has):
  the old copy keeps running, and the watch sends one `source_reload_failed` line for it, until a
  later change loads; then one `source_reloaded`.

A reload is not a restart: a source's memory, last poll and failure count live in the watch's
state under its name, so the new copy carries on from them and no line fires twice.

Core's defaults are framework code and are never reloaded: a changed one waits for the hub's
restart, as `code_stamp` has the rest of the framework wait. A home source is loaded from its file
(not through the import system); whatever it imports still goes through the import system, so
`code_stamp.guard` refuses a framework module that is new to this hub, and that reload fails.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Callable

from watch import INFO, Signal, Source, load_file

FileStamp = tuple[int, int]  # mtime in nanoseconds, size
CORE = Path(__file__).resolve().parents[1]  # core/: framework code, never reloaded here


class HomeSources:
    """The sources a hub's watch polls, with the home's own reloaded when their files change."""

    def __init__(self, *defaults: Path, folder: Path, home: Path | None = None, log: Callable[[str], None]) -> None:
        self.defaults, self.folder, self.home, self.log = defaults, folder, home, log
        # A folder inside the framework is framework code: load it, never reload it.
        self.live = not _inside(folder, CORE)
        self.stamps: dict[str, FileStamp] = {}
        self.loaded: dict[str, tuple[Path, list[Source]]] = {}  # by file name, core's and the home's
        self.failed: set[str] = set()  # home files whose change didn't load, told once each

    def load(self) -> list[Source]:
        """Load every source, as at a hub start."""
        self.stamps = _stamps(self.folder)  # before loading: a change made meanwhile is seen next round
        for path in _files(*self.defaults, self.folder).values():
            self.loaded[path.name] = (path, load_file(path, home=self.home, log=self.log))
        sources = self._sources()
        _check_names(sources)
        return sources

    def check(self) -> tuple[list[Source] | None, list[Signal]]:
        """Reload what changed since the last round: the new list (None: unchanged), and lines to send."""
        if not self.live:
            return None, []
        now = _stamps(self.folder)
        changed = {name for name in now.keys() | self.stamps.keys() if now.get(name) != self.stamps.get(name)}
        if not changed:
            return None, []
        self.stamps = now
        stems: set[str] = set()
        for name in changed:
            stem, suffix = Path(name).stem, Path(name).suffix
            if stem.startswith("_") or (
                suffix == ".toml" and f"{stem}.py" not in now and f"{stem}.py" not in self.loaded
            ):
                stems |= {Path(n).stem for n in now if n.endswith(".py") and not n.startswith("_")}
                stems |= {Path(n).stem for n, (path, _) in self.loaded.items() if self._is_home(path)}
                self._forget_helpers()
            else:
                stems.add(stem)
        notes: list[Signal] = []
        swapped = [self._reload(stem, notes) for stem in sorted(stems)]
        return (self._sources() if any(swapped) else None), notes

    # --- one file -------------------------------------------------------------------------------
    def _reload(self, stem: str, notes: list[Signal]) -> bool:
        """Load `<stem>.py` again, or drop it when it's gone; whether the sources changed."""
        name = f"{stem}.py"
        path = self.folder / name
        old = self.loaded.get(name)
        if not path.is_file():
            self.failed.discard(stem)
            if old is None or not self._is_home(old[0]):
                return False
            del self.loaded[name]
            back = " (the core default comes back at the next hub start)" if self._default(name) else ""
            self.log(f"[signals] dropped {_names(old[1])}: sources/{name} was removed{back}")
            return True
        fresh, problem = self._load(name, path)
        if problem:  # a broken change never stops the hub's watch: the old copy runs on
            runs = ", so the watch keeps running its old copy" if old is not None and self._is_home(old[0]) else ""
            self.log(f"[signals] {name} changed but won't load{runs}: {problem}")
            if stem not in self.failed:
                self.failed.add(stem)
                notes.append(
                    Signal(
                        "source_reload_failed",
                        f"sources/{name} changed but won't load{runs}: {problem}",
                        f"fix the file (`python3 core/bin/signals.py --try {stem}` shows the error); "
                        "the watch loads it as soon as it changes again",
                    )
                )
            return False
        self.loaded[name] = (path, fresh)
        verb = "reloaded" if old is not None and self._is_home(old[0]) else "loaded"
        self.log(f"[signals] {verb} {_names(fresh)} from sources/{name}")
        if stem in self.failed:
            self.failed.discard(stem)
            notes.append(
                Signal("source_reloaded", f"sources/{name} loads again; the watch runs its new copy", level=INFO)
            )
        return True

    def _load(self, name: str, path: Path) -> tuple[list[Source], str]:
        """The file's sources, or what stops them loading ("" when nothing does)."""
        errors: list[str] = []
        try:
            fresh = load_file(path, home=self.home, log=errors.append)  # it logs whatever the file raises
        except (ImportError, SystemExit) as exc:  # a source that exits at import must not end the watch
            return [], repr(exc)
        if errors:
            return [], errors[0].split(": ", 1)[-1]
        try:
            _check_names(fresh + [s for n, (_, ss) in self.loaded.items() if n != name for s in ss])
        except ValueError as exc:
            return [], str(exc)
        return fresh, ""

    # --- helpers --------------------------------------------------------------------------------
    def _sources(self) -> list[Source]:
        return [s for _, sources in self.loaded.values() for s in sources]

    def _is_home(self, path: Path) -> bool:
        return path.parent.resolve() == self.folder.resolve()

    def _default(self, name: str) -> bool:
        return any((folder / name).is_file() for folder in self.defaults)

    def _forget_helpers(self) -> None:
        """Drop the home's helper modules from sys.modules, so the next import reads them anew.

        Only modules loaded from this folder: framework modules stay, and code_stamp decides
        what a running hub may still import.
        """
        folder = self.folder.resolve()
        for key, module in list(sys.modules.items()):
            origin = getattr(module, "__file__", None)
            if origin and Path(origin).resolve().parent == folder:
                del sys.modules[key]


def _files(*folders: Path) -> dict[str, Path]:
    """The source files to load, by name: a later folder's file replaces one of the same name."""
    paths = [p for f in folders if f.is_dir() for p in sorted(f.glob("*.py")) if not p.name.startswith("_")]
    return {p.name: p for i, p in enumerate(paths) if p.name not in {q.name for q in paths[i + 1 :]}}


def _check_names(sources: list[Source]) -> None:
    """Two sources of one name would share one memory: refuse them, as `watch.load_sources` does."""
    names = [s.name for s in sources]
    dupes = sorted({n for n in names if names.count(n) > 1})
    if dupes:
        raise ValueError(f"two sources share a name: {dupes}")


def _stamps(folder: Path) -> dict[str, FileStamp]:
    """Size and mtime of each `.py` and `.toml` file directly in the folder; {} when it is missing."""
    found: dict[str, FileStamp] = {}
    try:
        paths = list(folder.iterdir())
    except OSError:
        return found
    for path in paths:
        if path.suffix not in (".py", ".toml") or path.name.startswith("."):
            continue
        try:
            st = path.stat()
        except OSError:  # removed while we looked: the next round sees it gone
            continue
        if path.is_file():
            found[path.name] = (st.st_mtime_ns, st.st_size)
    return found


def _inside(path: Path, folder: Path) -> bool:
    try:
        path.resolve().relative_to(folder.resolve())
    except ValueError:
        return False
    return True


def _names(sources: list[Source]) -> str:
    return ", ".join(s.name for s in sources) or "nothing"
