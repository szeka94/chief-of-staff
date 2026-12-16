---
id: manager-start
for: manager
title: cos start --manager starts a fresh manager; the window has a Start manager chip
---
`cos start --manager` is the one way to start the manager when none runs: always a fresh session
that loads `session-start`, started in the background, so whoever asked can go away. It does
nothing while the manager runs, or while a start or restart of it is under way. `cos restart
--manager` with no tab left now starts it this way instead of refusing, and the launcher uses it
too. In the Herdr window, the manager chip at the right end of the top bar shows your status, and
offers the owner Start manager when you have gone.

**When to use it:** when the owner asks you to bring the manager back from another session, or a
`restart_failed` line is about the manager: `cos start --manager`, once. Never in a loop: a start
that fails says why in the chip and in `cos start --manager --status`.

**How to start:** nothing to do for you. The chip needs `python3 core/bin/attention.py
install-mod` and `install-layout` once (the launcher runs both on its next start); the owner is
asked about it in the briefing.

**Journal:** `HH:MM [global] news: <what you did>`.
