---
id: keys-skip-manager
for: manager
title: The next and previous space keys skip the manager's space
---
In the `attention` layout, the keys that go to the next or previous space (Ctrl+A Shift+N/P,
Alt+Shift+N/P, Ctrl+Shift+PageDown/PageUp) now step through the sidebar's Initiatives list in its
order and wrap around, never landing on the manager's space: the owner has a key of its own for
that. Ctrl+A N/P still switch tabs inside a space. `attention.py install-mod` adds the keys under
`layout:attention` (the launcher runs it on every start); a key the owner already bound there stays.

**What changes for you:** nothing to do. If the owner says a space key "does nothing" or shows an
error, check the sidebar is shown: the keys go to the Initiatives list, which is drawn there.

**Journal:** `HH:MM [global] news: <what you did>`.
