#!/usr/bin/env python3
"""Check a contribution against the commit it started from."""

from __future__ import annotations

import argparse
import ast
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import tokenize
from collections import Counter
from pathlib import Path
from typing import NamedTuple

_PYTHON = ("core/", "bin/", "tools/", "chief_of_staff/")
_SCRIPTS = ("core/harness/pi/bin/claude", "core/demo/bin/claude")
_LIB = "core/lib/"
_BIG = (
    "core/bin/cos-mcp.py",
    "core/bin/cos.py",
    "core/bin/attention.py",
    "core/lib/attention.py",
    "core/lib/hub.py",
    "core/lib/policy.py",
    "core/lib/watch.py",
    "core/lib/instance.py",
)
_MACHINE_MODULES = {"clock.py", "paths.py", "place.py", "env.py"}
_MACHINE = {
    "time.time",
    "time.time_ns",
    "time.monotonic",
    "time.monotonic_ns",
    "time.sleep",
    "time.perf_counter",
    "time.perf_counter_ns",
    "time.localtime",
    "time.gmtime",
    "time.ctime",
    "time.strftime",
    "datetime.datetime.now",
    "datetime.datetime.utcnow",
    "datetime.datetime.today",
    "datetime.date.today",
    "pathlib.Path.home",
    "pathlib.Path.cwd",
    "pathlib.Path.expanduser",
    "os.path.expanduser",
    "os.getcwd",
    "os.getcwdb",
    "os.environ",
    "os.environb",
    "os.getenv",
    "os.getenvb",
    "socket.gethostname",
}
_CLOCK_DEFAULTS = {"time.localtime", "time.gmtime", "time.ctime", "time.strftime"}
_MAX_FILE, _MAX_FUNCTION, _MAX_GROWTH = 400, 50, 40
_HUNK = re.compile(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@")
_TYPE_ERROR = re.compile(r"^(.+?):(\d+)(?::\d+)?: error: (.*)$")
_SUPPRESSION = re.compile(r"^#\s*(?:noqa\b|type:\s*ignore\b|ruff:\s*noqa\b|mypy:)", re.IGNORECASE)

# Standard-library top-level names, including platform-specific modules.
_STDLIB_39 = frozenset(
    re.findall(
        r"\S+",
        """
    __future__ _abc _aix_support _ast _asyncio _bisect _blake2 _bz2 _codecs _codecs_cn _codecs_hk _codecs_iso2022
    _codecs_jp _codecs_kr _codecs_tw _collections _collections_abc _compat_pickle _compression _contextvars
    _crypt _csv _ctypes _curses _curses_panel _datetime _dbm _decimal _elementtree _frozen_importlib
    _frozen_importlib_external _functools _gdbm _hashlib _heapq _imp _io _json _locale _lsprof _lzma _markupbase
    _md5 _msi _multibytecodec _multiprocessing _opcode _operator _osx_support _overlapped _peg_parser _pickle
    _posixshmem _posixsubprocess _py_abc _pydatetime _pydecimal _pyio _pylong _queue _random _scproxy _sha1 _sha2
    _sha3 _signal _sitebuiltins _socket _sqlite3 _sre _ssl _stat _statistics _string _strptime _struct _symtable
    _thread _threading_local _tkinter _tokenize _tracemalloc _typing _uuid _warnings _weakref _weakrefset _winapi
    _wmi _zoneinfo abc aifc antigravity argparse array ast asyncio atexit audioop base64 bdb binascii binhex
    bisect builtins bz2 cProfile calendar cgi cgitb chunk cmath cmd code codecs codeop collections colorsys
    compileall concurrent configparser contextlib contextvars copy copyreg crypt csv ctypes curses dataclasses
    datetime dbm decimal difflib dis distutils doctest email encodings ensurepip enum errno faulthandler fcntl
    filecmp fileinput fnmatch formatter fractions ftplib functools gc genericpath getopt getpass gettext glob
    graphlib grp gzip hashlib heapq hmac html http idlelib imaplib imghdr importlib inspect io ipaddress
    itertools json keyword lib2to3 linecache locale logging lzma mailbox mailcap marshal math mimetypes mmap
    modulefinder msilib msvcrt multiprocessing netrc nis nntplib nt ntpath nturl2path numbers opcode operator
    optparse os ossaudiodev parser pathlib pdb pickle pickletools pipes pkgutil platform plistlib poplib posix
    posixpath pprint profile pstats pty pwd py_compile pyclbr pydoc pydoc_data pyexpat queue quopri random re
    readline reprlib resource rlcompleter runpy sched secrets select selectors shelve shlex shutil signal site
    smtplib sndhdr socket socketserver spwd sqlite3 sre_compile sre_constants sre_parse ssl stat statistics
    string stringprep struct subprocess sunau symbol symtable sys sysconfig syslog tabnanny tarfile telnetlib
    tempfile termios textwrap this threading time timeit tkinter token tokenize trace traceback tracemalloc tty
    turtle turtledemo types typing unicodedata unittest urllib uu uuid venv warnings wave weakref webbrowser
    winreg winsound wsgiref xdrlib xml xmlrpc zipapp zipfile zipimport zlib zoneinfo
    """,
    )
)


class _CheckError(Exception):
    """A command could not complete the check."""


class _Finding(NamedTuple):
    path: str
    line: int
    code: str
    message: str

    def label(self) -> str:
        """Render one finding with its location."""
        return f"{self.path}:{self.line} {self.code} {self.message}"


def _run(root: Path, *args: str, allowed: tuple[int, ...] = (0,)) -> bytes:
    result = subprocess.run(args, cwd=root, capture_output=True, check=False)
    if result.returncode not in allowed:
        details = (result.stderr or result.stdout).decode(errors="replace").strip()
        raise _CheckError(f"{args[0]} {args[1]} failed: {details or result.returncode}")
    return result.stdout


def _changed_python(root: Path, base: str) -> tuple[list[str], list[str]]:
    added = _run(root, "git", "diff", "--name-only", "--no-renames", "--diff-filter=A", "-z", base, "--")
    others = _run(root, "git", "ls-files", "--others", "--exclude-standard", "-z")
    modified = _run(root, "git", "diff", "--name-only", "--no-renames", "--diff-filter=MT", "-z", base, "--")
    return _python_paths(root, added + others), _python_paths(root, modified)


def _python_paths(root: Path, raw: bytes) -> list[str]:
    paths = set(os.fsdecode(raw).split("\0"))
    return sorted(
        p
        for p in paths
        if p.startswith(_PYTHON)
        and not p.startswith("core/templates/")
        and (p.endswith(".py") or p in _SCRIPTS)
        and (root / p).is_file()
    )


def _added_lines(root: Path, base: str, path: str) -> set[int]:
    patch = _run(root, "git", "--literal-pathspecs", "diff", "--no-ext-diff", "--no-textconv", "-U0", base, "--", path)
    lines: set[int] = set()
    for line in patch.decode(errors="replace").splitlines():
        match = _HUNK.match(line)
        if match:
            start, count = int(match[1]), int(match[2] or "1")
            lines.update(range(start, start + count))
    return lines


def _snapshot(root: Path, base: str, target: Path) -> None:
    data = _run(root, "git", "archive", "--format=tar", base)
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        for member in archive:
            if member.isfile():
                path = target / member.name
                if not path.resolve().is_relative_to(target):
                    raise _CheckError(f"base archive contains an invalid path: {member.name}")
                stream = archive.extractfile(member)
                if stream is not None:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(stream.read())


def _lint(root: Path, config: Path, paths: list[str]) -> list[_Finding]:
    if not paths:
        return []
    data = _run(
        root,
        "ruff",
        "check",
        "--config",
        str(config),
        "--no-cache",
        "--ignore-noqa",
        "--output-format",
        "json",
        *paths,
        allowed=(0, 1),
    )
    return [
        _Finding(
            Path(item["filename"]).relative_to(root).as_posix(),
            item["location"]["row"],
            item["code"] or "syntax",
            item["message"],
        )
        for item in json.loads(data)
    ]


def _lint_bar(root: Path, old: Path, new: list[str], touched: dict[str, set[int]]) -> list[str]:
    config = root / "pyproject.toml"
    bad = [f"new file {f.label()}" for f in _lint(root, config, new)]
    if new:
        report = _run(root, "ruff", "format", "--config", str(config), "--no-cache", "--check", *new, allowed=(0, 1))
        bad.extend(line for line in report.decode().splitlines() if line.startswith("Would reformat:"))
    now = _lint(root, config, list(touched))
    before = Counter((f.path, f.code) for f in _lint(old, config, [p for p in touched if (old / p).is_file()]))
    counts = Counter((f.path, f.code) for f in now)
    bad.extend(
        f"{p}: {code} went from {before[p, code]} to {n}"
        for (p, code), n in sorted(counts.items())
        if n > before[p, code]
    )
    bad.extend(f"added line {f.label()}" for f in now if f.line in touched[f.path])
    return bad


def _types(root: Path, config: Path, paths: list[str]) -> list[_Finding]:
    output = _run(
        root,
        "mypy",
        "--config-file",
        str(config),
        "--no-incremental",
        "--cache-dir",
        os.devnull,
        "--no-error-summary",
        *paths,
        allowed=(0, 1),
    ).decode()
    return [_Finding(m[1], int(m[2]), "mypy", m[3]) for line in output.splitlines() if (m := _TYPE_ERROR.match(line))]


def _type_bar(root: Path, old: Path, new: list[str], touched: dict[str, set[int]]) -> list[str]:
    config = root / "pyproject.toml"
    strict = [p for p in new if p.startswith(_LIB)]
    # mypy reports what the new files import too: only the new files' own lines are judged strictly.
    found = _types(root, config, ["--strict", *strict]) if strict else []
    bad = [f"strict {f.label()}" for f in found if f.path in strict]
    scope = [_LIB.rstrip("/")]
    before = Counter((f.path, f.message) for f in _types(old, config, scope)) if (old / _LIB).is_dir() else Counter()
    now = _types(root, config, scope) if (root / _LIB).is_dir() else []
    for finding in now:
        key = (finding.path, finding.message)
        if finding.path not in strict and (before[key] <= 0 or finding.line in touched.get(finding.path, ())):
            bad.append(f"new type error {finding.label()}")
        before[key] -= 1
    return bad


def _functions(node: ast.AST, prefix: str = "") -> dict[tuple[str, int], tuple[int, int]]:
    found: dict[tuple[str, int], tuple[int, int]] = {}

    def visit(parent: ast.AST, namespace: str) -> None:
        for child in ast.iter_child_nodes(parent):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = f"{namespace}{child.name}"
                if not isinstance(child, ast.ClassDef):
                    key = (name, seen[name])
                    seen[name] += 1
                    found[key] = (child.lineno, child.end_lineno or child.lineno)
                visit(child, name + ".")
            else:
                visit(child, namespace)

    seen: Counter[str] = Counter()
    visit(node, prefix)
    return found


def _function_sizes(path: str, tree: ast.Module, old: Path, touched: set[int] | None) -> list[str]:
    before = _functions(ast.parse((old / path).read_bytes())) if (old / path).is_file() else {}
    bad = []
    for key, (start, end) in _functions(tree).items():
        old_start, old_end = before.get(key, (1, 0))
        size = end - start + 1
        if size > max(_MAX_FUNCTION, old_end - old_start + 1) and (
            touched is None or not touched.isdisjoint(range(start, end + 1))
        ):
            bad.append(f"{path}:{start} {key[0]} is {size} lines; limit 50")
    return bad


def _import_effects(path: str, tree: ast.Module) -> list[str]:
    bad = []
    definitions = (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    for node in tree.body:
        if isinstance(node, definitions) or (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)):
            continue
        text = ast.unparse(node)
        guarded = isinstance(node, ast.If) and ast.unparse(node.test) in {"TYPE_CHECKING", "typing.TYPE_CHECKING"}
        assignment = isinstance(node, (ast.Assign, ast.AnnAssign)) and "sys.path" not in text
        if not (guarded or assignment):
            bad.append(f"{path}:{node.lineno} runs at import: {text[:70]}")
    return bad


def _aliases(tree: ast.Module) -> dict[str, str]:
    aliases = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            aliases.update((a.asname, a.name) for a in node.names if a.asname)
        if isinstance(node, ast.ImportFrom) and node.module and not node.level:
            aliases.update((a.asname or a.name, f"{node.module}.{a.name}") for a in node.names)
    return aliases


def _machine_reads(path: str, tree: ast.Module) -> list[str]:
    aliases = _aliases(tree)
    bad = []
    timed = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call) and (n.args or n.keywords)}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Name, ast.Attribute)) or not isinstance(node.ctx, ast.Load):
            continue
        first, dot, rest = ast.unparse(node).partition(".")
        name = aliases.get(first, first) + dot + rest
        if name in _MACHINE and not (name in _CLOCK_DEFAULTS and id(node) in timed):
            bad.append(f"{path}:{node.lineno} reads {name}: pass the clock, environment and paths in")
    return bad


def _stdlib_names() -> set[str]:
    # Python 3.9 does not expose sys.stdlib_module_names.
    return set(getattr(sys, "stdlib_module_names", _STDLIB_39)) | _STDLIB_39


def _shape(path: str, root: Path, old: Path, touched: set[int] | None) -> list[str]:
    source = (root / path).read_bytes()
    try:
        tree = ast.parse(source, path, feature_version=(3, 9))
    except SyntaxError as exc:
        return [f"{path}:{exc.lineno} is not Python 3.9: {exc.msg}"]
    bad = [
        f"{path}:{t.start[0]} suppresses a quality check"
        for t in tokenize.tokenize(io.BytesIO(source).readline)
        if t.type == tokenize.COMMENT and _SUPPRESSION.match(t.string) and (touched is None or t.start[0] in touched)
    ]
    if not path.startswith("core/tests/"):
        bad.extend(_function_sizes(path, tree, old, touched))
        if touched is None and len(source.splitlines()) > _MAX_FILE:
            bad.append(f"{path}: a new file holds at most 400 lines")
    if touched is None and path.startswith(_LIB):
        bad.extend(_import_effects(path, tree))
        if Path(path).name not in _MACHINE_MODULES:
            bad.extend(_machine_reads(path, tree))
        stdlib = _stdlib_names()
        bad.extend(
            f"{path}: {part} is a standard library module name"
            for part in Path(path).with_suffix("").parts[2:]
            if part in stdlib
        )
    return bad


def _growth(root: Path, base: str) -> list[str]:
    data = _run(root, "git", "diff", "--numstat", base, "--", *_BIG).decode()
    bad = []
    for line in data.splitlines():
        added, removed, path = line.split("\t", 2)
        if added.isdigit() and int(added) - int(removed) > _MAX_GROWTH:
            bad.append(f"{path} grew by more than 40 lines; put the logic in its own module")
    return bad


def check(root: Path, base: str) -> list[str]:
    """Return the quality findings for the worktree, including untracked files."""
    commit = _run(root, "git", "rev-parse", "--verify", "--end-of-options", base + "^{commit}").decode().strip()
    new, modified = _changed_python(root, commit)
    bad = _growth(root, commit)
    if not (new or modified):
        return bad
    touched = {p: _added_lines(root, commit, p) for p in modified}
    with tempfile.TemporaryDirectory() as folder:
        old = Path(folder).resolve()
        _snapshot(root, commit, old)
        bad.extend(_lint_bar(root, old, new, touched))
        bad.extend(_type_bar(root, old, new, touched))
        bad.extend(problem for p in new + modified for problem in _shape(p, root, old, touched.get(p)))
    return bad


def main(argv: list[str] | None = None) -> int:
    """Print the findings and return a nonzero status if the change fails the bar."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, help="commit the change started from")
    args = parser.parse_args(argv)
    try:
        bad = check(Path(__file__).resolve().parents[2], args.base)
    except (_CheckError, OSError, ValueError) as exc:
        print(f"Quality check could not run: {exc}", file=sys.stderr)
        return 1
    for finding in bad:
        print(finding)
    print("Quality check failed" if bad else "Quality check passed")
    return int(bool(bad))


if __name__ == "__main__":
    sys.exit(main())
