---
id: slack-scoping
for: both
title: Slack is scoped per initiative; a client's workspace is read only
---
Once the owner sets it up (manager.toml `[slack]`, initiative.toml `slack`, `cos slack install`), a
hook refuses any Slack tool call outside the session's initiative's workspaces, and any call that
posts or changes something in a `read` workspace, with a one-line reason. The sessions you start
through `cos` and `open_agent` don't see those tools at all.

**When to use it:** when a Slack call is refused, don't try another server or another way: say what
you needed. For a read-only workspace, draft the message for the owner instead of sending it. To
see what a folder's sessions may use: `python3 core/bin/slack-guard.py --home <manager home>
--explain <folder> [mcp__<server>__<tool>]`. When an initiative needs a workspace it lacks, the
owner adds it to its `slack` list (`cos check` after).

**How to start:** nothing to do until the owner turns it on; the manager offers it as a
recommendation.

**Journal:** `HH:MM [global] news: slack-scoping: read`.
