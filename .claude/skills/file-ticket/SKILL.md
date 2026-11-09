---
name: file-ticket
description: File a ticket on the right initiative's board, in that board's own format. Use whenever a ticket is to be created, or made ready for an agent to pick up, for any initiative under the manager.
---

# File a ticket

Each initiative owns its ticket conventions, in its own repo or charter. You never keep a copy;
you read theirs each time.

1. **Pick the initiative.** The work's subject decides it, not where you heard of it. A meeting
   can produce tickets for two boards: split them. If it's genuinely unclear, ask the owner one
   line, with your recommendation.
2. **Read its charter** (`initiatives/<i>/charter.md`): the board, and where its ticket
   conventions live (often a ticket skill in its repo, e.g. `.claude/skills/<name>/SKILL.md`).
3. **Read those conventions as a file** and follow them exactly: ids, states, labels, cycles,
   format, assignee, and when a ticket counts as ready for an agent. Read, don't load: from the
   manager's folder a project's skill wouldn't load, and reading keeps one source of truth.
4. **Dedupe:** search the board for the topic before creating. If it exists, add your context as
   a comment instead.
5. **Write it:**
   - **Title:** topic first.
   - **Body:** the context you gathered (facts looked up through a subagent, links, the decision
     behind it), so whoever picks it up needs nothing from this conversation.
   - **Ready for an agent** only when it's well specified and has no open decision. An open
     decision goes to the owner first.
6. **Journal** `HH:MM [<i>] filed <TICKET-n> <topic>`, and tell the owner one line: topic first,
   number in parentheses.

**No conventions written down for that board?** Say so, file it minimally (title, context,
assignee the owner, backlog), and offer the owner a ticket skill for that initiative.

## Your fork's own rules
If `overrides/file-ticket.md` exists in this repo, read it now: it holds this fork's additions to
this skill, and where the two differ, it wins.
