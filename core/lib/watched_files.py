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
# What a template says of itself, whatever its name: CloudFormation, and Kubernetes at the top level.
INFRA = re.compile(r"AWSTemplateFormatVersion|\bAWS::\w+::\w+|^apiVersion:.*\n(?:.*\n)?kind:", re.MULTILINE)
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
        or (OPS_FOLDER.intersection(folders) and OPS_WORD.search(name))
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
    return path.casefold().endswith((".yaml", ".yml", ".json", ".template"))


def _settings(name: str, text: str) -> object:
    """A package file without its dependencies and version."""

    def rest(value: object) -> object:
        if isinstance(value, dict):
            return {k: rest(v) for k, v in value.items() if k not in DEPENDENCIES}
        return value

    return rest(json.loads(text) if name.endswith(".json") else toml_lite.loads(text))


def only_dependencies(path: str, before: str, after: str) -> bool:
    """Whether a change to package.json or pyproject.toml touches nothing but dependencies and the version."""
    name = path.rsplit("/", 1)[-1]
    if name not in ("package.json", "pyproject.toml") or not before or not after:
        return False
    try:
        return _settings(name, before) == _settings(name, after)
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
