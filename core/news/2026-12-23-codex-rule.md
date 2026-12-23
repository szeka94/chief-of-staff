---
id: codex-rule
for: manager
title: An initiative can be closed to Codex workers, whole or by path
---
In `bin/projects.toml`, under `[projects.<initiative>]`: `codex = false` refuses every Codex worker
there, `codex_closed = ["app/"]` refuses a push that changes those paths. The hub enforces both, and
neither you nor an initiative manager can approve past them. A mistake in these lines refuses too.

**When to use it:** where a pushed branch alone does something outward, like uploading a build.

**How to start:** add the line; it holds at once for every hub that runs this version.

**Journal:** `HH:MM [global] news: Codex rule per initiative, set for <initiatives>`.
