# chief-of-staff: how the manager works, and how to extend it

This is the long explanation. The README has the short one and the setup steps.

> Sections marked *(coming in step N)* describe parts that are not built yet.

## 1. The idea

You run several projects. Each has its own repo, its own agents and its own board, and each wants
your attention. The manager is the one session you talk to about all of them:

- it **holds the picture** across the projects, in files it keeps current;
- it **routes work**: a question goes to a subagent that reads the project, a task goes to an
  agent it opens in the project's own space, a ticket goes to the project's board;
- it **keeps the machinery running**, and handles the chores itself;
- it **stays quiet** until something needs you, then asks in one line, with a recommendation.

You can look away from any project and trust that nothing falls through. When you look back, one
message tells you where things stand.

## 2. The layout *(coming in step 3)*

The Herdr GUI: a 👑 manager space, one space per project, one tab per agent.

## 3. One manager

The manager is a Claude Code **agent**, and this folder is its home:

- `.claude/settings.json` (written by `/install`) says `"agent": "manager"`;
- `.claude/agents/manager.md` is a link to `mission.md`, so the mission is the agent's definition
  and system prompt.

So any `claude` started in this folder *is* the manager, and there is only ever one. Agents the
manager opens for work start in the project's folder instead, where they load that project's own
`CLAUDE.md`, memory and tools. They are never managers.

Before `/install`, the folder has no settings, so `claude` here starts as a normal session. That
is what lets `/install` run first and switch the manager on as its last step.

## 4. The mission

`mission.md` is the manager's system prompt. Its sections:

| Section | What it holds |
|---|---|
| Purpose | What the manager is for, in the owner's words |
| Goals | Per project, two or three lines of direction. This week's issues live elsewhere |
| Projects | One row per project: folder, path, repo, board, how an agent starts there |
| People | Who the manager should know about, at the level the owner chooses |
| Principles | How it behaves, each with the reason behind it |
| Authority | What it may do alone, when it must ask, and the hard limits nothing overrides |
| Focus | How it works on one project without drowning in it |
| Talking to the owner | The briefing and proposal shapes |
| Memory and files | Which file owns which kind of fact |
| Starting a session | What it reads first |

**How it grows.** The principles start generic. When you correct the manager, it proposes the
correction as a dated example under the principle it belongs to, and you approve the diff. Over
time the examples teach it your judgement. It never changes the mission without your yes: that's a
hard limit in the mission itself, and the settings ask before any edit to `mission.md`.

## 5. The files

| File | What it is | Shape |
|---|---|---|
| `state.md` | Facts that span projects: time, deadlines, commitments | Dated, rewritten in place |
| `projects/<p>/charter.md` | A project's **stable** facts: what, where, who decides, hard limits, people | Changes rarely |
| `projects/<p>/state.md` | What is **happening** in a project now | Dated, rewritten in place |
| `journal.md` | What happened today, and why | Append-only, `HH:MM [tag] …` |
| `TODO.md` | One list: the owner's items, and the agents' | One line per item, ticked when done |
| `IDEAS.md` | Things we might do one day | No dates, no commitment |
| `projects/<p>/briefs/` | What an agent is asked to do | From `core/templates/brief.md` |
| `projects/<p>/reports/`, `reports/` | What comes back from an investigation | From `core/templates/report.md` |

**Charter vs state:** if it will still be true in a month, it goes in the charter. If it is about
this week, it goes in state. History lives in the journal and in git, never in stacked "older"
sections.

**The `.manager` link.** Each project's folder here is linked into the project as `.manager/`
(kept out of the project's git). An agent working in the project reads its brief at
`.manager/briefs/<topic>.md` and writes its report to `.manager/reports/`, and the manager sees
both in its own tree.

**Everything is in git.** The manager commits the files it changed, by explicit path, after each
journal entry. A restart or a compaction loses nothing.

More on how facts are routed: *(coming in step 2: the memory-routing skill)*.

## 6. The day *(coming in step 2)*

Journal and TODO archived after midnight; the daily note on the first wake.

## 7. Opening agents *(coming in step 3)*

Brief → a tab in the project's space → a report back.

## 8. Signals *(coming in step 4)*

A background watch that costs nothing while quiet and wakes the manager when something happens.

## 9. When to add a hook

The skeleton ships no hooks: the mission's rules are enough until one of them fails in practice.
*(Worked example coming in step 4.)*

## 10. Extending it

| You want to… | Put it in |
|---|---|
| Change how the manager behaves | Ask it: it proposes a diff to `mission.md` |
| Add a rule for one project | That project's `charter.md` (hard limits, who decides) |
| Add a workflow of your own | A skill: `.claude/skills/<your-name>/SKILL.md` |
| Add a project | Ask the manager *(the add-project skill comes in step 5)* |
| Watch a new kind of event | A signal source *(step 4)* |
| Mirror your files to Notion, Obsidian or anything else | A sync exporter *(step 4)* |
| Brand your PDFs | A brand pack *(step 4)* |

Don't edit upstream's files (see the README). If a core skill doesn't fit, write your own skill
under another name, or improve the core one upstream.

## 11. Upstream and forks

See the README's table: upstream owns `README.md`, `docs/`, `core/`, the core skills and the agent
link; your fork owns everything `/install` and the manager create. `git pull upstream main` brings
improvements without touching your files.
