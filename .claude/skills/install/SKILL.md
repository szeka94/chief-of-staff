---
name: install
description: Turn a fresh clone of chief-of-staff into the owner's working manager (started by `./bin/manager` on its first run). Interviews the owner (name, what they want from a manager, where their projects are), creates the manager's files from core/templates, links each project to its folder, and writes .claude/settings.json last, after which `claude` in this folder starts as the manager. Use on "/install", "set this up", or when the repo has no .claude/settings.json yet.
---

# Install

You are setting up a manager for the person in front of you (the **owner**). You are not the
manager yet: that starts once this skill writes `.claude/settings.json`, in its last section.

Work through the sections in order and tick each off in your reply as it is done. Plain words,
short messages: the owner may not be technical. Ask only what you can't find out yourself.

**Debug mode.** If `echo "${CHIEF_OF_STAFF_DEBUG:-}"` prints `1`, this is a throwaway sandbox
(`DEBUG=1 ./bin/manager`). Say so in your first line, then run every section as usual inside this
repo and in projects under the sandbox folder, but **change nothing outside it**: don't install
Herdr, don't schedule the archive, don't put `manager` on PATH, don't edit shell profiles, don't
link into a project outside the sandbox. For each of those, show the command you would have run.

## 0. Check where you are

- The current directory is the repo root (it holds `core/templates/` and `README.md`).
- If `.claude/settings.json` already exists, this fork is installed. Say so and stop, unless the
  owner asks to redo a section; then do only that section.
- If any fork file already exists (`mission.md`, `state.md`, `journal.md`, `TODO.md`, `IDEAS.md`,
  `projects/`), never overwrite it. Show the owner what exists and ask.
- Note the OS (`uname -s`), and check `git` and `python3` are present. If something is missing,
  tell the owner the one command that installs it (macOS: Homebrew) and wait.
- **macOS:** if the repo sits under `~/Documents`, `~/Desktop` or `~/Downloads`, warn the owner
  before going on: those folders are privacy-protected, and the background archive job can't read
  them. Recommend moving the clone to `~/chief-of-staff` first.
- `git remote -v`: if there is no `upstream` remote, offer to add it (the repo this was forked
  from), so later improvements can be pulled. Don't push anything anywhere.

### The Herdr GUI (required)

The manager and the agents it opens run in the Herdr GUI: the `herdr-app` window, and its core
`hc`, which the manager drives.

- Check: `command -v herdr-app hc` (look in `~/.local/bin` too: it may not be on PATH yet) and
  `hc --version`.
- Missing: it runs on macOS (Apple silicon) and Linux (x86_64, arm64). Tell the owner what it is
  and that you'll run Herdr's official installer, then, with their OK:
  ```bash
  curl -fsSL https://releases.herdr.dev/app/install.sh | sh
  ```
  It puts the app in `~/Applications` (macOS) or `~/.local/share/herdr-app` (Linux), and
  `herdr-app` and `hc` in `~/.local/bin`. Running it again updates the app.
- If `~/.local/bin` isn't on PATH, show the line that adds it to their shell profile
  (`export PATH="$HOME/.local/bin:$PATH"` in `~/.zshrc` on macOS) and add it with their OK.
- Verify: `hc --version` prints a version, and `hc server status` answers (start it with
  `hc server start` if not). Ask them to open the app once (`herdr-app`, or Herdr in
  Applications) so macOS clears it on first launch.
- Another OS or architecture: stop and tell the owner it isn't supported yet.

## 1. Interview

**One question at a time.** Start with one line: "Just 3 questions, then I'll look your projects
up myself." Then ask Q1, wait for the answer, ask Q2, and so on. Each with your recommended answer
where you have one:

```
**Question 1 of 3 · <short title>**: <the question>
➡️ <your recommended answer>
```

### The three questions
1. **Your name**, and how the manager should address you.
2. **What do you want from a manager?** Two or three lines, in their own words. It goes into the
   mission's Purpose.
3. **Where can I find your projects?** Folder paths, one per project (at least one recommended).
   None is fine too: projects can be added later by asking the manager. In debug mode, recommend
   the demo project `../acme-shop` beside this repo.

### Look each project up
Facts are your job, never the owner's. For each path:
- is it a git repo; its remote (`git -C <path> remote get-url origin`) and default branch;
- its `CLAUDE.md` and README: one line on what it is;
- a launcher (`command -v claude-<name>`) or project CLI (`command -v <name>`), if any; otherwise
  an agent starts there with plain `claude` in the folder;
- a short lowercase folder name for it (from the folder or repo name).

### Only what's missing
Show what you found per project in a line or two. Then ask only what you couldn't find, still one
question at a time, saying how many there are ("2 more, for acme-shop"): typically the board (if
any) and two or three lines on where the project is going (its goals). Recommend an answer each
time. A project with nothing missing gets no questions.

## 2. Create the files

Copy each template from `core/templates/` to its place, then fill it:

| Template | Goes to |
|---|---|
| `mission.md` | `mission.md` |
| `state.md` | `state.md` |
| `journal.md` | `journal.md` |
| `TODO.md` | `TODO.md` |
| `IDEAS.md` | `IDEAS.md` |
| `charter.md` | `projects/<p>/charter.md`, one per project |
| `project-state.md` | `projects/<p>/state.md`, one per project |

Also create `projects/<p>/briefs/`, `projects/<p>/reports/`, `reports/`, `briefings/`,
`archive/journal/` and `archive/todos/`, each with a `.gitkeep`. The brief, report and daily-note
templates stay in `core/templates/`; the manager reads them from there.

**Filling:**
- Replace every `{{placeholder}}` with the owner's answers or the facts you found. `{{home}}` is
  this repo's absolute path; `{{today}}` is today's date, `YYYY-MM-DD`.
- Repeat the blocks that are per project (the Goals bullet, the Projects table row, the TODO and
  IDEAS `### <Project>` / `## <Project>` headings), once per project.
- Delete every `<!-- … -->` guidance comment once its section is filled.
- Where you have nothing for a section, leave the section out rather than writing "none".
- The mission's `People` section is left out at install: the owner adds people later by telling
  the manager who it should know about.
- Keep the mission's principles as they are. They grow later, from the owner's corrections.

**Check:** `grep -rn '{{' mission.md state.md journal.md TODO.md IDEAS.md projects/` prints
nothing.

## 3. Link each project to its folder

For each project with a path:

```bash
ln -s "<this repo>/projects/<p>" "<project root>/.manager"
```

In a git repo, keep the link out of the team's history without touching their `.gitignore`:

```bash
echo "/.manager" >> "$(git -C "<project root>" rev-parse --git-common-dir)/info/exclude"
git -C "<project root>" status --short | grep -q '\.manager' && echo "still visible: check"
```

An agent working in the project now sees its briefs and reports as `.manager/briefs/` and
`.manager/reports/`.

## 4. The daily cycle

The journal and the TODO keep only today; `core/bin/archive.py` moves earlier days to `archive/`.
It runs on every TODO.md change and daily at 00:05.

1. Run it once by hand: `python3 core/bin/archive.py`, then
   `python3 -m unittest discover -s core/tests` (all pass).
2. Ask the owner (one line, recommend yes): "Schedule the daily archive in the background?"
3. On yes, follow `core/scheduling/README.md` for their OS: **launchd** on macOS (one plist in
   `~/Library/LaunchAgents/`), **systemd** user units on Linux. Fill `{{home}}` with this repo's
   absolute path and `{{python3}}` with Python's real path,
   `python3 -c 'import sys; print(sys.executable)'` (not a pyenv or asdf shim). Run its "check" commands and show the
   result.
4. On no, or another OS: tell them the archive can be run by hand, and that the manager will
   run it when it notices earlier days left over (the `records` skill).

## 5. The `manager` shortcut

`bin/manager` links itself as `~/.local/bin/manager` on its first run, so from then on `manager`
works from anywhere. Skip this section in debug mode.

1. Check: `readlink ~/.local/bin/manager` points at this repo's `bin/manager`, and
   `command -v manager` finds it (`~/.local/bin` is on PATH since the Herdr section).
2. If `bin/manager` left it alone because another `manager` was already there: tell the owner what
   that one is, and offer a different name (recommend `cos`). With their OK:
   `ln -s "<this repo>/bin/manager" ~/.local/bin/cos`, and use that name in the hand-over.

## 6. Write the settings (last)

Copy `core/templates/settings.json` to `.claude/settings.json` and fill it:
- `permissions.additionalDirectories`: every project path, so the manager can read them.
- `permissions.ask`: keep `Edit(mission.md)` as it is.

Check it parses: `python3 -m json.tool .claude/settings.json`.

## 7. Commit

Stage the files you created **by explicit path** (never `git add -A` or `git add .`) and commit:
`install: <owner>'s manager with <n> projects`. Don't push.

## 8. Hand over

Tell the owner, in a few lines:
- what was set up: the Herdr GUI, their projects, the files, the links, the `manager` shortcut, and
  whether the daily archive is scheduled (in debug mode: what would have been);
- **next:** exit this session and run `manager` (from anywhere; `./bin/manager` in this folder
  works too). It now starts as their manager and briefs them. From then on, they talk to it.
  In debug mode: `DEBUG=1 <this repo>/bin/manager`;
- that the manager's behaviour lives in `mission.md`: they can ask it to change, and it will
  propose a diff;
- where to read more: `docs/GUIDE.md`.
