---
id: attention-health
for: manager
title: The Attention panel reports its own failures (attention_health)
---
The owner's Attention panel runs in Herdr, where no agent sees it. Until now, when it couldn't show
the list it said "unknown" there and nobody else knew. Now it writes `attention/.health.json`, and a
new default source, `attention_health`, turns that into lines for you: `attention_down` (important:
"unknown" for two minutes, with the reason), `attention_up` (info: it works again), and
`attention_mod_link` (info: Herdr's `mods/attention` links outside this home, or to a folder that is
gone). The panel and the CLI also check that they are from the same release, and say so plainly
when they aren't.

**When to use it:** whenever one of those lines comes in. Each one's action says what to do: usually
pull this home, then `python3 core/bin/attention.py install-mod` (it relinks the panel and reloads
it), then `python3 core/bin/attention.py install-mod --check` to confirm.

**How to start:**
1. Copy the `attention_down · attention_up · attention_mod_link` section of
   `core/templates/PLAYBOOK.md` into `sources/PLAYBOOK.md` (before `## news`), with your owner's name
   for `{{owner}}`, and commit it.
2. Run `python3 core/bin/attention.py install-mod --check` once. If it doesn't end well, do what it
   says.

**Journal:** `HH:MM [global] news: attention_health: playbook section added; install-mod --check <ok / what was wrong>`.
