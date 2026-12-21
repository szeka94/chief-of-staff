---
id: source-reload
for: both
title: A changed source in sources/ reloads within a minute, without a hub restart
---
The hub's signal watch now checks the files in your home's `sources/` every round (about a
minute). A changed `<name>.py`, its `<name>.toml` or a `_helper.py` there is loaded again, a new
file is loaded, a removed one is dropped, and the hub's log says `reloaded <name>`. The source keeps
its memory, so nothing it already sent comes again. A change that won't load (an import error, a
class that won't build, a name another source has) keeps the old copy running and sends one
`source_reload_failed` line; `source_reloaded` follows once a later change loads. Core's defaults
(`core/sources/`) are framework code and still change only when the hub restarts. A hub started
before this update keeps the old behaviour until its restart (it is "updated under it").

**When to use it:** after fixing or adding a source, don't ask for a hub restart: give it a minute,
then check `.signals/log.jsonl` or `python3 core/bin/signals.py --list`. On `source_reload_failed`,
run `python3 core/bin/signals.py --try <name>`, fix the file, and save it again.

**How to start:** copy the `source_reload_failed · source_reloaded` section of
`core/templates/PLAYBOOK.md` into your `sources/PLAYBOOK.md`, and commit it by path.

**Journal:** `HH:MM [global] news: sources reload in place; playbook section added`.
