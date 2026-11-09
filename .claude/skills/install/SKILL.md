---
name: install
description: Turn a fresh clone of chief-of-staff into the owner's working manager. Interviews the owner (name, what they want from a manager, their projects, the people it should know), creates the manager's files from core/templates, links each project to its folder, and writes .claude/settings.json last, after which `claude` in this folder starts as the manager. Use on "/install", "set this up", or when the repo has no .claude/settings.json yet.
---

# Install

You are setting up a manager for the person in front of you (the **owner**). You are not the
manager yet: that starts once this skill writes `.claude/settings.json`, in its last section.

Work through the sections in order and tick each off in your reply as it is done. Plain words,
short messages: the owner may not be technical. Ask only what you can't find out yourself.

## 0. Check where you are

- The current directory is the repo root (it holds `core/templates/` and `README.md`).
- If `.claude/settings.json` already exists, this fork is installed. Say so and stop, unless the
  owner asks to redo a section; then do only that section.
- If any fork file already exists (`mission.md`, `state.md`, `journal.md`, `TODO.md`, `IDEAS.md`,
  `projects/`), never overwrite it. Show the owner what exists and ask.
- Note the OS (`uname -s`), and check `git` and `python3` (3.11 or newer) are present. If something
  is missing, tell the owner the one command that installs it (macOS: Homebrew) and wait.
- `git remote -v`: if there is no `upstream` remote, offer to add it (the repo this was forked
  from), so later improvements can be pulled. Don't push anything anywhere.

## 1. Interview

### Look first
Before asking about a project, look it up. For each path the owner gives you:
- is it a git repo; its remote (`git -C <path> remote get-url origin`) and default branch;
- its `CLAUDE.md` and README: one line on what it is;
- a launcher (`command -v claude-<name>`) or project CLI (`command -v <name>`), if any.

Facts are your job, never the owner's.

### Ask in one round
Numbered questions, each with your recommended answer, worded so that "yes" accepts it:

```
**Q1 · <short title>**: <the question, and the fact behind it>
➡️ <your recommended answer>
```

Cover:
1. **Their name**, and how the manager should address them.
2. **What they want from a manager**, in two or three lines in their own words. It goes into the
   mission's Purpose.
3. **Their projects.** For each: a short lowercase folder name, one line on what it is, the path,
   repo and base branch, the board (if any), how an agent starts there (a launcher, or plain
   `claude` in the folder), and two or three lines on where it is going (the goals).
4. **People.** Who the manager should know about, and at what level of detail. This is the
   owner's call entirely: offer an empty section as the default, and write only what they say.
5. **Outward channels.** Which tools can send things outside on their behalf (an email or chat
   connector). Each gets an `ask` rule in the settings, so nothing is sent without them.
6. **Extra hard limits**, if any: things the manager must never do on its own.

Then wait for the answers. A follow-up round is fine for what is still unclear; keep it short.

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

Also create `projects/<p>/briefs/`, `projects/<p>/reports/` and `reports/`, each with a `.gitkeep`.
The brief and report templates stay in `core/templates/`; the manager reads them from there.

**Filling:**
- Replace every `{{placeholder}}` with the owner's answers or the facts you found. `{{home}}` is
  this repo's absolute path; `{{today}}` is today's date, `YYYY-MM-DD`.
- Repeat the blocks that are per project (the Goals bullet, the Projects table row, the TODO and
  IDEAS `### <Project>` / `## <Project>` headings), once per project.
- Delete every `<!-- … -->` guidance comment once its section is filled.
- Where you have nothing for a section, leave the section out rather than writing "none".
- `People`: exactly what the owner said, or delete the section's placeholder line.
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

## 4. Write the settings (last)

Copy `core/templates/settings.json` to `.claude/settings.json` and fill it:
- `permissions.additionalDirectories`: every project path, so the manager can read them.
- `permissions.ask`: keep `Edit(mission.md)`; add one rule per outward tool from Q5, e.g.
  `mcp__<server>__<send_tool>`.

Check it parses: `python3 -m json.tool .claude/settings.json`.

## 5. Commit

Stage the files you created **by explicit path** (never `git add -A` or `git add .`) and commit:
`install: <owner>'s manager with <n> projects`. Don't push.

## 6. Hand over

Tell the owner, in a few lines:
- what was set up: their projects, the files, the links;
- **next:** exit this session and run `claude` in this folder again. It now starts as their
  manager and briefs them. From then on, they talk to it;
- that the manager's behaviour lives in `mission.md`: they can ask it to change, and it will
  propose a diff;
- where to read more: `docs/GUIDE.md`.
