# chief-of-staff

One manager you talk to about all your projects. It holds the picture across them, opens agents
in the right project to do the work, keeps a journal and a todo list, and brings you only what
needs you.

It is a Claude Code agent defined by plain files in this repo: a mission (its system prompt),
state, a journal and a todo list, all markdown, all in git. How it works and how to extend it:
[`docs/GUIDE.md`](docs/GUIDE.md).

## Start

1. **Fork** this repo (keep it private: your fork will hold your projects and notes).
2. **Clone** your fork, and add this repo as `upstream`:
   ```bash
   git clone <your fork> ~/chief-of-staff && cd ~/chief-of-staff
   git remote add upstream <this repo>
   ```
   On macOS, keep it out of `~/Documents`, `~/Desktop` and `~/Downloads`: background jobs can't
   read those folders.
3. **Run** `claude` in the folder and type `/install`. It asks about you and your projects, then
   creates your files.
4. **Restart** `claude` in the folder. It now starts as your manager and briefs you.

Requirements:
- [Claude Code](https://claude.com/claude-code), git, Python 3.9+ (the one that ships with macOS
  is fine);
- the [Herdr](https://herdr.dev) GUI, where the manager and its agents run (macOS on Apple
  silicon, or Linux). `/install` installs it if it's missing.

## After install

- **Talk to it.** Ask what's going on, ask it to look into something, ask it to start work in a
  project. It writes down what happened in `journal.md` and what's open in `TODO.md`.
- **Correct it.** When it does something you don't like, say so. It proposes a change to
  `mission.md` (its behaviour), and nothing changes there without your yes.
- **Add a project** later by asking it to.
- **Make it yours**: your own skills, your own sources of events. See "Extending it" in the guide.

## Upstream and your fork

Two kinds of files live here, and they never overlap, so pulling improvements stays clean.

| Owned by upstream (don't edit in your fork) | Owned by your fork (upstream never ships these) |
|---|---|
| `README.md`, `docs/` | `mission.md`, `state.md`, `journal.md`, `TODO.md`, `IDEAS.md` |
| `core/` (templates, scripts, scheduling examples, tests) | `projects/`, `reports/`, `archive/`, `briefings/` |
| `.claude/skills/` (the core skills) | `.claude/settings.json` |
| `.claude/agents/manager.md` (a link to `mission.md`) | your own skills: `.claude/skills/<any other name>/` |

- **Get improvements:** `git pull upstream main`. It only touches upstream's files.
- **Templates changed upstream?** Your `mission.md` was made from an older one and isn't updated
  automatically. Ask your manager to compare `core/templates/mission.md` with your mission and
  propose a diff.
- **Improved a core file?** Send it upstream as a pull request instead of keeping it in your fork.

## Status

Built in steps. Done: **1. the base** (templates, install interview, agent wiring) ·
**2. memory and the daily cycle** (memory-routing and records skills, the midnight archive, the
daily note). Next: 3. Herdr GUI and opening agents · 4. signals, sync and PDF · 5. the remaining
skills and an end-to-end test.
