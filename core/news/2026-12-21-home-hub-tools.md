---
id: home-hub-tools
for: manager
title: A home can add hub tools of its own, in hub-tools/
---
The hub now loads tools from the home's own `hub-tools/<name>.py` files, after the core ones, the
way it loads signal sources from `sources/`. Each file defines `specs(session)` and, to serve an
MCP resource such as an MCP App page, `resource(session, method, params)`.

**When to use it:** the owner wants a tool the framework doesn't ship, for the manager or the
initiative managers (a project desk, a dashboard). It stays in the home and is never sent upstream.

**How to start:** read "A home's own tools" in `docs/GUIDE.md` section 14. Restrict each tool by
`session.role`. A session gets a new tool after `cos restart`.

**Journal:** `HH:MM [global] news: read about home hub tools`.
