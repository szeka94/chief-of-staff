---
id: codex-start
for: both
title: Codex workers take a reasoning effort, and preview checks the CLI
---
`open_agent` with `harness: "codex"` takes `effort` (for example `"medium"`) beside `model`. A Codex
that is too old, a model it doesn't offer or an effort the model doesn't have is refused before a
tab opens, and `preview: true` says so too.

**When to use it:** when the owner asks for a Codex worker at a given effort. If the `codex` on PATH
is refused as too old, set `[codex] command` in the manager's `manager.toml` to a newer one's full
path (that file is the manager's: an initiative manager sends it a report).

**How to start:** nothing to do now. It comes with your next restart, so don't restart for it unless
you are about to open a Codex worker.

**Journal:** `HH:MM [global] news: Codex effort option, from my next restart`.
