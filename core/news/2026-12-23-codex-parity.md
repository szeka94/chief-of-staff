---
id: codex-parity
for: both
title: Codex workers get the skills of Claude workers, and the tools you list
---
A Codex worker now has the same skills as a Claude worker in the same folder. Of the tool servers the
initiative's Claude launcher loads, it gets only the tools named in `codex-tools.toml`, in the initiative's
notes, each server with its environment (`local` or `dev`) and exact address. Without that file it gets none.

`open_agent` with `preview` says what a Codex worker would have compared with a Claude one. A `codex_parity`
line comes once a day when something is wrong or a server has a new tool. For a server nobody decided
about: read what its tools do, then list the ones a worker may call, or give it an empty list to leave it
out. `docs/GUIDE.md`, "Choosing a worker", has the format and what never to list.

After a Codex worker, run nothing in its worktree and open no Claude worker there: scripts, hooks, `.mcp.json`
and `node_modules` are what it left, and files git ignores never show in the pull request. Check its branch
out in a fresh worktree.

**When to use it:** before you open the first Codex worker in an initiative, and when a `codex_parity` line
comes.

**How to start:** restart at a quiet moment. A worker that already runs keeps what it had.

**Journal:** `HH:MM [global] news: Codex workers' skills and tools, from my next restart`.
