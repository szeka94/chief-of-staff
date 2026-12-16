---
name: herdr-mod
description: Change, fix or try one of the framework's Herdr mods (core/herdr - the Attention panel, the chat window, its toggle and pane header, the doc viewer) without breaking the owner's live window. Use before editing anything under core/herdr, and when a mod shows an error, draws wrong or stops updating.
---

# Change a Herdr mod

A mod under `core/herdr/<mod>` is linked into `~/.config/herdr-app/mods/`, and Herdr reloads it the
moment a file is saved. In an installed manager's home, that is the owner's window.

1. **Where to edit.** In a clone or worktree, never the manager's home. To see your code live
   without touching the owner's copy, run it under another name (CONTRIBUTING.md, "Trying a Herdr
   mod live": `mods/<mod>-dev`, plain shells standing in for agents, a hub spool of your own).
2. **Read before writing.** `core/herdr/CLAUDE.md` (tests, install), the mod's design doc
   (`docs/design/chat.md` or `attention.md`), and in `~/.config/herdr-app/AGENTS.md` the sections
   "Mods", "UI" and "The `herdr` module"; `herdr.d.ts` and `gpui-kit.d.ts` there are the API.
3. **Check every save.** `herdr-app check <mod folder>`, then the node harness tests
   (`python3 -m pytest -q core/tests/test_chat_mod.py`, or the mod's own `test_*`).
4. **See it.** In your dev copy: `herdr-app status` (its `errors`), `herdr-app shot`, and
   `cos logs --only-herdr --since 10m` for terminal events and window errors.
5. **CLI changed?** Raise `PROTOCOL` in the mod and its CLI together.
6. **Before you stop.** Relink from the manager's home (`python3 <home>/core/bin/chat.py install-mod`
   or `attention.py install-mod`), then `install-mod --check`, `herdr-app status` with no errors, and
   a `herdr-app shot` that shows the mod. Never remove a folder a link still points into.

## Your fork's own rules
If `overrides/herdr-mod.md` exists in this repo, read it now: it holds this fork's additions to this
skill, and where the two differ, it wins.
