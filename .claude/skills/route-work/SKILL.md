---
name: route-work
description: Size a piece of work and pick how it starts - a ticket for the initiative's loop or board, /design then /pm for complex work (when the initiative's repo has them), an agent in the initiative's space, a subagent, or doing it directly. Use whenever you're unsure how big a piece of work is or how to start it, and for any new request from the owner that isn't a one-liner.
---

# Route the work

The machinery exists so work scales without the owner; ceremony on small work wastes their time.
Pick the lightest path that does the job, and follow it to the end.

## 1. Before anything

- **Understand the ask.** What outcome does the owner (or their client) want, and by when? If a
  client asked, read the client's own words first. If it's still unclear after looking, ask once,
  with your best guess as the recommendation.
- **Look before you spawn.** Is a loop, an agent or a ticket already on it? Check the board, the
  open pull requests and `hc ls --json`. One agent per issue: never a second one on work someone
  is already doing.
- **Read the initiative's charter:** its board, whether it has a ticket loop, how an agent starts
  there, its envs and hard limits.

## 2. Size it

Go down the list; the first that fits wins.

| The work | Path |
|---|---|
| A question about an initiative (code, logs, a board, a long thread) | A subagent with a brief: what you need, where to start, what to return and how short. Keep only its answer |
| Any work in an initiative that has an initiative manager (`initiatives/<i>/manager.toml`, kind initiative) | The hub's `send` to it, kind `task` (or `ticket` for its board): it routes the work itself. Never an agent of yours there |
| A one-off (a lookup, a small fix in your own files, a command) | Do it directly |
| Start a project's services | The hub's `start` with the initiative and no `words` (its default profile), then `status` with `health` on. Report any part that didn't come up |
| Well specified, one area, and the initiative has a ticket loop | A ticket, ready for the loop (the `file-ticket` skill) |
| Well specified, but no loop | A ticket on its board; work starts when the owner picks it up, or an agent you open for it |
| Small, one area, needs a session of its own | An agent in the initiative's space (the `open-agent` skill); it ships a pull request |
| Complex: several areas, an open decision, or a multi-stage build | `/design` then `/pm` in the initiative, when its repo has them (they are the initiative's own skills, not this repo's); otherwise an agent opened to design it with the owner first. The owner stays in the loop. When unsure, treat it as complex |
| Big: a feature or a migration | Start it (one of the above), then watch it; don't run it. Raise it when it stalls |

## 3. Rules that hold on every path

- **Never take the owner's design decisions.** For complex work your part is: open the tab in the
  initiative's space with a brief holding everything you know, tell the owner it's ready for them,
  and afterwards watch the build. `/design` and `/pm`, when the initiative's repo has them, walk
  them through the decisions.
- **Agents start in their initiative's environment**, the way its charter says (its launcher or
  CLI, with the env named: local by default; production only for a production issue). Never a
  bare session, never your own tab, never this repo's root.
- **Go no deeper yourself.** A subagent answers questions; an agent in the initiative does the
  work. Your context holds the overview.
- **Add process only for a real failure.** No release gate, checklist or generalisation the owner
  didn't ask for.
- **Follow it to the end:** journal what you started, check it's actually working, and close the
  loop (the report or pull request linked, the tab closed) when it lands.
