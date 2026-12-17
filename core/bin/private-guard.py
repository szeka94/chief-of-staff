#!/usr/bin/env python3
"""Search what is about to go public for private names, before a push to a public repo.

    private-guard.py [--home <dir>] [--text <file>]... <repo> <range>
    private-guard.py --help              this text

<range> is `<base>..<head>`, `<base>...<head>` or just `<base>` (the head is then HEAD). Run it
after committing and before pushing. It checks:
  - the lines the change adds and the paths it adds or changes (`git diff <base>...<head>`, what a
    pull request shows);
  - the message of every commit in `<base>..<head>`;
  - the branch name: <head> when it is not HEAD, and the branch checked out;
  - each --text file, e.g. a pull request's title and body written to files first.

What counts as private:
  - each line of the home's `private-guard.txt`: a name, matched anywhere and in any case (blank
    lines and lines starting with # are skipped);
  - the manager's initiative names (what its `initiatives/` folder holds), except the caller's own
    initiative, whose repo this is;
  - built in: private and tailnet IPv4 addresses, `*.ts.net` hosts, paths under `/home/<user>` or
    `/Users/<user>` (the made-up users ann, me, user and example are allowed), e-mail addresses
    (made-up ones under example.com/org/net, .example, .invalid, .test or .localhost, and noreply
    addresses, are allowed).

The home is --home, else $MANAGER_HOME, else the home this file was called through. It is meant to
be an initiative home, `<manager home>/initiatives/<name>/`, which is never shipped. Without a
`private-guard.txt` there the guard does not run.

Prints one line per hit, `<where> <check>`: `core/x.py:12 name`, `commit-1a2b3c4:3 email`,
`branch initiative`, `text-1:2 home-path` (line 2 of the first --text file), and never the matched
text, since the output may end up in a public log. A file whose path is itself private shows as
`file-<n>`, its place in `git diff --name-only`.

Exit 0: clean. 1: hits. 2: the guard could not run (no repo, bad range, no list, unreadable file).
"""

from __future__ import annotations

import argparse
import ipaddress
import os
import re
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import paths

LIST_FILE = "private-guard.txt"
CLEAN, HITS, ERROR = 0, 1, 2

PRIVATE_NETS = [ipaddress.ip_network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10")]
MADE_UP_USERS = {"ann", "me", "user", "example"}
MADE_UP_DOMAINS = {"example.com", "example.org", "example.net"}
MADE_UP_SUFFIXES = (".example", ".invalid", ".test", ".localhost", ".noreply.github.com")

IPV4 = re.compile(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d]|\.\d)")
TAILNET_HOST = re.compile(r"(?i)\b[a-z0-9-]+\.ts\.net\b")
HOME_PATH = re.compile(r"(?<![\w/])(?:/home|/Users)/([A-Za-z0-9._-]+)")
EMAIL = re.compile(r"([A-Za-z0-9._%+-]+)@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)")
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


class GuardError(Exception):
    """The guard could not run. Its message never holds a private name or a path."""


def _private_ip(match: re.Match[str]) -> bool:
    try:
        address = ipaddress.ip_address(match.group(0))
    except ValueError:
        return False
    return any(address in net for net in PRIVATE_NETS)


def _real_home(match: re.Match[str]) -> bool:
    return match.group(1).lower() not in MADE_UP_USERS


def _real_email(match: re.Match[str]) -> bool:
    local, domain = match.group(1).lower(), match.group(2).lower()
    made_up = domain in MADE_UP_DOMAINS or domain.endswith(MADE_UP_SUFFIXES)
    return not made_up and local != "noreply"


BUILT_IN: list[tuple[str, re.Pattern[str], Callable[[re.Match[str]], bool]]] = [
    ("private-ip", IPV4, _private_ip),
    ("tailnet-host", TAILNET_HOST, lambda _match: True),
    ("home-path", HOME_PATH, _real_home),
    ("email", EMAIL, _real_email),
]


class Matcher:
    """Which checks a piece of text fails: names from the list and the initiatives, then built-ins."""

    def __init__(self, names: Iterable[tuple[str, str]]) -> None:
        self.names = [(name.lower(), check) for name, check in names if name]

    def checks(self, text: str) -> list[str]:
        """The checks text fails, each once, in a fixed order."""
        found: list[str] = []
        lowered = text.lower()
        for name, check in self.names:
            if name in lowered and check not in found:
                found.append(check)
        for check, pattern, real in BUILT_IN:
            if check not in found and any(real(match) for match in pattern.finditer(text)):
                found.append(check)
        return found


def caller_home(explicit: str | None, env: Mapping[str, str]) -> Path:
    """--home, $MANAGER_HOME, then the home this file was called through."""
    try:
        return paths.home(explicit or None, called=__file__, env=env)
    except paths.NoHome as error:
        raise GuardError("no home found: pass --home or set MANAGER_HOME") from error


def load_names(home: Path) -> list[tuple[str, str]]:
    """The home's list, then the manager's initiative names other than the caller's own."""
    listed = home / LIST_FILE
    try:
        lines = listed.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError as error:
        raise GuardError(f"no {LIST_FILE} in the home: one private name per line") from error
    except (OSError, UnicodeError) as error:
        raise GuardError(f"cannot read {LIST_FILE} in the home") from error
    names = [(line.strip(), "name") for line in lines if line.strip() and not line.strip().startswith("#")]
    if (home / "initiatives").is_dir():
        manager, own = home, ""
    elif home.parent.name == "initiatives":
        manager, own = home.parent.parent, home.name
    else:
        return names
    try:
        entries = sorted(entry.name for entry in (manager / "initiatives").iterdir())
    except OSError as error:
        raise GuardError("cannot list the manager's initiatives") from error
    for entry in entries:
        name = entry.removesuffix(".md")
        if name and not name.startswith(".") and name not in ("README", own):
            names.append((name, "initiative"))
    return names


def git(repo: str, *args: str, ok: Sequence[int] = (0,)) -> tuple[int, str]:
    """Run git in repo with an argument list, never a shell. Output is decoded leniently."""
    command = ["git", "-C", repo, "-c", "core.quotePath=false", *args]
    try:
        run = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace", check=False)
    except OSError as error:
        raise GuardError("cannot run git") from error
    if run.returncode not in ok:
        raise GuardError(f"git {args[0]} failed")
    return run.returncode, run.stdout


def split_range(spec: str) -> tuple[str, str]:
    """(base, head) from `base..head`, `base...head` or `base`."""
    for separator in ("...", ".."):
        if separator in spec:
            base, head = spec.split(separator, 1)
            return base or "HEAD", head or "HEAD"
    return spec, "HEAD"


def check_range(repo: str, base: str, head: str) -> None:
    """Raise unless repo is a git repository and both ends name commits."""
    if git(repo, "rev-parse", "--git-dir", ok=(0, 128))[0] != 0:
        raise GuardError("not a git repository")
    for rev in (base, head):
        if rev.startswith("-") or git(repo, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}", ok=(0, 1, 128))[0]:
            raise GuardError("bad range: each end must name a commit")


def scan_diff(repo: str, base: str, head: str, matcher: Matcher) -> tuple[list[str], int, int]:
    """Hits in the added lines and changed paths, the number of files and the number of added lines."""
    spec = f"{base}...{head}"
    common = ["--no-color", "--no-ext-diff", "--no-textconv", "--no-renames", "--diff-filter=d"]
    names = git(repo, "diff", *common, "--name-only", "-z", spec, "--")[1].split("\0")
    files = [name for name in names if name]
    shown: dict[int, str] = {}
    hits: list[str] = []
    for index, path in enumerate(files, start=1):
        failed = matcher.checks(path)
        shown[index] = f"file-{index}" if failed else path
        hits.extend(f"file-{index} {check}" for check in failed)
    diff = git(repo, "diff", *common, "--unified=0", "--src-prefix=a/", "--dst-prefix=b/", spec, "--")[1]
    index, line_no, in_hunk, added = 0, 0, False, 0
    for line in diff.split("\n"):
        if line.startswith("diff --git "):
            index, in_hunk = index + 1, False
        elif hunk := HUNK.match(line):
            line_no, in_hunk = int(hunk.group(1)), True
        elif in_hunk and line.startswith("+"):
            added += 1
            where = shown.get(index, f"file-{index}")
            hits.extend(f"{where}:{line_no} {check}" for check in matcher.checks(line[1:]))
            line_no += 1
    return hits, len(files), added


def scan_commits(repo: str, base: str, head: str, matcher: Matcher) -> tuple[list[str], int]:
    """Hits in each commit message of base..head, and the number of commits."""
    log = git(repo, "log", "--no-color", "--format=%h%x00%B%x1e", f"{base}..{head}", "--")[1]
    hits: list[str] = []
    count = 0
    for raw in log.split("\x1e"):
        record = raw.lstrip("\n")
        if not record:
            continue
        count += 1
        short, _, message = record.partition("\0")
        for number, text in enumerate(message.split("\n"), start=1):
            hits.extend(f"commit-{short}:{number} {check}" for check in matcher.checks(text))
    return hits, count


def scan_branch(repo: str, head: str, matcher: Matcher) -> list[str]:
    """Hits in the range's head when it is not HEAD, and in the branch checked out."""
    branches = [head] if head != "HEAD" else []
    code, current = git(repo, "symbolic-ref", "--quiet", "--short", "HEAD", ok=(0, 1, 128))
    if code == 0 and current.strip():
        branches.append(current.strip())
    found: list[str] = []
    for branch in branches:
        found.extend(check for check in matcher.checks(branch) if check not in found)
    return [f"branch {check}" for check in found]


def scan_texts(texts: Sequence[str], matcher: Matcher) -> list[str]:
    """Hits in each --text file, numbered by its place on the command line."""
    hits: list[str] = []
    for index, path in enumerate(texts, start=1):
        try:
            content = Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError as error:
            raise GuardError(f"cannot read --text file {index}") from error
        for number, text in enumerate(content.split("\n"), start=1):
            hits.extend(f"text-{index}:{number} {check}" for check in matcher.checks(text))
    return hits


def main(argv: Sequence[str] | None = None, env: Mapping[str, str] = os.environ) -> int:
    """Run the checks; print the hits; return the exit code."""
    parser = argparse.ArgumentParser(
        prog="private-guard.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("repo")
    parser.add_argument("range")
    parser.add_argument("--home")
    parser.add_argument("--text", action="append", default=[])
    args = parser.parse_args(argv)
    try:
        matcher = Matcher(load_names(caller_home(args.home, env)))
        base, head = split_range(args.range)
        check_range(args.repo, base, head)
        diff_hits, files, added = scan_diff(args.repo, base, head, matcher)
        commit_hits, commits = scan_commits(args.repo, base, head, matcher)
        hits = diff_hits + commit_hits + scan_branch(args.repo, head, matcher) + scan_texts(args.text, matcher)
    except GuardError as error:
        print(f"private-guard: {error}", file=sys.stderr)
        return ERROR
    for hit in hits:
        print(hit)
    seen = f"{added} added lines in {files} files, {commits} commits, the branch, {len(args.text)} texts"
    if hits:
        print(f"{len(hits)} hits in {seen}: rewrite them with made-up names before pushing", file=sys.stderr)
        return HITS
    print(f"clean: {seen}")
    return CLEAN


if __name__ == "__main__":
    sys.exit(main())
