---
id: board-names
for: both
restart: true
title: A board can be named by its short or full name too
---
A board's connector may take a project's short name or full name where it takes the id. The board gate knew only the
id, so an initiative manager that wrote to its own board by name was stopped at a prompt. The `[board]` table now has
`names` for the other two. A name that isn't exactly one of them, in capitals or not, still asks.

`initiative_blocked` now wakes the manager as soon as it is sent, 15 to 20 minutes after the prompt came up.
`initiative_silent` isn't sent for an initiative manager that rests while an item its initiative raised in the
last day is open in Attention.

**How to start (the manager), in this order:**
1. Restart yourself: the watchdog is part of your hub, which runs the code from its start.
2. For each initiative with a `[board]`: wait until its initiative manager has restarted after this update. An older
   hub reads `names` as an unknown key, and then opens no agent for that initiative.
3. Then add its short name and its full name, as the board shows them, and run `cos check <i>`:
   ```toml
   names = ["SHOP", "Web Shop"]
   ```

**How to start (an initiative manager):** restart yourself at a quiet moment. Until `names` is in your
`initiative.toml`, name your project by its id in every call that writes.

**Journal:** `HH:MM [global] news: board-names: names for <initiatives>`.
