---
name: memory-routing
description: Decide where a fact, preference, gotcha, correction or commitment is saved, and in which section of which file. Covers the mission, the portfolio state, an initiative's charter or state, IDEAS, the journal, an initiative's own memory, and the manager's own memory. Use before saving anything durable, when setting up a new initiative's files, and for the weekly hygiene pass.
---

# Memory routing

Every fact has exactly one owner. This skill names no initiative: an initiative is any row of the
mission's Initiatives table, and `<i>` is its folder under `initiatives/`.

## 1. Which file

Ask these in order and stop at the first yes:

1. **About how the manager should behave?**
   - **How a procedure runs** (how a signal is handled, how an agent opens, a briefing's shape)?
     → For a core skill (one upstream ships in `.claude/skills/`): the fork's
     `overrides/<skill>.md`, never the skill itself, whose file is upstream's (editing it breaks
     clean pulls). For a skill of the fork's own: that skill. Edit it, and journal
     `[global] skill <name>: <what changed>`. A change every owner would want goes upstream as a
     pull request too.
   - **A principle, a hard limit, or the environment?** → `mission.md`, but only with the owner's
     word: it is the manager's system prompt, kept small on purpose. Propose a sharpened line as a
     diff and wait for a yes; never a dated example or a standalone rule. Until they say yes: the
     journal, plus your own auto-memory so the next session knows.
2. **True of the owner in every Claude session, on any machine** (how they like to work)?
   → Suggest they add it to their own global `~/.claude/CLAUDE.md`. Show the line; don't write it.
3. **A codebase or dev gotcha in one initiative** (a command, a trap, a convention)? → That initiative's
   own memory or `CLAUDE.md`, written by an agent working there (through a pull request if the
   team should see it). Not here.
4. **A gotcha in the manager's own tooling?** → Your auto-memory.
5. **A stable fact about one initiative** (what it is, who decides, a hard limit, a person, where
   something lives)? → `initiatives/<i>/charter.md`.
6. **A live fact about one initiative** (what is happening, open, decided, at risk)?
   → `initiatives/<i>/state.md`.
7. **A live fact that spans initiatives, or belongs to none** (time, deadlines, commitments across
   initiatives)? → `state.md`.
8. **A future idea**, no commitment or date? → `IDEAS.md`, under its initiative.
9. **Something to do?** → `TODO.md` (rules in the `records` skill).
10. **Something that happened, and why** (a decision, an action, a correction received)?
    → `journal.md`, tagged `[<i>]` or `[global]`. It is also where a fact's history lives once the
    state files have moved on.

**Borderline rules:**
- **A commitment** the owner made goes to the state of the initiative it serves; one that spans
  initiatives, or serves none, goes to `state.md`.
- **People** go in the charter of the initiative they belong to. Someone across initiatives is described
  once, in their main initiative's charter, and the others point at it. The mission's People section
  holds only what the owner chose to put there.
- **A question only the owner can answer, that can wait** → an ask (`asks/`, the `ask-owner`
  skill), not a todo. Its answer then goes where the ask's `record_to` says.
- **Where secrets come from** → `manager.toml [secrets]`, or one `Secrets:` line in a charter for
  an initiative that differs. Never a secret's value, in any file.
- **What live sources already show** (open pull requests, running agents, board counts) is not
  stored. Write it only as a dated observation that supports a decision or a trend.

## 2. File shapes

The templates in `core/templates/` are the shapes: `state.md`, `charter.md`, `initiative-state.md`.
Keep their sections and order. Leave a section out when it has nothing, rather than writing
"none". Each file stays at about one screen.

## 3. How to write

- **Date every fact** with the day it was last checked, `(MM-DD)`.
- **Rewrite in place.** Replace a superseded fact; never stack "older" snapshots below it. The
  journal and git keep the history.
- **One fact, one place.** Before writing, search the other files
  (`grep -rni <key term> *.md initiatives/`). If the fact is already elsewhere, move it to its owner
  and delete the copy.
- **Verify before relying on it.** A saved fact that names a file, a flag, an id or a person's
  status is checked before you act on it. Fix it when it's stale.
- **Commit after writing:** stage the changed files by explicit path and commit.

## 4. Hygiene pass

When a file grows past one screen, when the owner corrects something stale, and otherwise about
once a week:
- duplicates across files: keep the owner's copy;
- dated facts older than about two weeks in a state file: re-check or remove;
- facts in the wrong file, judged by §1: move them;
- charter facts that turned out live, or live facts that became stable: move them;
- your auto-memory: delete any entry a file here now owns.

Journal what moved, in one line.

## Your fork's own rules
If `overrides/memory-routing.md` exists in this repo, read it now: it holds this fork's additions to this
skill, and where the two differ, it wins.
