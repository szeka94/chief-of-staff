---
name: initiative-interview
description: Interview the owner about one initiative to relearn it from the ground up and reset the thinking on it - why it exists, goals, the business and people, direction, how work gets delivered, their time, and what the manager should do there. Ends by updating the initiative's charter and state and proposing a goals diff. Use when the owner says "interview me about <initiative>", "let's reset our thinking on <initiative>", when an initiative is added, or when its charter has gone stale.
---

# Initiative interview

Relearn one initiative with the owner, as if meeting it for the first time: a shared, current
understanding that is written down, and a chance to rethink it rather than just describe it. The
method is adapted from Matt Pocock's `grilling` skill (mattpocock/skills, MIT): a decision tree,
worked in rounds.

## Before the first question (quiet prep)

1. Read `initiatives/<i>/charter.md` and `state.md`.
2. Send **one subagent** to work where the initiative lives (its own folder, or its notes folder).
   It reads its docs, recent history and board, and returns at most 40 lines: what it is, what it
   aims for, what's in flight, and **where the docs, the charter and reality disagree**. Facts are
   your job, never the owner's.
3. Write down for yourself what you believe (each item *known*, *assumed* or *stale?*) and the
   contradictions. They seed the tree.

## The tree

Root: **why does this initiative exist for the owner, and is that still true?** Branches, roughly
in dependency order:
1. **Purpose and goals:** what it's for, who it serves, what success looks like in 3, 6 and 12
   months, what they'd stop doing.
2. **Zero-based check:** if they started today, would they take it on, this way?
3. **Business:** money and terms, the relationship, who the people are, what's been promised, what
   could end it.
4. **Direction:** the current bets, what's explicitly out of scope, what comes next.
5. **Delivery:** who decides, merges and releases; the quality bar; where it hurts.
6. **Their time:** how much it gets, what they want off their plate, what they keep.
7. **The manager's role here:** what to watch, what to raise, what to do alone, the hard limits.

Each answer can open new branches.

## Rounds

The **frontier** is every question whose prerequisites are settled. Ask the whole frontier in one
round, at most about six questions, numbered, each with your recommended answer, worded so "yes"
accepts it:

```
**Q1 · <short title>**: <the question; the fact or contradiction behind it>
➡️ <your recommended answer>
```

Round one challenges what prep found. Every later round recomputes the frontier from the answers.
A fact you need mid-interview goes to a subagent, without blocking the rest. The decisions are
theirs: never fill one in silently. A new initiative has every branch open, and its zero-based
question becomes "should this be under the manager at all, and what should it do there?".

## When the frontier is empty

1. One open round: "What haven't I asked that I should have?" · "Anything to watch, or never
   touch?"
2. Say in five lines what you now understand, and ask them to confirm. Act on nothing before.
3. Show, as diffs, before writing: the charter, the state, the initiative's goal lines in the
   mission (a mission diff: their word decides).
4. Write what they approve, journal one line, commit.
5. Offer at most three follow-ups: tickets, a design session, a skill for anything done by hand
   repeatedly.

The owner can stop at any time: save what's settled, and record the open frontier under "Open
decisions" in the initiative's state, so the next interview resumes there.

## Your fork's own rules
If `overrides/initiative-interview.md` exists in this repo, read it now: it holds this fork's
additions to this skill, and where the two differ, it wins.
