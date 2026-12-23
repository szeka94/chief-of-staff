---
id: codex-ticket
for: both
title: A Codex worker can read, comment on and move its own ticket
---
`open_agent` with harness `codex` takes `ticket`, like `SHOP-12`. The worker then has a `ticket` tool for that
one ticket: read it with its comments, comment, and move it to In Progress, In Review or Needs Info. It reaches
nothing else on the board. A resumed worker keeps its ticket.

It needs `[board]` in the initiative's `initiative.toml`, with the project, and in `tools` the server that the
launcher loads: `mcp__<server>__*`. A ticket that can't be read is refused before a tab opens.

**When to use it:** each time you open a Codex worker for a ticket. Don't copy the ticket into the brief.

**How to start:** restart at a quiet moment. A session that goes on after its restart may
still show `open_agent` without `ticket`: give it anyway, it works.

**Journal:** `HH:MM [global] news: ticket for Codex workers, from my next restart`.
