#!/usr/bin/env python3
"""Make an initiative PM's home: a second instance of this core, scoped to one initiative.

    new-pm.py <initiative> --repo <its own folder> --home <the PM's home> --owner "<name>"

Run it from the manager's home (it is found from this file's place, or $MANAGER_HOME), for an
initiative that has its notes in initiatives/<initiative>/. It writes only inside the new home,
which must not exist yet (or be empty) and must sit outside both the manager's home and the
initiative's folder (Claude Code would read their settings instead):

    mission.md                 from core/templates/pm-mission.md, filled
    .claude/agents/pm.md       a link to mission.md: `claude` started in the home is the PM
    .claude/settings.json      from core/templates/pm-settings.json: agent pm, MANAGER_HOME, and
                               the folder and the initiative's notes as working folders
    .claude/skills/<skill>     links to the manager's core skills the PM uses (PM_SKILLS)
    manager.toml               [instance] kind = "pm", scoped to the initiative; [secrets] copied
                               from the manager's manager.toml when it has them
    journal.md, TODO.md        the records, from core/templates/
    sources/PLAYBOOK.md        the signal playbook, from core/templates/
    inbox/, outbox/            the mailboxes (the format is in core/lib/instance.py)
    archive/, overrides/       earlier days; the PM's own rules for the linked core skills
    core                       a link to the manager's core/
    .gitignore                 and a git repo with a first commit, unless the home is in one already

The PM is started with `claude --add-dir <its folder>` in its home: an added folder's
.claude/skills and .claude/agents load (checked with Claude Code 2.1), which
`permissions.additionalDirectories` in settings.json alone does not do. At the end it prints what
is left for the manager: the [pms] line for its manager.toml, and how to start the PM.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import subprocess
import sys
from pathlib import Path

HOME = Path(os.environ.get("MANAGER_HOME") or Path(__file__).resolve().parents[2]).resolve()
sys.path.insert(0, str(HOME / "core" / "lib"))

import flat_toml  # noqa: E402
import instance  # noqa: E402

PM_SKILLS = ("signals", "records", "open-agent", "command-for-owner", "ask-owner")
SECRET_KEYS = ("provider", "host", "project_dir", "env", "access", "login")
FOLDERS = ("inbox", "outbox", "archive/journal", "archive/todos", "overrides", "sources",
           ".claude/agents", ".claude/skills")
KEEP = ("inbox", "outbox", "archive/journal", "archive/todos", "overrides")   # get a .gitkeep
GITIGNORE = "# The signal watch's state and log\n.signals/\n# Per-machine Claude Code settings\n.claude/settings.local.json\n"


class Refused(Exception):
    pass


def fill(text: str, values: dict) -> str:
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", value)
    left = sorted(set(re.findall(r"\{\{[^}]*\}\}", text)))
    if left:
        raise Refused(f"unfilled placeholders {left}: the template has changed, update new-pm.py")
    return text


def set_key(text: str, section: str, key: str, value) -> str:
    """`key = value` set in place inside [section], comments kept."""
    lines = text.splitlines(keepends=True)
    current = ""
    for i, line in enumerate(lines):
        m = re.match(r"\s*\[\s*([A-Za-z0-9_-]+)\s*\]", line)
        if m:
            current = m.group(1)
        elif current == section and re.match(rf"\s*{re.escape(key)}\s*=", line):
            lines[i] = flat_toml.dumps({key: value})
            return "".join(lines)
    raise Refused(f"core/templates/manager.toml has no {key} in [{section}]")


def drop_section(text: str, section: str) -> str:
    """[section] and everything up to the next header (or the end) left out."""
    return re.sub(rf"(?ms)^\[{re.escape(section)}\]\n.*?(?=^\[|\Z)", "", text).rstrip("\n") + "\n"


def pm_toml(initiative: str, repo: Path) -> str:
    text = (HOME / "core" / "templates" / "manager.toml").read_text(encoding="utf-8")
    for key, value in (("kind", "pm"), ("initiative", initiative), ("parent", str(HOME)),
                       ("repo", str(repo))):
        text = set_key(text, "instance", key, value)
    parent = HOME / "manager.toml"
    secrets = flat_toml.loads(parent.read_text(encoding="utf-8")).get("secrets") if parent.exists() else None
    if isinstance(secrets, dict) and str(secrets.get("provider", "")).strip():
        for key in SECRET_KEYS:
            text = set_key(text, "secrets", key, str(secrets.get(key, "") or ""))
    else:
        text = drop_section(text, "secrets")   # the manager has none recorded: neither has the PM
    return text


def pm_settings(home: Path, repo: Path, notes: Path) -> str:
    data = json.loads((HOME / "core" / "templates" / "pm-settings.json").read_text(encoding="utf-8"))
    values = {"home": str(home), "repo": str(repo), "notes": str(notes)}

    def walk(node):
        if isinstance(node, dict):
            return {k: walk(v) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v) for v in node]
        return fill(node, values) if isinstance(node, str) else node

    return json.dumps(walk(data), indent=2, ensure_ascii=False) + "\n"


def inside(path: Path, folder: Path) -> bool:
    return path == folder or folder in path.parents


def check(initiative: str, repo: Path, home: Path) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", initiative):
        raise Refused(f"initiative {initiative!r}: use its folder name under initiatives/ (letters, digits, - and _)")
    if instance.load(HOME).kind != "manager":
        raise Refused(f"{HOME} is a PM's home: run this from the manager's")
    notes = HOME / "initiatives" / initiative
    if not notes.is_dir():
        raise Refused(f"no {notes}: put the initiative under the manager first")
    if not repo.is_dir():
        raise Refused(f"{repo} is not a folder")
    if home.exists() and (not home.is_dir() or any(home.iterdir())):
        raise Refused(f"{home} already exists and isn't empty: nothing changed")
    for name, folder in (("the manager's home", HOME), ("the initiative's folder", repo)):
        if inside(home, folder):
            raise Refused(f"{home} is inside {name} ({folder}): pick a home outside it")
    for skill in PM_SKILLS:
        if not (HOME / ".claude" / "skills" / skill / "SKILL.md").exists():
            raise Refused(f"the manager has no {skill} skill in .claude/skills/")
    return notes


def make(initiative: str, repo: Path, home: Path, owner: str) -> list:
    """The PM's home, made; the paths written (relative to it)."""
    notes = check(initiative, repo, home)
    templates = HOME / "core" / "templates"
    today = datetime.date.today().isoformat()
    values = {"owner": owner, "initiative": initiative, "Initiative": initiative, "i": initiative,
              "home": str(home), "repo": str(repo), "parent": str(HOME), "notes": str(notes),
              "today": today}
    mission = re.sub(r"(?s)\n<!--.*?-->\n", "", (templates / "pm-mission.md").read_text(encoding="utf-8"))
    files = {
        "mission.md": fill(mission, values),
        "manager.toml": pm_toml(initiative, repo),
        ".claude/settings.json": pm_settings(home, repo, notes),
        "journal.md": fill((templates / "journal.md").read_text(encoding="utf-8"), values),
        "TODO.md": fill((templates / "TODO.md").read_text(encoding="utf-8"), values),
        "sources/PLAYBOOK.md": fill((templates / "PLAYBOOK.md").read_text(encoding="utf-8"), values),
        ".gitignore": GITIGNORE,
    }
    links = {"core": HOME / "core", ".claude/agents/pm.md": Path("../../mission.md")}
    links.update({f".claude/skills/{s}": HOME / ".claude" / "skills" / s for s in PM_SKILLS})

    for folder in FOLDERS:
        (home / folder).mkdir(parents=True, exist_ok=True)
    for folder in KEEP:
        (home / folder / ".gitkeep").touch()
    for rel, text in files.items():
        (home / rel).write_text(text, encoding="utf-8")
    for rel, target in links.items():
        os.symlink(target, home / rel)
    loaded = instance.load(home)                   # what was written reads back as this PM
    if (loaded.kind, loaded.initiative, loaded.parent, loaded.repo) != ("pm", initiative, HOME, repo):
        raise Refused(f"{home}/manager.toml doesn't read back as the {initiative} PM: check it")
    return sorted(files) + sorted(links) + [f"{f}/.gitkeep" for f in KEEP]


def commit(home: Path, paths: list, initiative: str) -> str:
    inside_repo = subprocess.run(["git", "-C", str(home), "rev-parse", "--is-inside-work-tree"],
                                 capture_output=True, text=True)
    if inside_repo.returncode == 0:
        return f"{home} is inside a git repo already: commit its files there, by explicit path"
    git = ["git", "-C", str(home)]
    subprocess.run(git + ["init", "-q"], check=True)
    subprocess.run(git + ["add", "--", *paths], check=True)
    r = subprocess.run(git + ["commit", "-q", "-m", f"pm: {initiative}'s home (core/bin/new-pm.py)"],
                       capture_output=True, text=True)
    return "a git repo, first commit made" if r.returncode == 0 else \
        f"a git repo; the first commit failed ({r.stderr.strip()[:200]}): commit by hand"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("initiative", help="its folder name under the manager's initiatives/")
    ap.add_argument("--repo", required=True, help="the initiative's own folder")
    ap.add_argument("--home", required=True, help="the PM's new home folder")
    ap.add_argument("--owner", required=True, help="the owner's name, as the manager's mission has it")
    args = ap.parse_args(argv)
    repo = Path(os.path.expanduser(args.repo)).resolve()
    home = Path(os.path.expanduser(args.home)).resolve()
    try:
        paths = make(args.initiative, repo, home, args.owner)
    except Refused as exc:
        print(f"new-pm: {exc}", file=sys.stderr)
        return 1
    git = commit(home, paths, args.initiative)
    start = {"folder": str(home), "argv": ["claude", "--add-dir", str(repo)],
             "task": "Follow the Starting part of your mission."}
    print(f"new-pm: made {home}, the {args.initiative} PM's home ({git}).")
    if not (repo / ".manager").exists():
        print(f"new-pm: {repo}/.manager doesn't link to {HOME}/initiatives/{args.initiative}: "
              "the install skill's section 3 makes it")
    print("Left for the manager:")
    print(f"  1. In {HOME}/manager.toml, under [pms] (add the section if it has none):")
    print(f'       {args.initiative} = "{home}"')
    print(f"     so pm_reports reads its outbox/ and pm_watchdog watches it.")
    print(f"  2. Start it as tab 1 of {args.initiative}'s space (the open-agent skill's tab.new, with):")
    print(f"       {json.dumps(start)}")
    print("     The first start there stops at Claude Code's \"trust this folder?\": the owner's call.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
