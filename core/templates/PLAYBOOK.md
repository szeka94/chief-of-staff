# Signal playbook

<!-- The fork's own: one section per signal kind its sources send. The `signals` skill reads it on
every wake. Add a section whenever you add a source. -->

Each line the watch prints is `LEVEL [tag] kind: what happened → what to do`. For each kind below:
what it means, what the manager does, and what (if anything) reaches {{owner}}.

## source_down (important) · source_up (info)
Sent by the watch itself: a source failed three polls in a row, or works again.
- **Do:** read the error (`python3 core/bin/signals.py --try <name>` shows it), fix the source if
  it's a code or path problem, or tell {{owner}} in one line if it needs them (a login, a key).
- **Reaches {{owner}}:** only when they must act. `source_up` goes in the briefing.

## owner_command (important, wakes at once)
Sent by `core/bin/for-owner.py`, the pane the `command-for-owner` skill opens, when {{owner}}'s
command has finished or was not run (and why). {{owner}} is waiting on you.
- **Do:** follow the `command-for-owner` skill: read the record the line names, check the command
  did what was needed, hand a fixed command if it failed or never ran, close the pane.
- **Reaches {{owner}}:** at once, in one line: it worked and what happens next, or what's in the way.

## ask_owner · ask_owner_due · ask_owner_closed (info)
Sent by `core/sources/ask_owner.py` (a core default) for the questions in `asks/`: one not asked
yet, one whose snooze has ended (after 3 snoozes the line asks whether to drop it), or one that
closed itself because its answer is recorded. At most two questions a day.
- **Do:** follow the `ask-owner` skill: keep the question for the briefing; map {{owner}}'s reply
  onto `core/bin/ask.py` (an answer: record it, then `done`; "later": `snooze`; "skip": `drop`);
  commit `asks/`.
- **Reaches {{owner}}:** in the briefing, under "Questions for you", each with its recommended
  answer. Never interrupts.

## secrets_no_session (important)
Sent by `core/bin/secret.py` when something needed a secret and there is no login session (one
line per outage, again after an hour).
- **Do:** follow the `ask-owner` skill: open a `command-for-owner` pane with the login command the
  line names (unless one is already open), check `python3 core/bin/secret.py session` once it
  ran, tell whoever was waiting.
- **Reaches {{owner}}:** at once, in one line: "the pane below logs you in to <provider>; press Enter".

## inbox_bad (important)
Sent by the watch itself: a file in `.signals/inbox/` wasn't a signal; it was kept as `<name>.bad`.
- **Do:** read it. If a command was waiting on {{owner}}, its record is in `.signals/for-owner/`
  (newest file): handle that as an `owner_command`. Delete the `.bad` file once dealt with.
- **Reaches {{owner}}:** only if they were waiting on it.

<!-- Copy this block for each kind:

## <kind> (<level>)
Sent by `sources/<file>.py` when <what happened>.
- **Do:** <what the manager does, step by step; what it may do alone>.
- **Reaches {{owner}}:** <never / in the briefing / at once, and in what words>.
-->
