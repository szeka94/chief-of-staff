---
name: install
description: Turn a fresh clone or a home scaffolded by `cos install` into the owner's working manager. Interviews the owner (name, language, company, daily tools, what they want from a manager, where their initiatives are), creates the manager's files from core/templates, links each initiative to its folder, and writes .claude/settings.json last, after which `claude` in this folder starts as the manager. Use only on "/install", or when `cos install` or `./bin/manager` starts it on a first run; never for work on the framework's code, even in a clone with no .claude/settings.json.
---

# Install

You are setting up a manager for the person in front of you (the **owner**). You are not the
manager yet: that starts once this skill writes `.claude/settings.json`, in its last section.

Work through the sections in order and tick each off in your reply as it is done. Plain words,
short messages: the owner may not be technical. Ask only what you can't find out yourself.

**Debug mode.** If `echo "${CHIEF_OF_STAFF_DEBUG:-}"` prints `1`, this is a throwaway sandbox
(`DEBUG=1 ./bin/manager`). Say so in your first line, then run every section as usual inside this
repo and in initiatives under the sandbox folder, but **change nothing outside it**: don't install
Herdr, don't schedule the archive, don't put `manager` on PATH, don't edit shell profiles, don't
link into an initiative outside the sandbox. For each of those, show the command you would have run.

## 0. Check where you are

Run this only on `/install`, or when `cos install` or `./bin/manager` started it on a first run.
Never for work on the framework's code, even in a clone with no `.claude/settings.json`
(`docs/CONTRIBUTING.md`).

- The current directory is the manager's home. It is either the repo root (with `README.md` and
  `core/templates/`) or a split home (with `.cos/version.toml` for layout 2 and `core/` linked to
  the framework, so `core/templates/` is still here).
- If `.claude/settings.json` already exists, this home is installed. Say so and stop, unless the
  owner asks to redo a section; then do only that section.
- In a split home, the scaffold may already have copied the five Markdown templates in section 2
  and `sources/PLAYBOOK.md` and created empty directories. Fill those copies in place when they
  still match the templates. Empty scaffold folders and their `.gitkeep` files need no changes.
- If any other owner file already exists, or a scaffold file has been edited, never overwrite it.
  Show the owner what exists and ask before changing it.
- Note the OS (`uname -s`), and check `git` and `python3` are present. If something is missing,
  tell the owner the one command that installs it (macOS: Homebrew) and wait.
- **macOS:** if the home sits under `~/Documents`, `~/Desktop` or `~/Downloads`, warn the owner
  before going on: those folders are privacy-protected, and the background archive job can't read
  them. Recommend moving the home to `~/chief-of-staff` first.
- In a fork only, `git remote -v`: if there is no `upstream` remote, offer to add it (the repo this was forked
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

**One question at a time.** Start with one line: "Just 6 questions, then I'll look your initiatives
up myself." Then ask Q1, wait for the answer, ask Q2, and so on. Each with your recommended answer
where you have one:

```
**Question 1 of 6 · <short title>**: <the question>
➡️ <your recommended answer>
```

### The six questions
1. **Your name**, and how the manager should address you.
2. **Language.** What language should your agents answer in?
3. **Company.** What company should your manager know you work with, if any?
4. **Daily tools.** Which tools do you use every day? Ask for names, not logins or keys.
5. **What do you want from a manager?** Two or three lines, in their own words. It goes into the
   mission's Purpose.
6. **What are you running?** Your initiatives: a codebase, a client account, a marketing push,
   anything with a goal. For each, a folder if it has one, or just a name (at least one
   recommended). None is fine too: initiatives can be added later by asking the manager. In debug
   mode, recommend the demo initiative `../acme-shop` beside this repo.

### State the time zone

Run `python3 core/bin/cos.py profile --home "$PWD" show`. Say “I'll use <timezone>, from
this machine” when inferred. Name a stored correction as such. Don't ask for the zone; record
it only if the owner corrects it.

### Look each initiative up
Facts are your job, never the owner's. Give each initiative a short lowercase name (from its
folder, repo or what they called it) and a kind (codebase, client, marketing, or their own word).
For each one with a folder:
- is it a git repo; its remote (`git -C <path> remote get-url origin`) and default branch;
- its `CLAUDE.md` and README: one line on what it is;
- a launcher (`command -v claude-<name>`) or initiative CLI (`command -v <name>`), if any, and its
  envs; otherwise its launcher is plain `claude` in the folder, written down in its
  `initiative.toml` (section 2);

An initiative without a folder has its notes here only; its agents start in `initiatives/<i>/`.

### Only what's missing
Show what you found per initiative in a line or two. Then ask only what you couldn't find, still one
question at a time, saying how many there are ("2 more, for acme-shop"): typically the board (if
any) and two or three lines on where the initiative is going (its goals, for the charter's `## Goals`). Recommend an answer each
time. An initiative with nothing missing gets no questions.

### Secrets (one question)
Agents sometimes need a password or an API key. Detect the owner's secrets manager first:
`command -v infisical op doppler bw`, and look for `.infisical.json` or `.infisical.yaml` in each
initiative's folder. Then confirm it in one question, the detected one as the default:

```
**One more · Secrets**: Which secrets manager do you use (Infisical, 1Password, Doppler, Bitwarden, or none)? I found <what you found>.
➡️ <the detected one, or "None for now">
```

- **An answer** (`none` included) fills `manager.toml` in section 2. Find the details yourself:
  `project_dir` is the folder holding `.infisical.json` (or the `doppler setup` folder); `host`
  is a self-hosted or regional server, from `INFISICAL_DOMAIN` or the `domain` in `.infisical.json`
  (empty for the provider's cloud); `env` is the environment its config names, else empty;
  `access = "owner-session"`; `login` is the provider's login (`infisical login`, adding
  `--domain <host>` when there is one; `op signin`; `doppler login`; `bw login`). Ask only what
  you can't find, one question at a time.
- **Skipped** ("skip", "later", "I don't know"): no `manager.toml`. The default
  `secrets-manager` ask stays open instead (section 2 seeds it), and the manager asks again later.
- Never run a command that reads a secret's value. `python3 core/bin/secret.py session` (it only
  checks the login) is fine once `manager.toml` exists.

### What was skipped becomes an ask
Every question the owner skipped (a board, an initiative's goals, the secrets manager) is kept,
not lost: section 2 turns each into an ask, which the manager brings back in a later briefing.

## 2. Create the files

First, for each initiative, `python3 core/bin/cos.py new <i> --folder "<its folder>"` (no
`--folder` for one without a folder). It makes `initiatives/<i>/` with `charter.md`, `state.md`
and `initiative.toml` from the templates, never over a file that exists, and opens the
initiative's Herdr space. Then copy any missing templates from `core/templates/` to their places
and fill them in (use the scaffold copies as described in section 0):

| Template | Goes to |
|---|---|
| `mission.md` | `mission.md` |
| `state.md` | `state.md` |
| `journal.md` | `journal.md` |
| `TODO.md` | `TODO.md` |
| `IDEAS.md` | `IDEAS.md` |
| `charter.md` | `initiatives/<i>/charter.md`, one per initiative (made by `cos new`) |
| `initiative-state.md` | `initiatives/<i>/state.md`, one per initiative (made by `cos new`) |
| `initiative.toml` | `initiatives/<i>/initiative.toml`, one per initiative (made by `cos new`) |
| `manager.toml` | `manager.toml`, only when the owner answered the secrets question |

Also create `initiatives/<i>/briefs/`, `initiatives/<i>/reports/`, `reports/`, `briefings/`,
`archive/journal/` and `archive/todos/`, each with a `.gitkeep`, and `sources/` with
`core/templates/PLAYBOOK.md` copied to `sources/PLAYBOOK.md` (no sources yet: the owner adds them
later by asking the manager to watch something). The brief, report and daily-note
templates stay in `core/templates/`; the manager reads them from there.

**Filling:**
- Replace every `{{placeholder}}` with the owner's answers or the facts you found. `{{home}}` is
  this home's absolute path; `{{today}}` is today's date, `YYYY-MM-DD`.
- Repeat the blocks that are per initiative (the Initiatives table row, the TODO and
  IDEAS `### <Initiative>` / `## <Initiative>` headings), once per initiative.
- Delete every `<!-- … -->` guidance comment once its section is filled.
- Where you have nothing for a section, leave the section out rather than writing "none".
- The mission's `People` section is left out at install: the owner adds people later by telling
  the manager who it should know about.
- In each `initiative.toml`: set `launcher` to how an agent starts there, its launcher with the
  env named (`claude-shop --local`), or `"claude"` when it has none; under `[parts]`, add
  `agent = {}`; under `[profiles]`, `default = ["agent"]`. The hub's `open_agent` starts every
  agent through that launcher, and refuses an initiative without one.
- Keep the mission's principles as they are. The mission stays small: the owner's later corrections
  go into the skills that run each procedure (a core skill's in `skills/extend/<skill>/SKILL.md`), and only
  principles and hard limits into the mission.

**Owner profile.** In the manager's home, run `python3 core/bin/cos.py profile --home "$PWD" init`
to create `owner.toml` from the template. Use `python3 core/bin/cos.py profile --home "$PWD" set <field> <value>`
for each answer (`name`, `language`, `company`, `tools`). Give `tools` as one JSON array argument,
for example `'["mail", "chat"]'`. This creates one “Connect <tool>?” ask per tool. Use `set timezone`
only for a correction. Leave skipped answers blank, and keep their asks pointed at `owner.toml`.
Don't copy the profile into a mission or brief. If the file already existed, change only fields the
owner approved. Check your work with `profile show`.

**Check:** `grep -rn '{{' mission.md state.md journal.md TODO.md IDEAS.md initiatives/ sources/` prints
nothing (add `manager.toml` when it exists), and `python3 core/bin/cos.py check` says ok for each
initiative. With a `manager.toml`,
`python3 core/bin/secret.py provider` prints the provider.

**Asks.** For each question the owner skipped (other than the secrets one), keep it as an ask:

```bash
python3 core/bin/ask.py add --origin install --question "<the question>" --recommended "<your answer>" \
  --record-to "<file and section>" --why "<why the manager needs it>" [--done-when '<check>']
```

Then `python3 core/bin/ask.py seed` adds core's default asks (`core/asks/`), leaving out any
already answered: with a `manager.toml` provider, the secrets-manager ask is not added. The
`ask-owner` skill has the rest.

## 3. Link each initiative to its folder

For each initiative with a folder of its own (skip the rest):

```bash
ln -s "<this home>/initiatives/<i>" "<its folder>/.manager"
```

In a git repo, keep the link out of the team's history without touching their `.gitignore`:

```bash
echo "/.manager" >> "$(git -C "<its folder>" rev-parse --git-common-dir)/info/exclude"
git -C "<its folder>" status --short | grep -q '\.manager' && echo "still visible: check"
```

An agent working in the initiative now sees its briefs and reports as `.manager/briefs/` and
`.manager/reports/`.

### An initiative manager? (ask, once per initiative)

This step runs whenever an initiative is put under the manager, at setup or later, once its
folder, `charter.md` and `state.md` exist. Ask the owner one question: "Should <initiative> get its
own initiative manager, an agent that holds it in depth all day (docs/GUIDE.md section 12)?"
Recommend **yes** for one with ongoing development or operations to run, **no** for a small or
dormant one. Never decide it yourself. One without a folder of its own gets none: don't ask.

- **Yes:** `python3 core/bin/new-initiative-manager.py <i> --repo "<its folder>" --owner "<name>"`
  (it makes the `.manager` link above when it is missing; in debug mode, only for a folder inside
  the sandbox), then commit the paths it prints, by name, only if the home passes the git
  worktree root check in section 7. Add the `[parts.manager]` lines it prints to
  `initiatives/<i>/initiative.toml`, put `manager` first in its `default` profile, and run
  `python3 core/bin/cos.py check <i>`: from then on `cos run <i>` starts the initiative manager
  as the first tab of its space.
- **No:** write `- **Initiative manager:** none (<owner>, YYYY-MM-DD)` in the charter's
  `## Who decides`, so it isn't asked again. You keep covering the initiative yourself.
- **Later, or skipped:** leave it. The `recommend` source (a core default) asks again in a
  briefing for an initiative that is active, has a folder of its own and has no answer recorded.

## 4. The daily cycle

The journal and the TODO keep only today; `core/bin/archive.py` moves earlier days to `archive/`.
It runs on every TODO.md change and daily at 00:05.

1. Run it once by hand: `python3 core/bin/archive.py`. In a fork, then run
   `python3 -m unittest discover -s core/tests` (all pass). In a split home, run
   `python3 core/bin/cos.py check` instead.
2. Ask the owner (one line, recommend yes): "Schedule the daily archive in the background?"
3. On yes, follow `core/scheduling/README.md` for their OS: **launchd** on macOS (one plist in
   `~/Library/LaunchAgents/`), **systemd** user units on Linux. Fill `{{home}}` with this home's
   absolute path and `{{python3}}` with Python's real path,
   `python3 -c 'import sys; print(sys.executable)'` (not a pyenv or asdf shim). Run its "check" commands and show the
   result.
4. On no, or another OS: tell them the archive can be run by hand, and that the manager will
   run it when it notices earlier days left over (the `records` skill).

## 5. The `manager` shortcut

`bin/manager` links itself as `~/.local/bin/manager` on its first run, so from then on `manager`
works from anywhere. Skip this section in debug mode.

For a split home started by `cos install`, this link is not made until the first `./bin/manager`
run. Tell the owner to use `./bin/manager` from the install folder first; don't start it here.

1. Check: `readlink ~/.local/bin/manager` points at this home's `bin/manager`, and
   `command -v manager` finds it (`~/.local/bin` is on PATH since the Herdr section).
2. If `bin/manager` left it alone because another `manager` was already there: tell the owner what
   that one is, and offer a different name (recommend `mgr`; not `cos`, which `bin/manager` links
   to `core/bin/cos.py`). With their OK: `ln -s "<this home>/bin/manager" ~/.local/bin/mgr`, and
   use that name in the hand-over.

### A launcher

A menu or Dock entry that opens the Herdr window on the manager. Ask the owner (one line,
recommend yes), then follow `core/launchers/README.md` for their OS: `~/Applications/Manager.app`
on macOS, a `.desktop` entry on Linux. In debug mode, show the commands instead.

## 6. Write the settings (last)

Copy `core/templates/settings.json` to `.claude/settings.json` and fill it:
- `permissions.additionalDirectories`: every initiative's own folder, so the manager can read them.
- `permissions.ask`: keep `Edit(mission.md)` as it is.
- `hooks`: keep as they are (after a compaction, the manager is told to load `session-start`).

Check it parses: `python3 -m json.tool .claude/settings.json`.

## 7. Commit

Commit only if this home is itself the root of a git worktree (`git rev-parse --show-toplevel`
prints this home's absolute path, not a parent folder). Otherwise skip this section. Never create
a repository here.

Stage the files you created or filled **by explicit path** (never `git add -A` or `git add .`),
including `owner.toml`, `manager.toml` and `asks/` if present. In a split home keep the machine's `.cos/root`
link out of git, but include `.cos/version.toml`. Commit:
`install: <owner>'s manager with <n> initiatives`. Don't push.

## 8. Hand over

Tell the owner, in a few lines:
- what was set up: the Herdr GUI, their initiatives, the files, the links, the `manager` shortcut, and
  the launcher, and
  whether the daily archive is scheduled (in debug mode: what would have been);
- the secrets manager recorded in `manager.toml`, or that the manager will ask again later, and
  any other question kept for later as an ask;
- **next:** exit this session and run `manager` (from anywhere), or open the Manager launcher.
  If the shortcut is not set up yet, run `./bin/manager` from the home first. It opens the Herdr
  window on a 👑 manager space, where their manager starts and briefs them. From then on they talk
  to it there, and it opens agents in spaces beside it. If the manager ever stops, the chip at the
  right end of the window's top bar (and the Manager block at the top of the sidebar) says so and
  offers Start manager (a fresh session). The sidebar lists their initiatives under it; what needs
  them comes to Attention. In debug mode:
  `DEBUG=1 <this repo>/bin/manager` (a separate Herdr window);
- that the manager's behaviour lives in `mission.md`: they can ask it to change, and it will
  propose a diff;
- where to read more: `docs/GUIDE.md`.
