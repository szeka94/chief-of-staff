---
id: owner-profile
for: both
title: Owner preferences have one home
---
When the home has `owner.toml`, the hub gives new sessions the owner's name, language and
current time zone. Only the manager and initiative managers get the company and daily tools.
Keep these preferences out of missions and briefs.

**When to use it:** When the owner wants to record or correct a preference. An existing home
without the file works as before.

**How to start:** In the manager's home, use `cos profile init` to create the file if missing,
and `cos profile show` to see it and the inferred zone. Ask the owner for missing preferences,
not for their time zone. Use `cos profile set language "<language>"` to record the answer.
`cos profile set tools '["mail", "chat"]'` also makes a connect ask for each tool. Bring those
asks up in briefings like other asks and close each when its source is in place.

**Journal:** `HH:MM [global] news: owner preferences are read from owner.toml`.
