---
id: specialists-setup
for: both
restart: true
title: A specialist's Set up writes a home's interface; open_agent takes setup
---
A specialist class can ship a setup skill (`[interface] setup = "<skill>"`). Set up opens a tab
`<class>-setup` in an initiative's space that learns the initiative from its folder, asks the
owner the rest, writes the class's interface (`specialists/<class>/interface/`) and runs the check.
It can write only there, has no MCP server but cos, and asks the owner before running anything but
the check. The owner starts it from the window's Specialists list; you start it with
`open_agent(initiative, specialist=<class>, setup=true)`.

**When to use it:** a specialist is refused or listed as Needs setup or Check failed in your
initiative, and its class ships a setup skill. Use it instead of writing the interface by hand.

**How to start:** call `open_agent` with `specialist`, `initiative` and `setup: true` and nothing
else; follow the tab like a worker and close it with `close_agent` when the check passes. An
interface that binds an MCP slot still waits for the owner's click in Attention. The manager
writing a class reads the setup skill part of its `onboard-specialist` skill (copy
`core/templates/onboard-specialist/SKILL.md` over it). You have `setup` after `cos restart`.

- An initiative manager restarts itself at a quiet moment (no worker waiting on it, nothing
  mid-flight): it journals first, then runs `cos restart <its initiative> manager` from its shell
  (or the hub's `restart`) as the last thing in its turn, and ends the turn.
- The manager restarts only after the owner says yes (its tab closes for a few seconds): it asks
  in one line, journals, then runs `cos restart --manager` (or the hub's `restart`) last in its
  turn.

**Journal:** `HH:MM [global] news: read about a specialist's Set up`.
