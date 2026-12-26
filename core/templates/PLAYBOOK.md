# Signal playbook

<!-- The home's own: one section per signal kind its sources send. The `signals` skill reads it on
every wake. Add a section whenever you add a source. -->

Each line the watch prints is `LEVEL [tag] kind: what happened → what to do`. For each kind below:
what it means, what the manager does, and what (if anything) reaches {{owner}}.

## source_down (important) · source_up (info)
Sent by the watch itself: a source failed three polls in a row, or works again.
- **Do:** read the error (`python3 core/bin/signals.py --try <name>` shows it), fix the source if
  it's a code or path problem, or tell {{owner}} in one line if it needs them (a login, a key).
- **Reaches {{owner}}:** only when they must act. `source_up` goes in the briefing.

## source_reload_failed (important) · source_reloaded (info)
Sent by the watch itself: a file in `sources/` changed but won't load (it doesn't import, its class
won't build, or it takes another source's name), so the watch keeps running its old copy; or, once
a later change loads, that it runs the new copy. One line per failure, not one per poll.
- **Do:** `python3 core/bin/signals.py --try <name>` shows the error. Fix the file if it is this
  home's work, or tell whoever changed it (the line names the file); saving the fix reloads it.
- **Reaches {{owner}}:** no, unless the fix needs them. `source_reloaded` needs nothing.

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

## Initiative messages in log mode
With `[hub] messages = "log"` in the portfolio manager's `manager.toml`, there are no new
`initiative_inbox` or `initiative_report` lines. Take waiting work and quiet reports with
`read_messages`. Follow the brief or report path in the message. Journal what you did and
use `send` to reply. A `decision` from an initiative manager still goes to Attention.

## initiative_report (important: escalation, decision · info: report)
The manager's side of initiative managers. Sent by `core/sources/initiative_reports.py` (a core
default) for each new entry in the `outbox/` of an initiative that has an initiative manager
(`initiatives/<i>/manager.toml` with `kind = "initiative"`). The line names the entry's kind, its
title and its file; the tag is the initiative. An entry the hub has already put into this session
(a `<channel source="cos">` message) raises no line. Reports are the initiative managers' event
stream, low priority: the hub never pushes one, so they arrive only here, riding along with the next
wake or briefing (alone, a report waits 8 hours).
- **Do:** read the file. `escalation`: act within your authority, or bring it to {{owner}}.
  `decision`: keep it for the briefing with the recommendation. It is in {{owner}}'s Attention list
  too (`attention_decisions`): when they answer there, it goes back by itself; when they answer you
  in chat, record it with the hub's `answer` (the item's id, from the hub's `attention`, which
  lists every item, or `core/bin/attention.py list`), which sends it back and takes it off the
  list. `report`: fold it into the picture (one journal line for the batch is enough); act on one
  only when it changes what you'd do. The initiative manager keeps the initiative's `state.md`. An
  unreadable entry: read it as it is, and say how to fix its format.
- **Reaches {{owner}}:** escalations they must act on, at once; decisions in the briefing; reports
  only when they change {{owner}}'s plans.

## initiative_silent (important) · initiative_blocked (important) · initiative_unreadable (important) · initiative_back (info)
The manager's side. Sent by `core/sources/initiative_watchdog.py` (a core default) when an
initiative manager has written nothing (outbox and journal, or outgoing log messages, reports and
journal in log mode) for `[instance] initiative_silent_after`
seconds and its session isn't working (idle, waiting on a person, or gone), and again when it
writes once more. A session at rest is reported only when something waits for it; the line says what.
One that was reported and then ends is reported again. `initiative_unreadable`: a file in its home is broken, so it can't be
checked; put that file right.
`initiative_blocked`: its session has waited at a prompt for 15 minutes; it wakes you at once.
- **Do:** read its screen (`hc read <address>`): a permission prompt or a question is {{owner}}'s
  call; a dead session is started again as the first tab of the initiative's space. Until
  `initiative_back`, the initiative's signals are yours.
- **Reaches {{owner}}:** only when they must act (a prompt in its tab), in one line.

## hub_outdated (important)
The manager's side. Dropped by `cos hub-check` when the framework was updated under an initiative manager's hub, and
it hasn't restarted a day after it was asked for the second time. It comes once; nobody asks it again.
- **Do:** look at its tab (`hc read <address>`). When nothing is mid-flight there, restart it: `cos restart
  <initiative> manager`. When it had a reason to wait, journal it and look again later.
- **Reaches {{owner}}:** no.

## stack_unattended (important) · stack_attended (info)
The manager's side. Sent by `core/sources/initiative_stack.py` (a core default) for an initiative
whose space its stack builds (`space_by`): the stack runs and its initiative manager doesn't. It
was seen running and ended (a pane or tab closed on it, a crash), or the stack has run 10 minutes
without one. `stack_attended` when that is over: it runs again, or the stack stopped too.
- **Do:** start it again: `cos run <initiative> manager --light` (only the manager; the stack stays
  as it is). If {{owner}} stopped it on purpose and wants the stack alone, journal that and let it
  be. Anything they had typed to it may be lost: say so when you tell them.
- **Reaches {{owner}}:** one line, when it couldn't be started again or something they typed to it
  was lost.

## initiative_inbox (important)
The initiative manager's side. Sent by `core/sources/initiative_inbox.py` (a core default, only in
an initiative manager's home) for each new file the manager drops in its `inbox/`: a `task` or a
`ticket`. An entry the hub has already put into this session (a `<channel source="cos">` message)
raises no line.
- **Do:** read it. A ticket: file it on the board in the board's own format. A task: do it, or say
  why not with the hub's `send`. Journal what became of it.
- **Reaches {{owner}}:** through `send` to the manager, when it needs them.

## undelivered (important)
Sent by `core/sources/undelivered.py` (a core default, in both homes) for each agent whose messages to this
manager haven't reached its session after three minutes, with their number. The sender was told only
that they are queued.
- **Do:** call `read_messages`, which shows them whole, and handle them like any message. It says when more
  wait: call it again. More than one from the same agent: something is wrong with its hub, so read it with `read_agent` and say so with `feedback`.
- **Reaches {{owner}}:** only through what the message itself needs.

## feedback_new (important)
Sent by `core/sources/feedback_new.py` (a core default, in the manager's home and in every
initiative manager's) once for each new record in the private feedback history, which an agent's
`feedback` (or `cos-mcp.py feedback`) writes. Feedback is usually {{owner}} speaking through an
agent, so it is acted on the same hour. The line gives the record's id, the agent, its role and
initiative (and who relayed it), then the words, cut to one line; the action ends with the
record's file, which holds the whole text. The manager gets every record; an initiative manager
gets its own initiative's agents'. No one gets a record it filed itself.
- **Do:** read the whole text when the line cut it. Manager: act on it, or route it (a task to the
  initiative manager or the framework initiative, with the id); when the line says the
  initiative's manager has it too, leave the fix to that one unless it isn't running, and check it
  was handled. Initiative manager: act on it within your initiative, or `send` it to the manager
  when it isn't yours to fix; tell the manager what you did. Journal the id and what became of it.
  Doctor still investigates every record, as before; its report comes later and doesn't wait on you.
- **Reaches {{owner}}:** at once, in one line from the manager: what they said (through which agent)
  and what is being done about it.

## attention_down (important) · attention_up (info) · attention_mod_link (info)
Sent by `core/sources/attention_health.py` (a core default, manager's home only). {{owner}}'s
Attention panel runs in Herdr, where no agent sees it; when it can't show the list it says
"unknown" there and writes `attention/.health.json`. `attention_down`: it has said so for two
minutes (the line gives its reason: the panel and the CLI are from different releases, the CLI
fails, the queue can't be read). `attention_up`: it works again. `attention_mod_link`: Herdr's
`mods/attention` links outside this home (a checkout someone is working on) or to a folder that
is gone.
- **Do:** what the line's action says. `python3 core/bin/attention.py install-mod --check` shows
  where the mod links, whether the versions agree and what the panel last said. Versions that
  differ: pull this home, then `python3 core/bin/attention.py install-mod` (it relinks and reloads
  the panel). A link elsewhere: the same `install-mod`, unless an agent has told you it is trying
  the panel right now (a link into a checkout should last only that long). Anything else:
  `python3 core/bin/attention.py list --json` shows the CLI's own error.
- **Reaches {{owner}}:** `attention_down` at once, in one line ("your Attention list isn't showing:
  <reason>; fixing it" or what they must do), and the open items from `attention.py list` in the
  meantime. `attention_up` and `attention_mod_link` only in the briefing, if at all.

## attention_pending (important)
Sent by `core/sources/attention_pending.py` (a core default, manager's home only). Every answer
{{owner}} gives in Attention goes to the item's initiative manager (to you, for an item of no
initiative); when that one isn't running, it comes to you at once, and when neither of you runs,
it waits in `attention/pending/` for the first of you to start. This line says one has waited 15
minutes nobody took: the item, for whom, and whether it runs.
- **Do:** what the line's action says: follow the `attention-answer` skill yourself for that answer
  (for an initiative manager that isn't running, its step 2: do it when it is yours, or start that
  initiative manager with it), then delete the pending file the line names.
- **Reaches {{owner}}:** only if the answer can't be acted on (in the briefing, one line).

## news (info)
Sent by `core/sources/news.py` (a core default, in the manager's home and in every initiative
manager's) once for each release note in `core/news/` that is for this home: a release changed how
you work (a new hub tool, a new skill, a new way to do something). The line names the note.
- **Do:** read the note and follow it: it says what's new, when to use it, how to start, and what to
  journal. A note that brings a hub tool needs `cos restart`; its rules are in the note (an
  initiative manager at a quiet moment, journaling first; the manager only after {{owner}} says yes).
- **Reaches {{owner}}:** only what the note says to tell them, in the briefing; a restart of the
  manager, as a one-line question first.

## attention_dispatcher (important)
Dropped by `core/lib/dispatch.py` when Attention's decision dispatcher (`manager.toml`'s
`[attention] dispatcher`) is unknown, doesn't load, fails, or returns a routing that isn't valid.
Every item goes to {{owner}} meanwhile (nothing is lost); said once until the problem changes.
- **Do:** read the problem in the line. A name or file of yours: fix `manager.toml` or
  `dispatchers/<name>.py` (`docs/design/attention-dispatch.md`), or set it back to `passthrough`.
- **Reaches {{owner}}:** in the briefing, in one line, if they chose that dispatcher: it is off
  until fixed, and their items come to them meanwhile.

## still_open (important, wakes at once)
Dropped by `cos restart` into the restarted session's own watch when something else ran in its old tab,
usually the pane with a command for {{owner}}. That tab stays open as `<name> · still open`.
- **Do:** open nothing again: the command still waits there. Where you told {{owner}} to look beside
  you (an Attention item, chat), name that tab. Its result comes as `owner_command`, as before.
- **Reaches {{owner}}:** only through that corrected item.

## restart_failed (important)
Dropped by `cos restart` (`core/bin/cos.py`) when the tab it restarted runs no Claude Code a minute
later, neither on its conversation nor started afresh: an initiative manager (tagged with its
initiative) or the manager is down. The line says why and the tab's last lines.
- **Do:** read its tab (`hc read <address>`) if the line's reason isn't enough, then run the action
  once (`cos run <i> manager`; for the manager, `cos start --manager`). A launcher that only refuses `--resume` never gets here (cos already
  started it afresh): this one failed a fresh start too, so if `cos run` fails as well the launcher
  is broken: don't loop on it.
- **Reaches {{owner}}:** in the briefing when `cos run` brought it back; at once, in one line with what
  the tab shows, when it didn't (a broken launcher is theirs to fix).

## loop_waiting (important) · loop_off (important) · loop_back (info)
Sent by the initiative manager's `initiative_loops` source only for processes in its
`initiative.toml` `[loops]` table. A loop is waiting on startup or a gate, stopped unexpectedly,
or running again after a problem. A stack that is down, a disabled process, and a last log line
with `[stop]` are intended stops, not outages. The source never starts or stops a loop.
- **Do:** check the stack and the loop's last log line. For `loop_waiting`, check the gate if there
  is one; for `loop_off`, find out why the process exited. Act within your authority; send a
  blocker that needs help to the manager. For `loop_back`, record the recovery in the briefing.
- **Reaches {{owner}}:** through the manager, only when they must act.

## board_claims (important, info when nothing was ever approved)
The manager's side, within minutes and then once a day until it is put right. An initiative's `[board]` isn't the one
{{owner}} approved, is gone or can't be read, or claims a project id or name that another initiative claims too. Or its folder
overlaps one approved for another. Writes on a changed board ask {{owner}} meanwhile. A line
without an initiative says that `boards.json` changed: right after {{owner}} approved it is expected, else an agent did.
- **Do:** find out who changed it and why. Put it back, or hand {{owner}} `cos board approve` (the
  `command-for-owner` skill) and say what is new.
- **Reaches {{owner}}:** when a change is wanted, with that command; otherwise in the briefing.

<!-- Copy this block for each kind:

## <kind> (<level>)
Sent by `sources/<file>.py` when <what happened>.
- **Do:** <what the manager does, step by step; what it may do alone>.
- **Reaches {{owner}}:** <never / in the briefing / at once, and in what words>.
-->
