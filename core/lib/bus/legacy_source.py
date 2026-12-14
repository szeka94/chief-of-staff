"""Adapt a classic watch source to one JSON poll in an isolated child."""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping, Sequence
from contextlib import redirect_stdout
from importlib import import_module
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import CodeType
from typing import Protocol, cast

_ARG_COUNT = 2


class _ClassicSource(Protocol):
    name: str
    home: Path | None

    def poll(self, memory: dict[str, object]) -> object: ...


class _SourceLoader(SourceFileLoader):
    def get_code(self, fullname: str) -> CodeType:
        """Compile the source file itself, not a cached bytecode file."""
        path = self.get_filename(fullname)
        return self.source_to_code(self.get_data(path), path)


def _load(source_file: Path, home: Path, classic: type[_ClassicSource]) -> list[_ClassicSource]:
    name = f"cos_source_{source_file.stem}"
    loader = _SourceLoader(name, str(source_file))
    spec = spec_from_file_location(name, source_file, loader=loader)
    if spec is None:
        raise ImportError(f"cannot load {source_file}")
    module = module_from_spec(spec)
    loader.exec_module(module)
    sources = []
    for value in vars(module).values():
        if isinstance(value, type) and issubclass(value, classic) and value.__module__ == module.__name__:
            source = value()
            source.name = source.name or source_file.stem
            if hasattr(source, "home") and source.home is None:
                source.home = home
            sources.append(source)
    return sources


def run_file(source_file: Path, home: Path, payload: Mapping[str, object]) -> tuple[list[dict[str, object]], object]:
    """Poll one legacy file, returning its raw signal fields and updated memory."""
    bookmark = payload.get("bookmark")
    if bookmark is not None and not isinstance(bookmark, dict):
        raise ValueError("a legacy bookmark must be an object")
    memory = cast(dict[str, object], bookmark) if bookmark is not None else {}
    watch = import_module("watch")
    classic = cast(type[_ClassicSource], watch.Source)
    signal_type = cast(type[object], watch.Signal)
    slots = cast(tuple[str, ...], watch.Signal.__slots__)
    with redirect_stdout(sys.stderr):
        sources = _load(source_file, home, classic)
        if not sources:
            return [], bookmark
        if len(sources) != 1:
            raise ValueError("a legacy source file must define one Source class")
        signals = sources[0].poll(memory)
    if signals is None:
        signals = []
    if not isinstance(signals, list) or not all(isinstance(item, signal_type) for item in signals):
        raise TypeError("poll() must return a list of Signal")
    return [{key: getattr(item, key) for key in slots} for item in signals], memory


def main(argv: Sequence[str]) -> int:
    """Read one poll request and write the events followed by the bookmark."""
    if len(argv) != _ARG_COUNT:
        raise ValueError("the legacy adapter needs a source file and its target home")
    payload = json.loads(sys.stdin.readline())
    if not isinstance(payload, dict):
        raise TypeError("a source request must be a JSON object")
    rows, bookmark = run_file(Path(argv[0]), Path(argv[1]), payload)
    wire = [json.dumps(row, allow_nan=False) + "\n" for row in [*rows, {"bookmark": bookmark}]]
    sys.stdout.write("".join(wire))
    return 0
