#!/usr/bin/env python3
"""Give an initiative its initiative manager: a second instance of this core, scoped to it.

    new-initiative-manager.py <initiative> --repo <its own folder> --owner "<name>"

Run it from the manager's home (found from this file's place, or $MANAGER_HOME). The initiative
manager's home is the initiative's folder, `initiatives/<initiative>/`, which already holds its
charter.md and state.md: an initiative without an initiative manager is the same folder without
the files below. The script only adds what is missing there; it never overwrites a file, and
refuses (changing nothing) when a manager.toml or .claude/settings.json there says something else.

    mission.md                 from core/templates/initiative-mission.md, filled
    manager.toml               [instance] kind = "initiative", scoped to it; [secrets] copied from
                               the manager's manager.toml when it has them
    journal.md                 its journal, from core/templates/journal.md
    inbox/, outbox/            the mailboxes (the format is in core/lib/instance.py)
    sources/PLAYBOOK.md        its signal playbook, from core/templates/PLAYBOOK.md
    .claude/settings.json      from core/templates/initiative-settings.json: agent
                               initiative-manager, MANAGER_HOME, the compaction hook
    .claude/agents/initiative-manager.md   a link to mission.md, the agent's definition
    .claude/skills/<skill>     a relative link to each core skill it needs (SKILLS below), in the
                               manager's .claude/skills
    core                       a relative link to the manager's core/

It runs in the initiative's own folder, not in its home, so that folder's CLAUDE.md, skills, agents,
MCP servers and permission rules load natively and nothing of the manager's is inherited:

    cd <its folder> && claude --add-dir <home> --settings <home>/.claude/settings.json

`--add-dir` loads the home's .claude/agents and .claude/skills (which is why its skills are linked
there), and `--settings` its agent, MANAGER_HOME and hook (checked with Claude Code 2.1). The
home's settings.json is not found by itself, because the session doesn't start there.

In the initiative's folder it makes the `.manager` link to the home when there is none (as the
install skill's section 3 does), and in a git repo adds `/.manager` to .git/info/exclude, so the
link stays out of the team's history.

The manager's sources find it by its manager.toml, so there is nothing to register. At the end the
script prints the paths it added (to commit by name), the [parts.manager] lines to add to the
initiative's initiative.toml (it never edits that file), and how to start it by hand.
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

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import claude_home
import flat_toml  # noqa: E402
import hub  # noqa: E402
import instance  # noqa: E402
import paths
import toml_lite  # noqa: E402

HOME = paths.home(called=__file__).resolve()

AGENT = "initiative-manager"
SKILLS = ("initiative-manager", "signals", "records", "open-agent", "command-for-owner", "ask-owner",
          "attention-answer", "feedback")
SECRET_KEYS = ("provider", "host", "project_dir", "env", "access", "login")
MAILBOXES = ("inbox", "outbox")
TASK = "Load the initiative-manager skill and follow its Starting part."


class Refused(Exception):
    pass


def fill(text: str, values: dict) -> str:
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", value)
    left = sorted(set(re.findall(r"\{\{[^}]*\}\}", text)))
    if left:
        raise Refused(f"unfilled placeholders {left}: the template has changed, update this script")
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


def scoped_toml(initiative: str, repo: Path) -> str:
    text = (HOME / "core" / "templates" / "manager.toml").read_text(encoding="utf-8")
    for key, value in (("kind", "initiative"), ("initiative", initiative), ("parent", str(HOME)),
                       ("repo", str(repo))):
        text = set_key(text, "instance", key, value)
    parent = HOME / "manager.toml"
    secrets = flat_toml.loads(parent.read_text(encoding="utf-8")).get("secrets") if parent.exists() else None
    if isinstance(secrets, dict) and str(secrets.get("provider", "")).strip():
        for key in SECRET_KEYS:
            text = set_key(text, "secrets", key, str(secrets.get(key, "") or ""))
    else:
        text = drop_section(text, "secrets")   # the manager has none recorded: neither has it
    return text


def settings(home: Path) -> str:
    data = json.loads((HOME / "core" / "templates" / "initiative-settings.json").read_text(encoding="utf-8"))
    values = {"home": str(home)}

    def walk(node):
        if isinstance(node, dict):
            return {k: walk(v) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v) for v in node]
        return fill(node, values) if isinstance(node, str) else node

    return json.dumps(walk(data), indent=2, ensure_ascii=False) + "\n"


def check(initiative: str, repo: Path, home: Path) -> None:
    """Refuse before anything is written."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", initiative):
        raise Refused(f"initiative {initiative!r}: use its folder name under initiatives/")
    if instance.load(HOME).kind != "manager":
        raise Refused(f"{HOME} is an initiative manager's home: run this from the manager's")
    if not home.is_dir():
        raise Refused(f"no {home}: put the initiative under the manager first")
    if not repo.is_dir():
        raise Refused(f"{repo} is not a folder")
    if (home / "manager.toml").exists():
        try:
            inst = instance.load(home)
        except ValueError as exc:
            raise Refused(f"{home}/manager.toml: {exc}") from None
        if (inst.kind, inst.initiative) != ("initiative", initiative):
            raise Refused(f"{home}/manager.toml is there and isn't {initiative}'s initiative manager's: "
                          "nothing changed")
    path = home / ".claude" / "settings.json"
    if path.exists():
        try:
            agent = json.loads(path.read_text(encoding="utf-8")).get("agent")
        except ValueError:
            agent = None
        if agent != AGENT:
            raise Refused(f"{path} is there and doesn't start the {AGENT} agent: nothing changed")
    missing = [s for s in SKILLS if not (HOME / ".claude" / "skills" / s / "SKILL.md").is_file()]
    if missing:
        raise Refused(f"{HOME}/.claude/skills has no {', '.join(missing)}: update the manager's core skills first")
    core = home / "core"
    if (core.exists() or core.is_symlink()) and core.resolve() != (HOME / "core").resolve():
        raise Refused(f"{core} is there and isn't a link to the manager's core: nothing changed")


def make(initiative: str, repo: Path, owner: str):
    """Scaffold missing files and keep existing records."""
    home = HOME / "initiatives" / initiative
    check(initiative, repo, home)
    templates = HOME / "core" / "templates"
    values = {"owner": owner, "initiative": initiative, "i": initiative, "home": str(home),
              "repo": str(repo), "parent": str(HOME), "today": datetime.date.today().isoformat()}
    mission = re.sub(r"(?s)\n<!--.*?-->\n", "", (templates / "initiative-mission.md").read_text(encoding="utf-8"))
    files = {
        "mission.md": lambda: fill(mission, values),
        "playbook.md": lambda: (templates / "playbook.md").read_text(encoding="utf-8"),
        "manager.toml": lambda: scoped_toml(initiative, repo),
        "journal.md": lambda: fill((templates / "journal.md").read_text(encoding="utf-8"), values),
        "sources/PLAYBOOK.md": lambda: fill((templates / "PLAYBOOK.md").read_text(encoding="utf-8"), values),
        ".claude/settings.json": lambda: settings(home),
    }
    links = {"core": Path(os.path.relpath(HOME / "core", home)),
             f".claude/agents/{AGENT}.md": Path("../../mission.md")}
    for name in SKILLS:
        links[f".claude/skills/{name}"] = Path(os.path.relpath(HOME / ".claude/skills" / name, home / ".claude/skills"))
    added, kept = [], []
    for box in (() if instance.message_mode(HOME) == "log" else MAILBOXES):
        folder = home / box
        if folder.is_dir() and any(folder.iterdir()):
            kept.append(box + "/")
            continue
        folder.mkdir(exist_ok=True)
        (folder / ".gitkeep").touch()
        added.append(f"{box}/.gitkeep")
    for rel, make_text in files.items():
        path = home / rel
        if path.exists():
            kept.append(rel)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(make_text(), encoding="utf-8")
        added.append(rel)
    for rel, target in links.items():
        path = home / rel
        if path.exists() or path.is_symlink():
            kept.append(rel)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(target, path)
        added.append(rel)
    loaded = instance.load(home)                   # what is there now reads back as this one
    if (loaded.kind, loaded.initiative, loaded.parent) != ("initiative", initiative, HOME):
        raise Refused(f"{home}/manager.toml doesn't read back as {initiative}'s: check it")
    prefix = f"initiatives/{initiative}/"
    return home, [prefix + p for p in added], [prefix + p for p in kept]


def trust_home(home: Path) -> list[str]:
    """Record Claude Code's trust in the home (it starts with --add-dir there); its line."""
    try:
        added = claude_home.trust([home], os.environ)
    except OSError as exc:
        return [f"note: Claude Code's trust in {home} not recorded ({exc}): `cos trust` does it later"]
    return [f"trusted {home} in Claude Code (it starts with --add-dir there, and asks nobody)"] if added else []


def linked(repo: Path, home: Path) -> list[str]:
    """link_repo's lines, or the note to make the link by hand."""
    try:
        return list(link_repo(repo, home))
    except OSError as exc:
        return [f"note: {repo}/.manager: {exc} (the install skill's section 3 makes it by hand)"]


def link_repo(repo: Path, home: Path) -> list:
    """The repo's `.manager` link to the home, and its line in .git/info/exclude, when absent;
    what was done (or found in the way), one line each."""
    done = []
    link = repo / ".manager"
    if not (link.exists() or link.is_symlink()):
        os.symlink(home, link)
        done.append(f"linked {link} -> {home}")
    elif link.resolve() != home.resolve():
        done.append(f"note: {link} is there and isn't a link to {home}; left it alone")
    r = subprocess.run(["git", "-C", str(repo), "rev-parse", "--git-common-dir", "--show-prefix"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return done                                      # not a git repo: no history to keep it out of
    common, prefix = (r.stdout.split("\n") + ["", ""])[:2]
    line = f"/{prefix}.manager"                          # /.manager at the repo's root, as install writes it
    exclude = (repo / common).resolve() / "info" / "exclude"
    text = exclude.read_text(encoding="utf-8") if exclude.is_file() else ""
    if line not in text.splitlines():
        exclude.parent.mkdir(parents=True, exist_ok=True)
        with exclude.open("a", encoding="utf-8") as fh:
            fh.write(("\n" if text and not text.endswith("\n") else "") + line + "\n")
        done.append(f"added {line} to {exclude}")
    return done


def manager_part(home: Path, initiative: str, repo: Path) -> list:
    """Where the `manager` part goes, one line each; empty when initiative.toml has one."""
    path = home / "initiative.toml"
    if not path.is_file():
        return [f"There is no initiative.toml yet: python3 {HOME}/core/bin/cos.py new {initiative} "
                f"--folder {repo}", "then add these lines at its end:"]
    try:
        parts = toml_lite.loads(path.read_text(encoding="utf-8")).get("parts", {})
    except ValueError as exc:
        return [f"{path}: {exc}.", "Once it reads, add these lines at its end:"]
    if isinstance(parts, dict) and "manager" in parts:
        return []
    return [f"Add these lines at the end of {path}:"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("initiative", help="its folder name under the manager's initiatives/")
    ap.add_argument("--repo", required=True, help="the initiative's own folder")
    ap.add_argument("--owner", required=True, help="the owner's name, as the manager's mission has it")
    args = ap.parse_args(argv)
    repo = Path(os.path.expanduser(args.repo)).resolve()
    try:
        home, added, kept = make(args.initiative, repo, args.owner)
    except Refused as exc:
        print(f"new-initiative-manager: {exc}", file=sys.stderr)
        return 1
    print(f"new-initiative-manager: {home} is {args.initiative}'s initiative manager's home.")
    print(f"  added: {', '.join(added) or 'nothing (all there already)'}")
    if kept:
        print(f"  kept as they were: {', '.join(kept)}")
    for line in [*trust_home(home), *linked(repo, home)]:
        print(f"  {line}")
    print("Left for the manager:")
    step = 1
    if added:
        paths = " ".join(added)
        print(f"  {step}. Commit them by name: git -C {HOME} add -- {paths}")
        print(f"     git -C {HOME} commit -m '{args.initiative}: initiative manager' -- {paths}")
        step += 1
    where = manager_part(home, args.initiative, repo)
    if where:
        print(f"  {step}. Give initiative.toml its manager part, so `cos run {args.initiative} manager` starts it as")
        print(f"     the first tab of {args.initiative}'s space, with --add-dir, --settings and the hub.")
        for line in where:
            print(f"     {line}")
        print("")
        print("     [parts.manager]")
        print('     launcher = "claude"     # or the initiative\'s own launcher')
        print(f'     task = "{TASK}"')
        print("     # resume = false        # if the launcher refuses --resume (cos restart then starts it afresh)")
        print("")
        print(f"     Then: python3 {HOME}/core/bin/cos.py check {args.initiative}")
        step += 1
    start = {"name": args.initiative, "folder": str(repo), "tab": "initiative manager",
             "argv": ["claude", "--add-dir", str(home), "--settings", str(home / ".claude" / "settings.json"),
                      *hub.claude_args(home)],
             "task": TASK}
    print(f"  {step}. Without cos, start it as the first tab of {args.initiative}'s space (the open-agent")
    print("     skill's space.new) with this command:")
    print(f"     {json.dumps(start, ensure_ascii=False)}")
    print("     It starts with the hub (core/lib/hub.py), whose channel asks once to go on: pass it with")
    print(f"     python3 {HOME}/core/lib/hub.py confirm <its terminal>.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
