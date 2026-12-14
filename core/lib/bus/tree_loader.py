"""Read and validate the manager-owned decision tree, or use the manager route."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Set
from math import isfinite
from pathlib import Path
from re import fullmatch
from runpy import run_path
from types import TracebackType

from bus.levels import LEVELS
from bus.listeners import specialist_problems
from bus.tree import Drop, Keep, Leaf, Lookup, Model, Node, Pick, Raise, Route, Rule, Unsure, walk

DEFAULT_ROOT = Route(("manager",))
_RAISE_KINDS = ("review", "approve", "merge", "error", "question", "decision")


class _LoadFailure:
    """Turn an install's import or validation failure into a problem string."""

    problem = ""

    def __enter__(self) -> _LoadFailure:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, exc: BaseException | None, trace: TracebackType | None
    ) -> bool:
        if isinstance(exc, (Exception, SystemExit)):
            self.problem = f"{type(exc).__name__}: {exc}"
            return True
        return False


def load(path: Path | str) -> tuple[Node | Leaf, str]:
    """Execute a trusted install's tree file without caching bytecode for it."""
    path = str(path)
    with _LoadFailure() as failure:
        root = run_path(path)["ROOT"]
        problems = check(root)
        if not problems:
            return root, ""
        failure.problem = "; ".join(problems)
    return DEFAULT_ROOT, f"{path}: {failure.problem}"


def _segment(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip()) and "/" not in value


def _node_problems(node: Node) -> list[str]:
    problems = []
    if not _segment(node.name):
        problems.append(f"invalid node name {node.name!r}")
    if isinstance(node, Rule):
        if not callable(node.test) or node.yes is None or node.no is None:
            problems.append("Rule needs a callable test and yes and no destinations")
    else:
        problems.extend(_branch_problems(node))
    return problems


def _branch_problems(node: Pick | Lookup | Model) -> list[str]:
    kind = type(node).__name__
    if isinstance(node, Pick) and not callable(node.choose):
        return ["Pick needs a callable chooser and a branch mapping"]
    if isinstance(node, Lookup) and (
        not isinstance(node.program, str) or not fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", node.program)
    ):
        return ["Lookup needs a program stem"]
    if isinstance(node, Model) and (not callable(node.ask) or not _valid_wait(node.threshold) or node.threshold > 1):
        return ["Model needs a callable ask and a threshold in [0, 1]"]
    if not isinstance(node.branches, Mapping):
        return [f"{kind} needs a branch mapping"]
    if any(not _segment(key) or child is None for key, child in node.branches.items()):
        return [f"{kind} needs named branches with destinations"]
    return []


def _names(value: object) -> bool:
    return isinstance(value, tuple) and all(isinstance(name, str) and name.strip() for name in value)


def _valid_wait(value: object) -> bool:
    if type(value) is int:
        return value >= 0
    return isinstance(value, float) and isfinite(value) and value >= 0


def _recipient_problems(
    route: Route, known: Set[str] | None, branch: str, specialist_check: Callable[[str, str], str | None] | None
) -> list[str]:
    if not _names(route.owner_chain) or not route.owner_chain or not _names(route.fyi):
        return ["Route needs a nonempty owner chain and valid listener names"]
    names = (*route.owner_chain, *route.fyi)
    problems = [] if specialist_check is None else list(specialist_problems(names, branch, specialist_check))
    if known is not None:
        problems.extend(f"unknown listener {name!r}" for name in names if name not in known)
    return problems


def _route_problems(
    route: Route, known: Set[str] | None, branch: str, specialist_check: Callable[[str, str], str | None] | None
) -> list[str]:
    problems = _recipient_problems(route, known, branch, specialist_check)
    if route.level is not None and route.level not in LEVELS:
        problems.append(f"invalid Route level {route.level!r}")
    if route.within is not None and not _valid_wait(route.within):
        problems.append("Route within must be non-negative seconds")
    if not _names(route.labels):
        problems.append("Route labels must be a tuple of nonempty strings")
    return problems


def _leaf_problems(
    leaf: object, known: Set[str] | None, branch: str, specialist_check: Callable[[str, str], str | None] | None
) -> list[str]:
    if isinstance(leaf, Route):
        return _route_problems(leaf, known, branch, specialist_check)
    if isinstance(leaf, Raise) and leaf.kind not in _RAISE_KINDS:
        return [f"invalid Raise.kind {leaf.kind!r}"]
    if isinstance(leaf, Drop) and not isinstance(leaf.reason, str):
        return ["Drop reason must be a string"]
    if not isinstance(leaf, (Keep, Raise, Drop, Unsure)):
        return [f"invalid tree destination: {type(leaf).__name__}"]
    return []


def check(
    root: object,
    *,
    known_listeners: Set[str] | None = None,
    specialist_check: Callable[[str, str], str | None] | None = None,
) -> list[str]:
    """Check structure and, when supplied, the install's listeners and specialist branches."""
    if not isinstance(root, (Rule, Pick, Lookup, Model, Route, Keep, Raise, Drop)):
        return ["ROOT must be a node or a leaf"]
    problems: list[str] = []
    try:
        for path, item in walk(root):
            where = "/".join(path) or "ROOT"
            if isinstance(item, (Rule, Pick, Lookup, Model)):
                invalid = _node_problems(item)
                if invalid:  # Broken edges cannot be walked safely.
                    return [*problems, *(f"{where}: {problem}" for problem in invalid)]
            else:
                invalid = _leaf_problems(item, known_listeners, path[0] if path else "", specialist_check)
                problems.extend(f"{where}: {problem}" for problem in invalid)
    except ValueError as exc:
        problems.append(str(exc))
    return problems
