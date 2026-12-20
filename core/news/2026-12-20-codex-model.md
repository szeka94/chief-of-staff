---
id: codex-model
for: manager
restart: true
title: Change a Codex initiative manager's model from the hub
---
The hub's `set_codex_model` changes the model and reasoning effort a registered Codex initiative
manager uses from its next turn, in the same conversation. Give the initiative, an exact model ID
and an explicit effort. Call it with the initiative alone to read the latest request's result.

**When to use it:** the owner asks for a different model or effort on a Codex initiative manager.
A Claude Code or pi manager is not covered. A Codex session started outside the fleet can use
Codex's own `/model` in its terminal.

**What it needs:** a control socket for that initiative, set by the owner in `manager.toml`:

```toml
[codex_control]
shop = "/absolute/path/to/shop-codex-control.sock"
```

Each key is an initiative name, and its value is the absolute path of that initiative's private
Codex app-server socket. Without an entry the tool refuses and points to `/model`. The hub checks
the registered conversation and Codex's model catalog, waits for the thread to be idle, and reads
the effective settings back. A pending request lasts only as long as your MCP process. Check an
unconfirmed result in Codex before trying again. See "Changing a registered Codex manager's model"
in `docs/design/cos-cli.md`.

**Journal:** `HH:MM [global] news: codex model, <what you did>`.

The tool arrives with a restart. Ask the owner in one line, journal, then run
`cos restart --manager` (or the hub's `restart`) last in your turn.
