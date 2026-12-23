"""Check dependency direction without importing the code being checked."""

from __future__ import annotations

import ast
import unittest
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

CORE = Path(__file__).resolve().parents[1]
AREAS = ("lib", "bin", "sources", "demo")
LAYERS = ("model", "store", "logic", "service")
# Map each library package to its module layers, including its __init__ if present.
# Keys inside a package are paths relative to it, without the .py suffix.
PACKAGE_LAYERS: dict[str, dict[str, str]] = {
    "bus": {
        "__init__": "model",
        "event": "model",
        "levels": "model",
        "tags": "model",
        "listeners": "model",
        "entries": "model",
        "schedule": "model",
        "log": "store",
        "bookmarks": "store",
        "proc": "store",
        "waiting": "logic",
        "tree": "logic",
        "tree_loader": "logic",
        "diagram": "logic",
        "router": "logic",
        "claims": "logic",
        "source_spec": "logic",
        "runner": "logic",
        "legacy_source": "logic",
        "ingest": "logic",
        "fixtures": "logic",
        "replay": "logic",
        "digest": "logic",
        "lookup": "logic",
        "service": "service",
        "connector": "service",
    },
    "chat": {"__init__": "model", "blocks": "model", "settings": "store", "commands/_discovery": "service"},
    "checks": {
        "_discovery": "service", "boards_approved": "logic", "loop_config": "logic", "machine": "logic", "signals_bus": "logic",
        "winddown": "logic",
    },
    "commands": {"_discovery": "service"},
    "demo": {
        "__init__": "model",
        "model": "model",
        "manifest": "store",
        "seed": "store",
        "preflight": "logic",
        "mcp_client": "logic",
        "play": "logic",
        "beats": "logic",
        "herdr_mem": "logic",
        "lifecycle": "logic",
        "tour": "service",
        "standin": "service",
        "standin_io": "service",
        "window": "service",
        "window_proc": "service",
        "window_tour": "service",
        "cli": "service",
    },
    "usage": {
        "prices": "model", "ledger": "store", "scan": "store", "places": "logic", "report": "logic", "text": "logic",
        "service": "service",
    },
    "hubtools": {
        "__init__": "service",
        "server": "service",
        "shell": "service",
    },
    "owner": {
        "clock": "model",
        "model": "model",
        "zones": "model",
        "store": "store",
        "reminders": "logic",
        "prompt": "logic",
    },
    "release": {"__init__": "model", "version": "store", "notes": "store", "migrations": "logic"},
    "skillstore": {
        "__init__": "model", "provider": "logic", "assembly": "logic", "launch": "service", "context": "logic",
    },
    "specialists": {
        "__init__": "model",
        "store": "store",
        "manifest": "store",
        "job": "store",
        "interface": "logic",
        "mcp_access": "logic",
        "decision": "logic",
        "setup_gate": "logic",
        "registry": "service",
        "listing": "service",
        "background": "service",
        "class_policy": "service",
        "standing": "service",
    },
    "views": {
        "__init__": "service", "overlay": "store", "declare": "logic", "layout": "logic", "report": "logic",
        "chats": "logic", "carry": "logic",
    },
    "wiring": {
        "__init__": "model",
        "prefix": "model",
        "items": "store",
        "layout": "logic",
        "legacy": "logic",
        "install_links": "logic",
        "machine_files": "logic",
        "panel": "logic",
        "machine_wiring": "service",
    },
}
# Discovered tool and command modules are logic unless declared otherwise.
_PACKAGE_DEFAULT_LAYERS = {"hubtools": "logic", "commands": "logic", "chat": "logic"}
_FROZEN_CYCLE = frozenset({"core.lib.attention", "core.lib.policy"})
# Freeze individual loaders, not permission for the whole module to load code.
# The hub and Attention reuse the existing cos command module.
# Attention starts the other bin script as a subprocess; that is not an import.
_FILE_LOADERS = {
    ("core.lib.attention", "run_light", "COS"): "core.bin.cos",
    ("core.lib.hubtools.base", "load_cos_cli", "path"): None,
    ("core.lib.watch", "load_file", "path"): None,
    ("core.lib.dispatch", "load_file", "path"): None,
    ("core.lib.hubtools.catalog", "_load", "path"): None,
    ("core.lib.bus.tree_loader", "load", "path"): None,
    ("core.lib.bus.legacy_source", "_load", "source_file"): None,
}
_PATH_CALLS = {"spec_from_file_location", "SourceFileLoader", "SourcelessFileLoader", "run_path"}
_NAME_CALLS = {"import_module", "__import__", "run_module"}


def _module(path: Path) -> str:
    parts = path.with_suffix("").parts
    return ".".join(("core", *(parts[:-1] if parts[-1] == "__init__" else parts)))


def _in_area(module: str, area: str) -> bool:
    return module == f"core.{area}" or module.startswith(f"core.{area}.")


def _qualify(name: str, origin: str, modules: dict[str, Path]) -> str:
    if name == "core" or name.startswith("core."):
        return name
    head, dot, _ = name.partition(".")
    own = origin.split(".")[1]
    for area in dict.fromkeys((own, *AREAS)):
        candidate = f"core.{area}.{head}"
        if any(m.startswith(candidate + ".") for m in modules) or (
            candidate in modules and (not dot or modules[candidate].stem == "__init__")
        ):
            return f"core.{area}.{name}"
    if head in AREAS:
        return f"core.{name}"
    return name


def _imports(node: ast.Import | ast.ImportFrom, origin: str, modules: dict[str, Path]) -> set[str]:
    if isinstance(node, ast.Import):
        return {_qualify(alias.name, origin, modules) for alias in node.names}
    if node.level:
        is_init = modules[origin].stem == "__init__"
        parts = origin.split(".")
        depth = len(parts) - node.level + int(is_init)
        base = ".".join([*parts[:depth], *(node.module or "").split(".")]).rstrip(".")
    else:
        base = _qualify(node.module or "", origin, modules)
    targets = {f"{base}.{alias.name}" for alias in node.names if alias.name != "*"}
    sibling_import = node.level and not node.module and targets and targets <= modules.keys()
    if not sibling_import:
        targets.add(base)
    return targets


def _path_target(expr: ast.AST, assignments: dict[str, ast.expr]) -> str | None:
    if isinstance(expr, ast.Name):
        expr = assignments.get(expr.id, expr)
    pieces = []
    literals = [n for n in ast.walk(expr) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    for node in sorted(literals, key=lambda n: (n.lineno, n.col_offset)):
        pieces.extend(node.value.replace("\\", "/").split("/"))
    for area in ("bin", "sources", "demo"):
        if area in pieces:
            tail = pieces[pieces.index(area) + 1 :]
            return ".".join(("core", area, *[p.removesuffix(".py") for p in tail]))
    return None


def _argument(node: ast.Call, pos: int, *names: str) -> ast.expr | None:
    if len(node.args) > pos:
        return node.args[pos]
    return next((arg.value for arg in node.keywords if arg.arg in names), None)


def _loader_names(tree: ast.Module) -> dict[str, str]:
    return {
        alias.asname: alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
        if alias.asname and alias.name in (_NAME_CALLS | _PATH_CALLS)
    }


def _load_paths(tree: ast.Module, origin: str) -> tuple[set[str], list[str]]:
    assignments = {
        target.id: node.value
        for node in tree.body
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    functions = {
        id(call): fn.name
        for fn in ast.walk(tree)
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))
        for call in ast.walk(fn)
        if isinstance(call, ast.Call)
    }
    aliases = _loader_names(tree)
    used: Counter[tuple[str, str, str]] = Counter()
    targets, bad = set(), []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        leaf = ast.unparse(node.func).rsplit(".", 1)[-1]
        loader = aliases.get(leaf, leaf)
        if loader not in _PATH_CALLS:
            continue
        pos = int(loader != "run_path")
        expr = _argument(node, pos, "location", "path", "path_name")
        target = _path_target(expr, assignments) if expr else None
        key = (origin, functions.get(id(node), ""), ast.unparse(expr) if expr else "")
        used[key] += 1
        if key in _FILE_LOADERS and target == _FILE_LOADERS[key] and used[key] == 1:
            continue
        if _in_area(origin, "lib") and not target:
            bad.append(f"{origin}:{node.lineno}: new file loader with an unresolved target")
        if target:
            targets.add(target)
    return targets, bad


def _dependencies(tree: ast.Module, origin: str, modules: dict[str, Path]) -> tuple[set[str], list[str]]:
    targets, bad = _load_paths(tree, origin)
    aliases = _loader_names(tree)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            targets.update(_imports(node, origin, modules))
        if (
            isinstance(node, ast.Call)
            and aliases.get(ast.unparse(node.func), ast.unparse(node.func).rsplit(".", 1)[-1]) in _NAME_CALLS
        ):
            expr = _argument(node, 0, "name", "mod_name")
            if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
                package = _argument(node, 1, "package")
                targets.add(_dynamic_name(expr.value, package, origin, modules))
            elif _in_area(origin, "lib"):
                bad.append(f"{origin}:{node.lineno}: dynamic import without a literal module name")
    return targets, bad


def _dynamic_name(name: str, package: ast.expr | None, origin: str, modules: dict[str, Path]) -> str:
    if name.startswith(".") and isinstance(package, ast.Constant) and isinstance(package.value, str):
        base = _qualify(package.value, origin, modules).split(".")
        suffix = name.lstrip(".")
        level = len(name) - len(suffix)
        return ".".join([*base[: len(base) - level + 1], suffix]).rstrip(".")
    return _qualify(name, origin, modules)


def _graph(core: Path) -> tuple[dict[str, set[str]], list[str]]:
    modules = {_module(path.relative_to(core)): path for area in AREAS for path in (core / area).rglob("*.py")}
    graph: dict[str, set[str]] = {}
    bad = []
    for origin, path in sorted(modules.items()):
        if _in_area(origin, "demo"):
            continue
        targets, errors = _dependencies(ast.parse(path.read_bytes(), filename=str(path)), origin, modules)
        bad.extend(errors)
        graph[origin] = set()
        for target in sorted(targets):
            area = target.split(".")[1] if target.startswith("core.") else ""
            if area == "demo" or (_in_area(origin, "lib") and area in {"bin", "sources"}):
                bad.append(f"{origin} imports {target}")
            parts = target.split(".")
            graph[origin].update(
                parent
                for i in range(2, len(parts) + 1)
                if (parent := ".".join(parts[:i])) in modules
                and (parent == target or (origin != parent and not origin.startswith(parent + ".")))
            )
    return graph, bad


def _reachable(graph: dict[str, set[str]], start: str) -> set[str]:
    seen = set()
    pending = list(graph[start])
    while pending:
        target = pending.pop()
        if target not in seen:
            seen.add(target)
            pending.extend(graph.get(target, ()))
    return seen


def _cycles(graph: dict[str, set[str]]) -> set[frozenset[str]]:
    reach = {m: _reachable(graph, m) for m in graph}
    return {frozenset(n for n in targets if m in reach.get(n, ())) for m, targets in reach.items() if m in targets}


def _declared_layers(core: Path) -> tuple[dict[str, int], list[str]]:
    actual = {p.name: p for p in (core / "lib").iterdir() if p.is_dir() and any(p.rglob("*.py"))}
    levels, bad = {}, []
    for name, folder in sorted(actual.items()):
        declared = PACKAGE_LAYERS.get(name, {})
        for path in sorted(folder.rglob("*.py")):
            key = path.relative_to(folder).with_suffix("").as_posix()
            layer = declared.get(key, _PACKAGE_DEFAULT_LAYERS.get(name))
            if layer is None or layer not in LAYERS:
                bad.append(f"core/lib/{name}/{key}.py has no layer in PACKAGE_LAYERS")
            else:
                levels[_module(path.relative_to(core))] = LAYERS.index(layer)
    return levels, bad


def _upward(graph: dict[str, set[str]], levels: dict[str, int]) -> list[str]:
    return [
        f"{origin} imports upward to {target}"
        for origin in sorted(levels)
        for target in sorted(graph[origin])
        if target in levels and origin.split(".")[2] == target.split(".")[2] and levels[target] > levels[origin]
    ]


class ArchitectureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.graph, cls.boundaries = _graph(CORE)

    def test_import_boundaries(self) -> None:
        self.assertEqual(self.boundaries, [])

    def test_library_cycles(self) -> None:
        lib = {m: {n for n in edges if _in_area(n, "lib")} for m, edges in self.graph.items() if _in_area(m, "lib")}
        self.assertEqual(sorted(sorted(c) for c in _cycles(lib) - {_FROZEN_CYCLE}), [])

    def test_library_layers(self) -> None:
        levels, bad = _declared_layers(CORE)
        self.assertEqual(bad + _upward(self.graph, levels), [])


class ArchitectureFixtureTests(unittest.TestCase):
    def test_boundaries_cover_qualified_flat_and_dynamic_imports(self) -> None:
        with _tree(
            {
                "lib/shop.py": "def load():\n    import core.bin.blog\n    import acme\n",
                "lib/__init__.py": "import core.sources.acme\n",
                "bin/blog.py": "from demo import seed\n",
                "sources/acme.py": "from importlib import import_module as load\nload('.demo.seed', package='core')\n",
                "demo/seed.py": "",
            }
        ) as core:
            _, bad = _graph(core)
        self.assertIn("core.lib imports core.sources.acme", bad)
        self.assertIn("core.lib.shop imports core.bin.blog", bad)
        self.assertIn("core.lib.shop imports core.sources.acme", bad)
        self.assertIn("core.bin.blog imports core.demo.seed", bad)
        self.assertIn("core.sources.acme imports core.demo.seed", bad)

    def test_legacy_loader_does_not_exempt_its_whole_module(self) -> None:
        with _tree(
            {
                "lib/watch.py": """
from importlib.util import spec_from_file_location as load

def load_file(path):
    load('shop', path)
    load('blog', location=path)
    load('acme', 'core/demo/acme.py')
"""
            }
        ) as core:
            _, bad = _graph(core)
        self.assertEqual(len(bad), 2)
        self.assertIn("unresolved target", bad[0])
        self.assertIn("core.lib.watch imports core.demo.acme", bad)

    def test_package_declarations_and_relative_imports(self) -> None:
        with _tree(
            {
                "lib/shop/__init__.py": "from . import blog\n",
                "lib/shop/blog.py": "from . import acme\n",
                "lib/shop/acme.py": "",
            }
        ) as core:
            graph, imports = _graph(core)
            _, missing = _declared_layers(core)
            with patch.dict(PACKAGE_LAYERS, {"shop": {"__init__": "logic", "blog": "model", "acme": "store"}}):
                layers, bad = _declared_layers(core)
        self.assertEqual(len(missing), 3)
        self.assertEqual(bad + imports, [])
        self.assertEqual(_cycles(graph), set())
        self.assertEqual(_upward(graph, layers), ["core.lib.shop.blog imports upward to core.lib.shop.acme"])

    def test_cycle_with_more_members_is_not_frozen(self) -> None:
        graph = {
            "core.lib.attention": {"core.lib.policy"},
            "core.lib.policy": {"core.lib.attention", "core.lib.shop"},
            "core.lib.shop": {"core.lib.policy"},
            "core.lib.blog": {"core.lib.blog"},
        }
        self.assertEqual(
            _cycles(graph) - {_FROZEN_CYCLE},
            {
                frozenset({"core.lib.attention", "core.lib.policy", "core.lib.shop"}),
                frozenset({"core.lib.blog"}),
            },
        )


@contextmanager
def _tree(files: dict[str, str]) -> Iterator[Path]:
    with TemporaryDirectory() as folder:
        core = Path(folder)
        for name, source in files.items():
            path = core / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(source, encoding="utf-8")
        yield core
