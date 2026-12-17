---
id: pi-folders
for: both
title: Pi agents stay in the folder they were opened in, and protected folders hold everywhere
---
A pi worker whose launcher moves it to another folder no longer starts: `open_agent` names both
folders, and the first message never reaches the model. `protect` takes folders, refused for every tool
and role wherever the agent starts, also for a search from above. `policy.py deny` adds, lists and
removes deny rules. The default git rules no longer reach files outside the agent's folder or run
programs. `explain` answers as a live session would, from the initiative's folder.

**When to use it:** When an initiative's workspace holds private data (exports, dumps, keys) that no agent needs.

**How to start:** The manager runs, for each such folder,
`python3 core/bin/policy.py protect shop --path /srv/shop/dumps --why "copies of customer data"`. Deny rules
written for the same folder can then go: `policy.py deny shop` lists them. An initiative manager sends the
folders to the manager. If `open_agent` says a launcher moved the agent, make the launcher stay in the
folder it is given.

**Journal:** `HH:MM [global] news: protected folders set for <initiatives>`.
