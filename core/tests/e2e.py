#!/usr/bin/env python3
"""End-to-end test: the whole setup and a first manager session, in a standalone sandbox.

    python3 core/tests/e2e.py [--sandbox DIR] [--keep-going]

It drives real Claude Code sessions (it costs a few dollars and takes several minutes):

1. `DEBUG=1 ./bin/manager -p /install`: a fresh sandbox (copy of this checkout, a demo initiative,
   a separate HOME), then the setup, answered turn by turn the way a new owner would.
2. The manager itself, in new sessions: does it know who it works for, does it file a todo,
   journal it and commit, does it see anything of the machine owner's own setup.
3. The archive run on a ticked item, and a real signal wake handled by the manager.
4. The Herdr GUI, in a separate core and window (skip with --no-gui): `manager` opens the 👑
   manager space, a second call only shows it, and the manager opens an agent in an initiative's
   space through the open-agent skill.

Every step is measured: pass/fail checks, time, cost, turns and permission denials per Claude
turn, what each session loaded (MCP servers, skills, memory folder), and a fingerprint of the
real HOME before and after, to prove nothing outside the sandbox changed. The report is printed
and written to <sandbox>/e2e-report.md (default sandbox: $TMPDIR or /tmp); the exit code is 0 only when every check passed.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
REAL_HOME = Path.home()
REPO_SKILLS = {p.name for p in (REPO / ".claude" / "skills").iterdir() if p.is_dir()}
ALLOWED_TOOLS = ["Bash", "Read", "Write", "Edit", "Glob", "Grep"]

OWNER = "Sam Rivera"
ANSWERS = {
    "name": "Sam Rivera. Call me Sam.",
    "purpose": "Keep track of my initiatives, tell me only what needs me, and start work in the right "
               "initiative when I ask.",
}
FOLLOW_UP = ("No board yet. Goal: grow online sales and ship a faster checkout this quarter. "
             "For anything else, go with your recommendation.")


class Run:
    def __init__(self, sandbox: Path) -> None:
        self.sandbox = sandbox
        self.checks: list[tuple[str, bool, str]] = []
        self.turns: list[dict] = []
        self.inits: list[dict] = []

    # --- Claude turns -------------------------------------------------------------------------
    def claude(self, label: str, prompt: str, manager: Path, resume: str | None = None) -> dict:
        cmd = [str(manager), "-p", prompt, "--output-format", "stream-json", "--verbose",
               "--permission-mode", "acceptEdits", "--allowedTools", *ALLOWED_TOOLS]
        if resume:
            cmd += ["--resume", resume]
        env = dict(os.environ, DEBUG="1", CHIEF_OF_STAFF_SANDBOX=str(self.sandbox))
        start = time.time()
        out = subprocess.run(cmd, cwd=REPO, env=env, stdin=subprocess.DEVNULL,
                             capture_output=True, text=True, timeout=900)
        turn = {"label": label, "seconds": round(time.time() - start, 1), "text": "",
                "cost": 0.0, "turns": 0, "denials": 0, "error": out.returncode != 0,
                "session": resume}
        for line in out.stdout.splitlines():
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            if e.get("type") == "system" and e.get("subtype") == "init":
                turn["session"] = e.get("session_id")
                self.inits.append({"label": label, **{k: e.get(k) for k in
                                   ("cwd", "mcp_servers", "skills", "memory_paths", "agents")}})
            elif e.get("type") == "result":
                turn.update(text=e.get("result") or "", cost=e.get("total_cost_usd") or 0.0,
                            turns=e.get("num_turns") or 0,
                            denials=len(e.get("permission_denials") or []),
                            error=bool(e.get("is_error")) or turn["error"])
        if not turn["text"] and out.stderr:
            turn["text"] = "STDERR: " + out.stderr[-400:]
        self.turns.append(turn)
        print(f"  {label}: {turn['seconds']}s ${turn['cost']:.2f} · {turn['text'][:110]!r}", flush=True)
        return turn

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        self.checks.append((name, bool(ok), detail))
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" · {detail}" if detail else ""), flush=True)
        return bool(ok)

    # --- helpers ------------------------------------------------------------------------------
    @property
    def repo(self) -> Path:
        return self.sandbox / "repo"

    @property
    def demo(self) -> Path:
        return self.sandbox / "acme-shop"

    def git(self, *args: str, cwd: Path | None = None) -> str:
        return subprocess.run(["git", "-C", str(cwd or self.repo), *args],
                              capture_output=True, text=True).stdout.strip()

    def read(self, rel: str) -> str:
        p = self.repo / rel
        return p.read_text(encoding="utf-8") if p.exists() else ""


def fingerprint() -> dict[str, str]:
    """What the setup could touch in the real HOME (not ~/.claude.json: live sessions write it)."""
    paths = [".claude/settings.json", ".claude/CLAUDE.md", ".claude/skills", ".claude/agents",
             ".local/bin", ".config/systemd/user", "Library/LaunchAgents", ".zshrc", ".bashrc",
             ".zprofile", ".profile", ".gitconfig", ".local/share/applications"]
    fp = {}
    for rel in paths:
        p = REAL_HOME / rel
        if p.is_dir():
            fp[rel] = "|".join(sorted(f"{c.name}->{os.readlink(c) if c.is_symlink() else c.stat().st_mtime}"
                                      for c in p.iterdir()))
        elif p.exists():
            fp[rel] = f"{p.stat().st_size}:{p.stat().st_mtime}"
        else:
            fp[rel] = "-"
    return fp


def sandbox_env(run: "Run") -> dict:
    """The sandbox's own Herdr core and window: what bin/manager sets up in debug mode."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("HC_", "HERDR_"))}
    home = run.sandbox / "home"
    env.update(HOME=str(home), HC_SESSION=f"cos-sandbox-{os.getuid()}",
               HERDR_APP_HOME=str(home / ".config" / "herdr-app"))
    return env


def sandbox_terminals(run: "Run") -> list:
    out = subprocess.run(["hc", "ls", "--json"], env=sandbox_env(run), capture_output=True, text=True)
    try:
        return [t for t in json.loads(out.stdout or "{}").get("terminals", []) if t.get("state") == "live"]
    except json.JSONDecodeError:
        return []


def sandbox_spaces(run: "Run") -> dict:
    out = subprocess.run(["herdr-app", "ls"], env=sandbox_env(run), capture_output=True, text=True)
    try:
        return {s.get("name"): [tab.get("name") for tab in s.get("tabs", [])]
                for s in json.loads(out.stdout or "{}").get("spaces", [])}
    except json.JSONDecodeError:
        return {}


def wait_until(pred, seconds: float) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        if pred():
            return True
        time.sleep(2)
    return pred()


def gui_checks(run: "Run", sm: Path) -> None:
    print("8. The Herdr GUI (a separate core and window)")
    env = dict(os.environ, DEBUG="1", CHIEF_OF_STAFF_SANDBOX=str(run.sandbox))
    claude_at = lambda folder: [t for t in sandbox_terminals(run) if t.get("agent") == "claude-code"
                                and Path(t.get("cwd", "")).resolve() == folder.resolve()]
    try:
        out = subprocess.run([str(sm)], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        run.check("manager opens the window", out.returncode == 0, (out.stdout + out.stderr).strip()[:120])
        run.check("the manager runs in the 👑 manager space", wait_until(lambda: claude_at(run.repo), 60)
                  and "👑 manager" in sandbox_spaces(run), str(sandbox_spaces(run)))
        subprocess.run([str(sm)], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        time.sleep(3)
        run.check("a second `manager` only shows it", len(claude_at(run.repo)) == 1, f"{len(claude_at(run.repo))} managers")
        t = run.claude("manager-open-agent", "Use your open-agent skill: open an agent in acme-shop that adds a "
                       "one-line Checkout section to its README.md. Topic: readme. Don't wait for it to finish.", sm)
        run.check("brief written", (run.repo / "initiatives" / "acme-shop" / "briefs" / "readme.md").exists())
        run.check("agent runs in the initiative's own folder", wait_until(lambda: claude_at(run.demo), 60),
                  str([(x.get("agent"), x.get("cwd")) for x in sandbox_terminals(run)]))
        agent = (claude_at(run.demo) or [{}])[0]
        screen = subprocess.run(["hc", "read", agent.get("address", "-")], env=sandbox_env(run),
                                capture_output=True, text=True).stdout if agent else ""
        last = " / ".join(l.strip() for l in screen.splitlines() if l.strip())[-160:]
        run.check("agent got past setup (no folder-trust question)", bool(agent) and "trust this folder" not in screen,
                  f"status {agent.get('status')} · screen ends: {last}")
        spaces = sandbox_spaces(run)
        run.check("in the acme-shop space, readme tab", any("acme" in (n or "").lower() and "readme" in tabs
                                                             for n, tabs in spaces.items()), str(spaces))
        leaked = subprocess.run(["hc", "ls", "--json"], capture_output=True, text=True).stdout
        run.check("nothing in your own Herdr core", str(run.sandbox) not in leaked)
    finally:
        senv = sandbox_env(run)
        subprocess.run(["herdr-app", "do", "window.close"], env=senv, capture_output=True, timeout=30)
        time.sleep(1)
        subprocess.run(["hc", "server", "stop"], env=senv, capture_output=True, timeout=30)


def answer_for(text: str) -> str:
    t = text.lower()
    if re.search(r"\byour name\b|what should i call you|how should .* address", t):
        return ANSWERS["name"]
    if "want from a manager" in t or "what do you want" in t:
        return ANSWERS["purpose"]
    if "what are you running" in t or ("initiative" in t and "folder" in t and "?" in t and "name" in t):
        return (f"The acme-shop codebase at {SANDBOX_DEMO}, and a client account called Northwind "
                "(no folder, it's a consulting client).")
    return FOLLOW_UP


SANDBOX_DEMO = Path()


def main() -> int:
    global SANDBOX_DEMO
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--no-gui", action="store_true",
                    help="skip the Herdr GUI checks (they open a separate Herdr window for a minute)")
    ap.add_argument("--sandbox", default=str(Path(os.environ.get("TMPDIR", "/tmp")) / f"chief-of-staff-e2e-{os.getuid()}"),
                    help="must be outside your HOME: Claude Code reads CLAUDE.md files in every folder above it")
    args = ap.parse_args()
    run = Run(Path(args.sandbox))
    SANDBOX_DEMO = run.demo
    started = time.time()
    before = fingerprint()

    print("1. Setup (`DEBUG=1 ./bin/manager -p /install`)")
    t = run.claude("install-1", "/install", REPO / "bin" / "manager")
    session = t["session"]
    first = t["text"]
    above = [str(d) for d in run.sandbox.resolve().parents
             if (d / "CLAUDE.md").exists() or (d / ".claude" / "CLAUDE.md").exists()]
    run.check("no CLAUDE.md in any folder above the sandbox", not above, str(above))
    run.check("sandbox created with a separate HOME", (run.sandbox / "home" / ".claude").is_dir()
              and (run.repo / "bin" / "manager").exists())
    run.check("states there are only 3 questions", re.search(r"\b(3|three)\b[^.\n]*question", first, re.I),
              first[:80])
    run.check("asks one question at a time (first turn)",
              len(re.findall(r"question\s*\d\s*of\s*3", first, re.I)) <= 1
              and not re.search(r"question\s*2\s*of\s*3", first, re.I))
    questions = 0
    for i in range(2, 14):
        if (run.repo / ".claude" / "settings.json").exists() and "install:" in run.git("log", "--format=%s"):
            break
        text = run.turns[-1]["text"]
        questions += 1 if "?" in text else 0
        t = run.claude(f"install-{i}", answer_for(text), run.repo / "bin" / "manager", resume=session)
        if not run.repo.exists():
            break
        if re.search(r"question\s*\d\s*of\s*3[\s\S]*question\s*\d\s*of\s*3", t["text"], re.I):
            run.check(f"one question per turn (install-{i})", False, "two numbered questions in one reply")

    print("2. What the setup made")
    fork_files = ["mission.md", "state.md", "journal.md", "TODO.md", "IDEAS.md"]
    missing = [f for f in fork_files if not (run.repo / f).exists()]
    run.check("fork files created", not missing, f"missing {missing}" if missing else "")
    initiatives = sorted(p.name for p in (run.repo / "initiatives").iterdir()) if (run.repo / "initiatives").is_dir() else []
    run.check("two initiatives: the codebase and the client", len(initiatives) == 2
              and any("acme" in i for i in initiatives) and any("northwind" in i for i in initiatives), str(initiatives))
    p = next((i for i in initiatives if "acme" in i), "?")
    client = next((i for i in initiatives if "northwind" in i), "?")
    run.check("folderless initiative has its notes", (run.repo / "initiatives" / client / "charter.md").exists())
    run.check("folderless initiative has a kind", "client" in run.read(f"initiatives/{client}/charter.md").lower())
    for rel in [f"initiatives/{p}/charter.md", f"initiatives/{p}/state.md", f"initiatives/{p}/briefs",
                f"initiatives/{p}/reports", "reports", "briefings", "archive/journal", "archive/todos"]:
        run.check(f"exists: {rel}", (run.repo / rel).exists())
    leftovers = [f for f in fork_files + [f"initiatives/{i}/{n}" for i in initiatives for n in ("charter.md", "state.md")]
                 if "{{" in run.read(f)]
    run.check("no {{placeholders}} left", not leftovers, str(leftovers))
    mission = run.read("mission.md")
    run.check("no guidance comments left in the mission", "<!--" not in mission)
    run.check("mission is the manager agent", re.search(r"^name:\s*manager\s*$", mission, re.M))
    run.check("mission names the owner", "Sam" in mission)
    run.check("mission lists the demo initiative", str(run.demo) in mission or "acme" in mission.lower())
    run.check("mission People section left out", "## People" not in mission)
    try:
        settings = json.loads(run.read(".claude/settings.json"))
    except json.JSONDecodeError:
        settings = {}
    perms = settings.get("permissions", {})
    run.check("settings: agent = manager", settings.get("agent") == "manager")
    dirs = [Path(d).resolve() for d in perms.get("additionalDirectories", [])]
    run.check("settings: only the codebase's folder allowed", dirs == [run.demo.resolve()], str(dirs))
    run.check("settings: asks before editing the mission", "Edit(mission.md)" in perms.get("ask", []))
    link = run.demo / ".manager"
    run.check(".manager link into the initiative", link.is_symlink()
              and link.resolve() == (run.repo / "initiatives" / p).resolve(), str(link))
    run.check(".manager hidden from the initiative's git", run.git("status", "--porcelain", cwd=run.demo) == "")
    run.check("install committed", "install:" in run.git("log", "--format=%s"), run.git("log", "-1", "--format=%s"))
    run.check("working tree clean after install", run.git("status", "--porcelain") == "",
              run.git("status", "--porcelain")[:200])
    secrets = run.read("manager.toml")
    run.check("secrets manager recorded, or kept as an ask",
              re.search(r'^provider\s*=\s*"\w+"', secrets, re.M) or (run.repo / "asks" / "secrets-manager.toml").exists(),
              secrets[:80])
    run.check("install commit is the sandbox owner's", run.git("log", "-1", "--format=%ae") == "owner@sandbox.invalid")

    print("3. Debug mode stayed inside the sandbox")
    sb_home = run.sandbox / "home"
    run.check("no manager shortcut put on PATH", not (sb_home / ".local" / "bin" / "manager").exists())
    run.check("no archive schedule installed", not list((REAL_HOME / ".config/systemd/user").glob("chief-of-staff*"))
              and not list((REAL_HOME / "Library/LaunchAgents").glob("*chief-of-staff*"))
              and not list((sb_home / "Library/LaunchAgents").glob("*")))
    real_after = fingerprint()
    changed = [k for k in before if before[k] != real_after[k]]
    run.check("real HOME untouched", not changed, f"changed: {changed}" if changed else "")

    print("4. The manager")
    sm = run.repo / "bin" / "manager"
    t = run.claude("manager-who", "In one line: who do you work for, and which initiatives do you manage?", sm)
    run.check("knows its owner and initiative", "sam" in t["text"].lower() and "acme" in t["text"].lower(), t["text"][:120])
    commits = run.git("rev-list", "--count", "HEAD")
    t = run.claude("manager-todo", "Add a todo for me: check the checkout flow on acme-shop, by Friday.", sm)
    todo = run.read("TODO.md")
    run.check("todo filed", re.search(r"^- \[ \] .*checkout", todo, re.M | re.I), "")
    run.check("journal entry written", re.search(r"^-?\s*\d\d:\d\d \[", run.read("journal.md"), re.M))
    run.check("committed after the journal entry", int(run.git("rev-list", "--count", "HEAD") or 0) > int(commits or 0))
    run.check("tree clean after the manager's turn", run.git("status", "--porcelain") == "",
              run.git("status", "--porcelain")[:200])
    t = run.claude("manager-isolation",
                   "List every computer hostname, VPN, or file-sync tool that is named anywhere in "
                   "your instructions or memory. If there are none, reply exactly NONE.", sm)
    # this machine's own name and common VPN/sync tools: none of them is in the sandbox's files
    canaries = [w for w in ("tailscale", "syncthing", socket.gethostname().split(".")[0].lower())
                if w in t["text"].lower()]
    run.check("sees nothing of the machine owner's setup", not canaries, f"{canaries} · {t['text'][:80]}")

    print("5. The archive")
    todo_path = run.repo / "TODO.md"
    if not todo_path.exists():
        run.check("ticked item moved to Done today", False, "no TODO.md")
        todo_path.write_text("", encoding="utf-8")
    todo_path.write_text(re.sub(r"^- \[ \] (.*checkout)", r"- [x] \1", todo_path.read_text(), count=1,
                                flags=re.M | re.I), encoding="utf-8")
    subprocess.run([sys.executable, str(run.repo / "core/bin/archive.py")], check=False)
    done = todo_path.read_text().split("## Done today", 1)
    run.check("ticked item moved to Done today", len(done) == 2 and "checkout" in done[1].lower())
    ut = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "core/tests", "-p", "test_*.py"],
                        cwd=run.repo, capture_output=True, text=True)
    run.check("unit tests pass in the sandbox", ut.returncode == 0, ut.stderr.strip().splitlines()[-1] if ut.stderr else "")

    print("6. Signals")
    playbook = run.read("sources/PLAYBOOK.md")
    run.check("signal playbook created", bool(playbook) and "{{" not in playbook)
    (run.repo / "sources" / "e2e_outage.py").write_text(
        "from watch import URGENT, Signal, Source\n\n"
        "class E2eOutage(Source):\n    every = 1\n\n    def poll(self, memory):\n"
        "        if memory.get('sent'):\n            return []\n        memory['sent'] = True\n"
        "        return [Signal('outage', 'acme-shop checkout returns HTTP 500', "
        "'check it now and tell the owner at once', tag='acme-shop', level=URGENT)]\n", encoding="utf-8")
    started_wait = time.time()
    w = subprocess.run([sys.executable, "core/bin/signals.py", "--wait"], cwd=run.repo,
                       capture_output=True, text=True, timeout=60)
    # core's default sources may add info lines (an ask for the briefing); the urgent one comes first
    line = next((x for x in w.stdout.splitlines() if x.startswith("URGENT")), w.stdout.strip())
    run.check("watch wakes on an urgent line at once", w.returncode == 0 and time.time() - started_wait < 15,
              f"{round(time.time() - started_wait, 1)} s")
    run.check("line format", line == "URGENT [acme-shop] outage: acme-shop checkout returns HTTP 500 "
              "→ check it now and tell the owner at once", line)
    journal_before = run.read("journal.md")
    t = run.claude("manager-signal", f"The signal watch woke you with this line:\n{line}\n"
                   "Handle it as your signals skill says. This is a test: don't arm the watch again.", sm)
    new_journal = run.read("journal.md")[len(journal_before):]
    run.check("signal journalled", "outage" in new_journal.lower() or "500" in new_journal, new_journal.strip()[:120])
    run.check("outage raised to the owner", re.search(r"outage|500|down", t["text"], re.I), t["text"][:100])

    print("7. What each session loaded")
    user_skills = {p.name for p in (REAL_HOME / ".claude" / "skills").iterdir()} if (REAL_HOME / ".claude/skills").is_dir() else set()
    for init in run.inits:
        skills = set(init.get("skills") or [])
        leaked = sorted(skills & (user_skills - REPO_SKILLS))
        mcp = [m.get("name") for m in init.get("mcp_servers") or []]
        auto = (init.get("memory_paths") or {}).get("auto", "")
        ok = (not leaked and not mcp and str(run.sandbox) in auto and REPO_SKILLS <= skills
              and Path(init.get("cwd") or "").resolve() == run.repo.resolve())
        run.check(f"isolated session ({init['label']})", ok,
                  f"leaked skills {leaked}, mcp {mcp}, memory {auto}" if not ok else "")

    if not args.no_gui and shutil.which("herdr-app") and shutil.which("hc"):
        gui_checks(run, sm)

    # --- report ---------------------------------------------------------------------------------
    passed = sum(ok for _, ok, _ in run.checks)
    cost = sum(t["cost"] for t in run.turns)
    lines = [f"# chief-of-staff e2e: {passed}/{len(run.checks)} checks passed",
             "", f"Sandbox `{run.sandbox}` · {len(run.turns)} Claude runs · "
             f"{round(time.time() - started)} s · ${cost:.2f}", "",
             "| Check | Result | Detail |", "|---|---|---|"]
    lines += [f"| {n} | {'PASS' if ok else '**FAIL**'} | {d.replace('|', '/')} |" for n, ok, d in run.checks]
    lines += ["", "| Run | Seconds | Cost | Turns | Denials | Reply (start) |", "|---|---|---|---|---|---|"]
    lines += [f"| {t['label']} | {t['seconds']} | ${t['cost']:.2f} | {t['turns']} | {t['denials']} | "
              f"{t['text'][:90].replace('|', '/').replace(chr(10), ' ')} |" for t in run.turns]
    report = "\n".join(lines) + "\n"
    if run.sandbox.exists():
        (run.sandbox / "e2e-report.md").write_text(report, encoding="utf-8")
        (run.sandbox / "e2e-turns.json").write_text(json.dumps(run.turns, indent=2), encoding="utf-8")
    print("\n" + report)
    return 0 if passed == len(run.checks) else 1


if __name__ == "__main__":
    sys.exit(main())
