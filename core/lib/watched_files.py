"""Which files of a worker's change need a manager's eye, by name.

Held: CI, deploy, infrastructure, release and migration files. A worker's push that changes one waits
for its initiative manager. Shown: whatever else runs, builds, configures or steers other agents. It
goes through, and whoever reviews the pull request is told where to look. Names alone can't find every
such file, so what is shown goes by the kind of file, not by a list of known names.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Collection

import toml_lite

CI = (".github/", ".gitlab-ci", ".circleci/", "azure-pipelines", "bitbucket-pipelines", "jenkinsfile")
# Never held by name: documents and tests. A test that CI starts by its path is held for that.
FREE = re.compile(r".*\.mdx?|(?:test_.*|.*_test)\.py|.*[._](?:test|spec)\.[cm]?[jt]sx?", re.DOTALL)
SCRIPTS = (".sh", ".bash", ".zsh", ".ps1", ".cmd", ".bat", ".rb", ".pl")
HELD_FOLDER = re.compile(
    r"deploy|dokploy|pulumi|terraform|cloudformation|kubernetes|ansible|fastlane|cloudflare"
    r"|(?:^|[-_.])(?:infra|k8s|helm|docker|dns|releases?)(?:$|[-_.])"
)
APP_CODE = {"lib", "src", "test", "tests"}  # below these, "infrastructure" is a layer of the app
HELD_NAME = re.compile(
    r".*(?:deploy|dokploy|pulumi|formation|dockerfile|entrypoint|app_?store|play_?store|exportoptions)"
    r"|\.dockerignore$|(?:docker-)?compose.*\.ya?ml$|nginx.*|caddyfile|procfile|crontab|.*\.tf(?:vars)?$"
    r"|_?build.*\.(?:sh|bash|ps1|cmd|bat)$|runbuild.*|.*signing.*\.(?:sh|bash|rb)$|.*\.(?:service|timer)$"
    r"|alembic\.ini$|\.npmrc$|\.pypirc$|\.releaserc.*|release\.config\..*|\.goreleaser.*|eas\.json$"
    r"|(?:vercel|fly|netlify|wrangler|railway|render|codemagic|firebase)(?:[._-].*)?\.(?:jsonc?|toml|ya?ml)$"
)
PROGRAMS = {"bin", "sbin", "libexec"}
OPS_FOLDER = {"script", "scripts", "tools", "ci", *PROGRAMS}
OPS_WORD = re.compile(r"release|publish|migrat")
SHOWN_NAME = re.compile(
    r"makefile|justfile|taskfile.*|rakefile|gemfile.*|\.pre-commit-config\.yaml|lefthook\.ya?ml|package\.json"
    r"|claude.*\.md|agents.*\.md|gemini\.md|skill\.md|\.cursorrules|\.?mcp.*\.json|setup\.(?:py|cfg)|conftest\.py"
    r"|.*\.(?:toml|ini|cfg|conf|plist|gradle|kts|properties|entitlements|xcconfig)"
    r"|.*\.config\.(?:[cm]?[jt]s|json)|\.env.*|\.[a-z-]+rc(?:\..*)?|doppler\.ya?ml"
    r"|[^.]+"  # no extension: often a program
)
SHOWN_FOLDER = {
    ".claude",
    ".agents",
    ".codex",
    ".cursor",
    ".pi",
    ".husky",
    ".githooks",
    ".vscode",
    ".zed",
    "skills",
    "compose",
}
DEPENDENCIES = {
    *("dependencies", "devDependencies", "peerDependencies", "optionalDependencies", "version"),
    *("optional-dependencies", "dependency-groups"),
}
# Where a package file has them. Anywhere else, like among the scripts, the same word is a name of its own.
TABLES = re.compile(r"(?:project|tool/poetry(?:/group/[^/]+)?)?")
# What a template says of itself, whatever its name: CloudFormation, and Kubernetes in any way YAML can write it.
CLOUD = re.compile(r"AWSTemplateFormatVersion|\bAWS::\w+::\w+")
# Quoted, a key counts anywhere. Bare, at a line's start or in braces, after any dashes, tags and anchors.
BEFORE = r"(?:^|[\r\x85\u2028\u2029{,])[ \t\ufeff]*(?:[-?][ \t]+|[!&][^\s{,]*[ \t]+)*[\"']?"
KUBERNETES = [
    re.compile(rf"""["']{key}["']\s*:|{BEFORE}{key}["']?\s*:""", re.MULTILINE) for key in ("apiVersion", "kind")
]
ESCAPED = re.compile(r"\\(?:x([0-9a-fA-F]{2})|u([0-9a-fA-F]{4}))")
SOURCE = re.compile(r"[/:]")  # in a dependency's version: a path, an address or another package, not a number
STEERS = re.compile(r"(?:claude|agents|gemini|skill).*\.md|\.cursorrules|\.?mcp.*\.json")
STEERS_FOLDER = {".claude", ".agents", ".codex", ".cursor", ".pi", "skills"}
NAMES = 30  # files or folders named in one message


def is_held(path: str) -> bool:
    """Whether a change to this file waits for the initiative manager."""
    path = path.casefold()
    *folders, name = path.split("/")
    if path.startswith(CI) or FREE.fullmatch(name):
        return path.startswith(CI)
    layer = folders[: folders.index("infrastructure")] if "infrastructure" in folders else ["src"]
    return bool(
        any(map(HELD_FOLDER.search, folders))
        or HELD_NAME.match(name)
        or not APP_CODE.intersection(layer)
        or (any("migration" in folder for folder in folders) and ("runner" in name or name == "env.py"))
        or (OPS_FOLDER.intersection(folders) and (OPS_WORD.search(name) or HELD_FOLDER.search(name)))
        or re.fullmatch(r"supabase/config\.toml|database/.*\.ya?ml|(?:.*/)?\.changeset/[^/]*", path, re.DOTALL)
    )


def is_shown(path: str) -> bool:
    """Whether whoever reviews a change to this file is told of it, when it isn't held."""
    *folders, name = path.casefold().split("/")
    if SHOWN_FOLDER.union(PROGRAMS).intersection(folders) or SHOWN_NAME.fullmatch(name) or name.endswith(SCRIPTS):
        return True
    return "deploy" in path.casefold()


def steers(path: str) -> bool:
    """Whether other agents read this file as instructions or settings: always named, never only counted."""
    *folders, name = path.casefold().split("/")
    return bool(STEERS_FOLDER.intersection(folders) or STEERS.fullmatch(name))


def may_be_infra(path: str) -> bool:
    """Whether this kind of file can be an infrastructure template: only its text says."""
    return path.casefold().endswith((".yaml", ".yml", ".json", ".template", ".tpl"))


def is_infra(text: str) -> bool:
    """Whether a template's text describes infrastructure, also when it hides that behind escapes."""
    text = ESCAPED.sub(lambda found: chr(int(found[1] or found[2], 16)), text)
    return "\0" in text or bool(CLOUD.search(text)) or all(key.search(text) for key in KUBERNETES)


def _settings(value: object, at: str = "") -> object:
    """A package file without its dependencies and version."""
    if not isinstance(value, dict):
        return value
    here = DEPENDENCIES if TABLES.fullmatch(at) else set()
    return {k: _settings(v, f"{at}/{k}" if at else str(k)) for k, v in value.items() if k not in here}


def _sources(value: object, *, inside: bool = False) -> set[str]:
    """The dependencies that come from somewhere else than the package site under their own name."""
    if isinstance(value, dict):
        found = {f"{k}={v}" for k, v in value.items() if inside and k in ("path", "git", "url", "file", "source")}
        return found.union(*(_sources(v, inside=inside or k in DEPENDENCIES) for k, v in value.items()))
    if isinstance(value, list):
        return set().union(*(_sources(v, inside=inside) for v in value))
    return {value} if inside and isinstance(value, str) and SOURCE.search(value) else set()


def only_dependencies(path: str, before: str, after: str) -> bool:
    """Whether a change to package.json or pyproject.toml touches nothing but dependencies and the version.

    A new dependency on a path, an address or a git repository is not one of those.
    """
    name = path.rsplit("/", 1)[-1]
    if name not in ("package.json", "pyproject.toml") or not before or not after:
        return False
    try:
        old, new = (json.loads(t) if name.endswith(".json") else toml_lite.loads(t) for t in (before, after))
        return _settings(old) == _settings(new) and _sources(new) <= _sources(old)
    except (ValueError, RecursionError):
        return False


def _folders(names: list[str], depth: int) -> Counter[str]:
    return Counter("/".join(name.split("/")[:-1][:depth]) or "." for name in names)


def too_many(names: list[str], always: Collection[str] = ()) -> bool:
    """Whether a message can't name the ones it always names, or not even the top folders of the rest."""
    rest = [name for name in names if name not in always]
    return len(always) > NAMES or len(_folders(rest, 1)) > NAMES


def listed(names: list[str], always: Collection[str] = ()) -> str:
    """The names for a message: escaped, so none adds words of its own, and by folder when they are many.

    Those in `always` are named whatever their number.
    """
    if len(names) <= NAMES:
        return ", ".join(map(ascii, names))
    kept, rest = [n for n in names if n in always], [n for n in names if n not in always]
    depth = max((name.count("/") for name in rest), default=1)
    while depth > 1 and len(_folders(rest, depth)) > NAMES:
        depth -= 1
    groups = _folders(rest, max(depth, 1)).most_common(NAMES)
    left = len(rest) - sum(count for _, count in groups)
    said = [*map(ascii, kept), *(f"{count} in {folder!a}" for folder, count in groups)]
    return f"{len(names)} files, by folder: {', '.join(said)}" + (f", {left} elsewhere" if left else "")
