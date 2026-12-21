# Design: Attention, the things that need you, in Herdr

A design record: what Attention is, the item format, and the decisions behind it. The guide
(section 15) says how to use it.

## Status

The Attention panel and raise, answer, relay and Discuss flows are built. Discuss was tried in
Herdr with throwaway shells; running the demo's Attention beat in a live window still waits
for the owner on a display.

## Why

Agents need the owner for a handful of things: review a design, allow a merge, look at an error a
log turned up, answer a question. Today each one is a line in a chat, and the owner finds it only
by reading every tab. Attention is one list of those things: an agent puts an item in it, the owner
sees the list in Herdr, opens an item beside it, reads it, answers it there, or talks it over with
the agent that raised it.

## What the owner sees

1. **The section**, always on, in the `attention` layout (below): a part of the left sidebar,
   under the Initiatives (the sidebar's Manager block and Initiatives list: "The sidebar", below),
   drawn like Herdr's own lists. Its heading says "Attention" and
   how many items are open, with a dot that is red while any are. Below it, the items grouped by
   initiative, the group with the newest item first; a click on a group's name folds it (each
   group's fold is remembered). Each row is the item's kind, its title and when it was last updated (a time today, a date before). The row of the
   item the pane shows is highlighted. In a folded sidebar (a rail) it is the dot and the count. The
   command palette's "Attention" opens the pane on the newest item, or closes it. (Earlier releases
   had a column of the items at the right of the window, then a button at the top right that
   showed an Attention tab. The owner wanted the list where Agents were, and the item beside the
   work they are doing, not in a tab of its own. The Agents list has gone since: what needs the
   owner comes here.)
2. **Every item, everywhere.** The section shows every open item in every space and counts them
   all. (A release scoped the views to the shown initiative's space; the owner wanted to see
   everything. `list` still accepts that release's `--space`/`--all` and ignores them, so a panel
   of that release running from memory keeps working until it is reloaded.)
3. **Colours.** Each group, and the item's header badge, is in its initiative's colour: its
   space's in the sidebar (Herdr's shared `space.colors`), so they match; an initiative with no open
   space gets one of the same six colours from its name. The kind is a badge of its own colour.
4. **The Attention pane.** A click on an item opens it in a split of the tab shown: right of the
   focused pane, 45 % of its width (then resizable). Never a tab of its own, and one at a time: a
   pane open in another tab is closed first. With a pane open in the tab shown, a click shows that
   item in it instead. Its top bar says which item of how many, with ‹ › to go through them and ×
   to close it. It shows one item; the list is the section's, and goes in the section's order
   (`list` gives the items in it).
5. **It moves on, and closes when nothing is left.** After Submit or Drop it shows the next item
   in the section's order (the one after it that is still open, else the first). It does the same
   when the item it shows leaves the list another way (answered in chat, dropped elsewhere, decided by
   the dispatcher) while the pane is idle, or when none is shown. When nothing is left it closes,
   as its × would: an agent Discuss put below goes home, a resumed one or an assistant is closed.
   Never over something typed: when the note or a typed answer would be lost, the item stays,
   marked "answered elsewhere", with one button to the next item (or Close). An empty queue never
   leaves an empty pane: the palette's toggle doesn't open one, and a pane drawn with nothing to
   show closes. "Nothing needs you" is the section's empty state.
6. **The item.** A header (kind, initiative, who raised it, when: date, time and how long ago, and
   when it was last updated); what it is about, what to
   decide, the recommendation; the options and questions as buttons (one row per question) and a
   free-text box where the item allows one; the item's Markdown body, rendered; the file it points
   at, below (Markdown rendered, HTML as text, code highlighted, a log as its last lines with the
   ones that matter marked). A leading front-matter block (`---` … `---`) is never rendered: as
   Markdown it would be a heading of its fields. When the body is the file's text (a decision's),
   the file shows only its path and "open". A web address anywhere in the item opens in the
   browser when clicked (`show` makes a bare one a link; a link to anything else, a file path say,
   does nothing). Three buttons: **Submit**, **Discuss**, **Drop**. An error with neither options
   nor questions asks for something to be done, not for an answer: they read **Done** (the note is
   optional; with none, `check_answer` records "Done."), **Discuss**, **Dismiss**.
7. **Discuss** puts the conversation below the item, as a horizontal split inside the pane's
   column: the item on top, the agent below, the pane on the left untouched. When the agent that
   raised it is still running, its terminal moves there, focused, so the owner types to it at once,
   and the hub tells it which item it is (id and key), that it changes the item by raising it again
   with the same key, and that it answers nothing for the owner (once: Discuss again on the same
   item, while it is there, tells it nothing new). Its pane's name warns: "<its tab> ·
   closing ends it; End sends it back". **End** (the Discuss button while it is open), the key
   command `close`, answering or dropping that item, another item's Discuss, or closing the pane
   send it back to its own tab, with that tab's name and place. When it is already in the tab
   shown (the owner is in an initiative manager's tab and discusses that manager's item), it stays
   where it is and is focused, and the item says so. When its initiative manager raised it (an
   outbox decision too) and runs under another id now (it restarted), that one is told and moved
   the same way. When that initiative manager is down, it is **started light** ("Starting a
   stopped initiative manager", below) and comes below once it runs. When any other agent that
   raised it has ended, its conversation is resumed where it stopped, below the item:
   `<launcher> --resume <session id>` with the hub, in the folder it ran in; End (or any of the
   above) closes that terminal. When there is nobody to move or resume (the item was made from a
   file, raised without the hub, its agent ended without a session id, or its launcher refuses
   `--resume`), an **assistant** briefed on the item starts there instead, in the item's
   initiative ("The assistant", below); the next Discuss resumes it.
8. **The item changes as they talk.** The queue folder is watched: when the agent raises the item
   again, the pane reads it again at once and says so, keeping the choice, the answers and what
   was typed where they still fit.
9. If the queue can't be read, the section and the pane say "unknown", never "all clear".

## How an agent raises one

Any agent with the hub calls the hub tool `raise`:

| field          | required | what |
|----------------|----------|------|
| key            | yes | stable, `a-z0-9-`, at most 64: the same key again updates the item |
| title          | yes | one line, at most 120 characters |
| kind           | yes | review, approve, merge, error, question or decision |
| about          | yes | what it is about, a few sentences |
| decide         | yes | what the owner has to decide |
| recommendation | no  | what the agent recommends, and why |
| options        | no  | the answers to the main decision (at most 8), shown as buttons |
| questions      | no  | more questions: each `{id, text, options, free}`; `free`: a typed answer is allowed |
| file           | no  | an absolute path to the file it points at; it must exist |
| body           | no  | Markdown: the expanded view |

The hub checks it and refuses, saying why, when something is wrong: an unknown kind, a key that
isn't a slug, a question with no options that allows no typed answer, a file that isn't there. It
writes the item file and records who raised it: the agent's id, role, initiative, folder, its
Claude Code session id (`CLAUDE_CODE_SESSION_ID`, in the hub server's environment) and the hub home
it runs with. The agent never writes the item file, or any HTML.

**The same key updates the item.** An item is named by the raiser's scope (its initiative,
`manager` for the manager, `other` outside every initiative) and its key: `shop.pricing-page`. A
second `raise` with that key replaces the open item's fields and keeps when it was first raised;
a key whose item was answered opens a new one.

## How an answer comes back

One code path, `core/lib/attention.py`'s `respond()`, used by:

- the panel, through `core/bin/attention.py answer|drop <id>` (JSON on stdin);
- the hub tool `answer`, for an agent recording an answer the owner gave in chat (the manager: any
  item; an initiative manager: its initiative's; any other agent: the items it raised);
- the decision dispatcher, for an item it decides instead of the owner
  ([attention-dispatch.md](attention-dispatch.md)).

The same checks whichever way it comes: the choice is one of the options, each question is
answered with one of its options or, where it allows one, typed text. Then:

1. the answer is written into the item (front matter, and an `## Answer` section in the body);
2. the item moves to `attention/closed/`, so it leaves the list;
3. the hub sends the answer to a manager, as a message from `owner` (kind `answer`, or `dropped`),
   never straight to the agent that raised it: to the item's initiative manager when its
   initiative has one (`initiatives/<i>/manager.toml`), else to the manager (an item of no
   initiative, the manager's own, or one of an initiative without an initiative manager). When
   that initiative manager isn't running and the manager is, it goes to the manager now, saying
   whose it is (below). The message names the agent that raised it (its id and what it is,
   whether it runs now, its session id) and the item (its id, key and closed file), and says what
   to do: relay it, act on it when that manager raised it, or nothing to relay when the raiser
   recorded it itself;
4. that manager follows the `attention-answer` skill: it relays the answer with `send` while the
   raiser runs; when it has ended, resumes it (`attention.py resume <id>`, the raiser's
   conversation in a new tab of its initiative's space, with the hub, as Discuss resumes one) when
   the work needs its context, else briefs a new worker or does it itself; and journals it.

An answer the manager recorded itself (`answer` from chat) isn't sent back to it: the tool's reply
says to relay it. The item records whom it went to (`sent_to`) and when it reached that manager
(`delivered`).

**The initiative manager isn't running: the manager, now.** After a reboot nothing runs, and an
answer that waited for its initiative manager waited for nothing. So when the item's initiative
manager isn't running and the manager is, `respond()` sends it to the manager at once, nothing in
`pending/`. The message says it is for that initiative's manager, which isn't running (`sent_to`
says so too), and its todo line says which case it looks like, where the item can tell:

- the raiser runs: the manager relays it, as for any answer;
- a drop: nothing to start;
- a merge, an approve (a permission the agent asked for), an outbox decision, or an item the
  initiative manager raised itself: work for that initiative manager, so the manager starts it with
  the task (`cos run <i> manager`, or the hub's `start`) and sends it the answer once it runs;
- anything else: the manager decides. Its own work (file a ticket, tell an agent, a small action)
  it does; work that needs the initiative manager, it starts it with the answer.

The answer itself is never changed; the `attention-answer` skill has the manager's side. A manager
that recorded the answer itself from chat isn't sent it: the tool's reply says to act on it.

**Never lost.** When nobody can take it (neither that manager nor, for an initiative's item, the
manager is running, or Herdr can't be read), the answer waits in `attention/pending/`, one small
JSON file each (`{for, initiative, item, queued}`, named so that the names sort oldest first). The
hub server of a manager's session (cos-mcp, `--home` its home, so it knows its role) looks there on
each pass once the session has started (after `notifications/initialized`): it claims each of its
own by a rename, puts the message in its own mailbox in the spool (built then, so "running now" is
fresh), notes `sent_to` and `delivered` in the item, and deletes the file; its next pass pushes
them in through the channel, which wakes the session. The manager's hub also takes the answers kept
for an initiative manager that isn't running, with the message above: so of the two, the first to
start gets it. Each such answer is looked at once: Herdr says whether its initiative manager runs;
if it does, the manager's hub leaves it to that one's own hub and doesn't look again (when Herdr
can't tell, it looks again next pass). The claim by rename makes one of two hubs that reach for it
together win, and a ledger entry in the spool, named by the pending file, makes each one go in
once even if a server dies halfway. The `attention_pending` source (manager's home) is the
backstop: an important line, once per answer, when one has waited 15 minutes, saying whether its
manager runs and what to do.

**Only the panel is the owner.** The CLI's `answer` and `drop` are the panel's only with its token
(`--panel-token`, checked as for the relayed prompts): then `answered_via` is `panel` and
`decided_by` the owner. Without it they are a shell's: `answered_via` `cli`, `decided_by` "a shell
(attention.py)" or the name `--by` gives (never the owner), and the message, the item's body and
the hub's `attention` say who decided, not "the owner". (Found when the manager dropped an item
from its shell and the answer came back as the owner's.) An answer recorded from chat (the hub's
`answer`) is the owner's, as before: the agent records what the owner said.

## Permission prompts: the owner's click answers Claude Code

An answer in Attention reaches an agent as a hub message. Claude Code trusts one like the owner's
words only when it arrives while the session is idle: one that arrives while it works comes with
"This is NOT from your user", and the auto-mode check then refuses what it approved (a merge, say).
No setting changes that. What Claude Code does offer is the **permission relay** of its channels
(code.claude.com/docs, channels-reference, "Relay permission prompts"), and the hub uses it, so the
owner's click answers the harness's own prompt.

1. **The capability.** A session's hub on the channel (`--channel`) declares
   `experimental["claude/channel/permission"]: {}` beside `claude/channel`, unless
   `manager.toml`'s `[attention] relay` is an empty list: then it declares nothing, and Claude
   Code relays nothing. Claude Code sends it every permission prompt of that session as
   `notifications/claude/channel/permission_request` (`request_id`, five letters a-z without l;
   `tool_name`; `description`; `input_preview`, the call as display text).
2. **Which prompts.** Only those a rule in `[attention] relay` matches (`attention.relay_match`;
   the default is `["Bash(gh pr merge *)"]`). Any other raises nothing, and its prompt stays in
   the terminal only, as before. Below, "Matching".
3. **The item.** The hub raises it (`attention.raise_relay`), as an item of the agent whose
   session it is: key `permission-<request_id>`, kind `approve`, title "Allow <tool>: <what>", the
   call in a code block, options Allow and Deny, and `relay` (`request_id`, the hub's pid, its
   terminal). It doesn't pass the decision dispatcher, and no agent can raise or update a
   `permission-` key.
4. **The answer.** The panel's Submit (Allow or Deny) or Drop (Deny) runs `attention.py answer|drop
   --panel-token <token>`. `respond()` sees `relay` and goes its own way (`answer_relay`): it
   refuses without the panel's token, closes the item (`sent_to` says the verdict), and writes the
   verdict for that hub only, `<spool>/verdicts/<pid>/<request_id>.json`, with an HMAC of the
   token over pid, request and verdict. Nothing goes to a manager: the agent gets the answer
   itself, as the tool running or being refused.
5. **The verdict.** That hub's next pass (once a second) claims the file, checks the HMAC and that
   it issued the request, and sends `notifications/claude/channel/permission` (`request_id`,
   `behavior: allow|deny`), once: the request is forgotten as it is sent. A file that fails a
   check is deleted, unsent.
6. **Answered elsewhere.** Claude Code doesn't tell the channel when the prompt is answered in the
   terminal (that answer wins; a later verdict is dropped). So the hub watches its own terminal in
   Herdr: once it has been `blocked` (on a dialog) and then isn't, two passes in a row, the item is
   withdrawn (dropped, by `hub`, "Answered in the agent's terminal."). An item whose terminal Herdr
   never showed blocked stays until the session ends. When the hub ends (the session closed), it
   withdraws its items; a hub that died without doing so is swept by the next hub to start, with
   the verdicts nobody will send.
7. **One click, not two.** When the call is `gh pr merge <N>` (Bash) and the same agent has one
   open `merge` item naming that PR (`#N`, `/pull/N`, "PR N" in its title, about, decide or body),
   the prompt's item takes its place: its title, about, recommendation and body, the call on top,
   `replaces` naming it. The merge item is closed as dropped, `answered_via: replaced`, sent to
   nobody. So an agent raises "Merge PR #N?" and runs the merge at once: the owner clicks Allow
   once. If it waits for the merge item's answer first, the owner answers it, then Allows the
   prompt. While the prompt waits, the session does nothing else; its messages wait.

**A dialog nothing relays.** Any other prompt, and a question (AskUserQuestion), shows only in
the agent's terminal, and the window has no Agents list to show it "blocked". So every agent's hub
(on the channel or not) also watches its own Herdr status (`Relay.waiting_pass`, at most every 5 s):

- `blocked` for a minute (`WAIT`), with no prompt of its own relayed here and no pi permission
  request of its own open, raises one item (`attention.raise_waiting`): key `waiting-<terminal>`,
  kind `question`, title "<agent> is waiting on you in its terminal", no options, the last 40 lines
  of its screen in the body, and `waiting` (the hub's pid, its terminal). Idle at its prompt is
  not blocked: nothing is raised for an agent waiting for its next message.
- **Discuss** puts its terminal below the item, where the owner answers the dialog; the agent is
  told nothing (as for a relayed prompt).
- Not blocked two looks in a row, it is withdrawn ("Answered in the agent's terminal."); its
  session ending withdraws it, and a hub that died is swept by the next to start.
- The owner's Submit or Drop closes it and tells nobody (`answer_waiting`): the agent waits for its
  terminal, not for an answer here. It isn't raised again until the agent has moved on.

**Switching it on for an agent.** Nothing reaches the relay unless Claude Code prompts, and the
prompt matches `relay`. In auto
mode, almost nothing prompts: the classifier decides. An `ask` rule makes a real prompt, which
auto mode still shows ("Tools matched by an explicit ask rule" are never auto-approved, in any
mode: permission-modes), and an ask rule wins over an allow. For merges:
`{"permissions": {"ask": ["Bash(gh pr merge *)"]}}` in that agent's settings (an initiative
manager's: `initiatives/<i>/.claude/settings.json`). A compound command prompts when any of its
parts matches an ask rule. The docs say the relay "covers tool-use approvals like Bash, Write, and
Edit"; they don't say in so many words that an ask-rule prompt in auto mode is relayed. The first
real merge after this ships shows it; if it isn't, the prompt is still in the terminal, as before.

**Matching.** `[attention] relay` is a list of rules in Claude Code's permission syntax, in the
manager's `manager.toml` (one for every session; an initiative manager's own isn't read), read by
every hub when its session starts (a change needs a restart of the sessions):

```toml
[attention]
relay = ["Bash(gh pr merge *)"]     # the default; [] relays nothing
```

- A tool's name alone (`"Write"`) matches every call of that tool. `Bash(<pattern>)` matches a
  shell command: `*` is any text, and a trailing ` *` (or `:*`) also matches the command with no
  arguments, so `gh pr merge *` matches `gh pr merge 31 --merge` and `gh pr merge`, never `gh pr
  mergeable` or `echo gh pr merge`. Runs of spaces count as one. Other tools' patterns
  (`Edit(*.md)`) aren't read: a list with one relays nothing, and the hub says why on its stderr.
- The command comes from `input_preview`, Claude Code's display text of the call, not the call
  itself: the `command` field of its JSON. Claude Code folds its whitespace, masks what looks like
  a credential as `[REDACTED]`, and cuts each value at 3,500 characters. So a newline between two
  commands arrives as a space, and the second isn't matched on its own; and in a cut preview only
  the start is there (a pattern on the command's start still matches).
- A compound command (`&&`, `||`, `;`, `|`, `&`, a newline) matches when any part does, as an ask
  rule does. The parts are split on those characters as written, quotes or not: a separator inside
  a quoted argument splits too, which can only make more parts to match.
- Whether a prompt exists at all is the `ask` rule's business, in the agent's settings: Claude
  Code prompts when any part of the command matches it, and only a prompt is relayed. A prompt
  that `relay` doesn't match stays in the terminal. Keep the two lists alike: an `ask` rule with
  no `relay` rule is a prompt that only the terminal shows; a `relay` rule with no `ask` rule
  relays only what prompts anyway (in auto mode, nearly nothing).

**The token, and its limits.** Anything running as the owner's Unix user can run
`attention.py answer`, so without more an agent could "click" Allow for another agent's prompt
(the agent that is stopped at its own prompt can't run anything). The panel's token is the one
thing an answer from the panel has that an agent's doesn't: 32 random bytes in
`~/.config/herdr-app/cos-panel-token` (Herdr's home; mode 600), made by `install-mod`, or by
`attention.py token` (which never prints it), read by the mod for each answer. For it to mean
anything, agents must be denied the file, in the owner's user settings
(`~/.claude/settings.json`):

```json
{ "permissions": { "deny": ["Read(~/.config/herdr-app/cos-panel-token)",
                            "Edit(~/.config/herdr-app/cos-panel-token)",
                            "Bash(*cos-panel-token*)"] } }
```

What it is and isn't:

- It raises the bar; it isn't proof. Same Unix user: a command that reaches the file without
  naming it (a glob, a script, a copy of Herdr's folder) gets past the Bash rule, and a session
  could overwrite the file with a value it knows. Claude Code's deny rules for files bind its own
  tools; for Bash they match the command's text. Only an OS boundary (a sandbox that denies the
  path, another user) would make it proof.
- It never leaves the panel, the chat window and the CLI: it is passed as an argument (visible in
  `ps` to the same user for the moment the CLI runs, which is the moment of an owner's click), and
  the verdict carries an HMAC of it, not the token.
- It guards relayed prompts, and with chat on the chat window's `say` (`docs/design/chat.md`, "The
  owner proof"). Every other item is answered as before, from the panel, from chat (`answer`), or
  by the decision dispatcher, without it.
- The chat window has a second secret beside it, the read token (`cos-chat-read-token`, made by
  `chat.py install-mod`), for reading only: it unlocks reading a thread and the hub's traffic,
  never `say` or an answer. The window uses it every few seconds while it is open, so it is never
  an argument: the window opens the file as the CLI's stdin, and no process list shows it. The
  panel's token stays off the command line between clicks. The chat compares both only in the
  Herdr home `install-mod` recorded, never in one the caller's `HERDR_APP_HOME` names, and
  `install-mod` never moves that record. Agents must be denied the read token's file too, or they
  can read conversations through the CLI. The pi gate denies both files by name
  (`policy.OWNER_SECRETS`), and neither can be requested. For Claude Code it is the same three
  rules as above with the read token's name, written by the owner in their own settings before
  chat is switched on (`docs/GUIDE.md`, section 18, has the steps, the path form for a Herdr home
  that isn't the default, and which settings file counts). Nothing in the repo sets those rules,
  checks them, or asks for them. The limit is the same as the panel token's: the same Unix user,
  so a command that reaches the file without naming it gets past a text rule.
- A forged verdict file in the spool fails the HMAC; a verdict for a request the hub didn't issue,
  or another hub's, is never sent; Claude Code itself drops a verdict for an id it didn't issue or
  has seen.

## Before it reaches the owner: the decision dispatcher

Every item raised or updated (the hub's `raise`, the CLI's `raise`, a decision from an outbox)
passes the decision dispatcher first: `core/lib/dispatch.py`, chosen in `manager.toml`'s
`[attention] dispatcher`. It either leaves the item for the owner or decides it, and an item it
decides is answered through `respond()` with `decided_by` set, so it goes to the raiser exactly as
the owner's answer would. The only dispatcher shipped, `passthrough` (the default), leaves
everything to the owner. The design, and where it is going: [attention-dispatch.md](attention-dispatch.md).

## What an agent can see: the hub's `attention`

The list is readable through the hub as well as writable, scoped by role, by the hub (never by the
caller), with the same rule as `answer` (`attention.may_see`): the manager sees every item, an
initiative manager its initiative's, any other agent the items it raised. `state` is `open` (the
default), `answered` (answered or dropped: the history in `closed/`) or `all`; `initiative` filters
within what the role sees; `limit` (20, at most 100). Each item: id, kind, initiative, state, who
raised it, how long ago, the title, and for an answered or dropped one the answer and who decided.
`id` gives one item in full (its file): an open item's id, a closed one's file name, or the id it
had while open (its newest answer).

## Decisions become items

Every outbox entry of kind `decision` (an initiative manager's `send` to the manager) is also an
item, without the sender doing anything new: the `attention_decisions` source
(`core/sources/attention_decisions.py`) runs in the manager's signal watch, a fresh process each
wake, so it works for sessions already running. It keys the item on the entry's file
(`<initiative>.decision-<file name>`), so it is made once, never again after an answer; its first
poll is a baseline, so what was in the outboxes before it ran isn't news. The item is kind `decision`, its body the
entry's (without its front matter), its file the entry, its About the entry's first paragraph (a
generic line when it starts with a list); it records no raiser, so the answer goes to that
initiative manager as its own (to the manager, when that one isn't running: work for it to start).

## Where items live

`attention/` in the manager's home (the home the hub uses), one Markdown file per item:

```
attention/
  shop.pricing-page.md          open
  closed/
    shop.pricing-page-20301214-1530.md      answered or dropped: kept, never deleted
  pending/
    <ns>-shop.pricing-page-20301214-1530.json   an answer waiting for its manager to start
```

`attention/` is the fork's own (bin/manager's `FORK_LOCAL`), like `asks/`.

### The item file

```markdown
---
key: "pricing-page"
title: "Pricing page: ship the new tiers?"
kind: "approve"
status: "open"
initiative: "shop"
raised_by: "t1x2"
raised_by_desc: "agent of shop, opened by t2"
role: "agent"
folder: "/home/ann/code/shop"
session: "6f1c…"
hub_home: "/home/ann/chief-of-staff"
created: "2030-12-14T15:30:00"
updated: "2030-12-14T15:30:00"
about: "The new tiers are built behind a flag …"
decide: "Turn the flag on for everyone this week?"
recommendation: "Yes: the test cohort converted 4% better."
options: ["Ship it", "Wait a week"]
questions: [{"id": "price", "text": "Starter price?", "options": ["$9", "$12"], "free": true}]
file: "/home/ann/code/shop/docs/tiers.md"
---
The agent's Markdown body.
```

Every front-matter value is one line of JSON (strings quoted, lists and objects inline), so the
header is also valid YAML, and the reader never guesses at quoting. After an answer the header
also has `answered` (time), `answer` (`{"choice", "answers", "note"}`), `answered_via` (panel, cli,
the agent that recorded it, or `dispatcher <name>`), `decided_by` (`owner`, who the dispatcher says
decided, or for `cli` a shell or the name it gave), `recorded_by` (the agent that recorded a chat
answer), `sent_to` (the manager it went to, and for whom when it took an initiative manager's, or
"pending") and `delivered` (when it reached that manager; empty while pending); the status is
`answered` or `dropped`. `closed/` keeps every one: it is the
history a decision dispatcher learns from. (Items closed before `decided_by` existed were all the
owner's.)

## The CLI

```
python3 core/bin/attention.py list [--json]           every open item, in the section's order (and, with --json,
                                                      each initiative's space)
python3 core/bin/attention.py show <id> --json        one item, and its file's content for the panel (bare
                                                      web addresses made links)
python3 core/bin/attention.py answer <id> [--panel-token T | --by NAME]   the answer as JSON on stdin;
                                                      the owner's only with the panel's token (a relayed
                                                      permission prompt needs it), else a shell's or NAME's
python3 core/bin/attention.py drop <id> [--note …] [--panel-token T | --by NAME]
python3 core/bin/attention.py token                   make the panel's token if there is none (never prints it)
python3 core/bin/attention.py discuss <id> [--into S:T --below P]   what Discuss should do, as JSON;
                                                      with the space and tab ids of the Attention pane's
                                                      tab and the pane's id, it moves the agent below it
python3 core/bin/attention.py back --from S:T         every agent Discuss moved into that tab, back home;
                                                      a conversation it resumed there, closed
python3 core/bin/attention.py visitors --from S:T     which terminals in that tab Discuss put there
python3 core/bin/attention.py resume <id>             the raiser of an answered item, which has ended, resumed
                                                      in a new tab of its initiative's space (a manager
                                                      relaying an answer; works from an initiative manager's home)
python3 core/bin/attention.py raise                   an item as JSON on stdin (from a shell, without the hub),
                                                      then the decision dispatcher
python3 core/bin/attention.py version [--json]        the protocol it speaks (the mod checks it against its own)
python3 core/bin/attention.py install-mod [--check]   link the mod (and the manager chip) into Herdr and reload it (bin/manager runs it);
                                                      --check: where it links, versions, what the panel last said
python3 core/bin/attention.py install-layout [--switch]   the `attention` layout, once (and brings an
                                                      earlier release's up to date)
```

`--queue <folder>` points any of them at another queue (the tests, and trying the panel); the
default is `<home>/attention`, and a home that isn't a manager's (no `manager.toml`: a clone to work
on) is refused rather than read as an empty list.

## The Herdr mod

It ships in the repo at `core/herdr/attention/` (CONTRIBUTING says nothing about Herdr mods; this
is the proposed place: upstream's, next to `core/launchers/`). `bin/manager` links it into Herdr
on every run, the way it links `cos`: `~/.config/herdr-app/mods/attention` → the home's
`core/herdr/attention`, never over a folder or a link of something else. Being a link, a pull
updates it, and Herdr reloads it. The mod finds the CLI from where its link points.

- `{"part": "sidebar"}`: the sidebar's section.
- no `part`: the Attention pane (`pane.split {mod: "attention"}`, which the section does).
- `{"part": "titlebar"}`: the bar of the window Discuss falls back to when the move fails.
- `{"part": "button"}`, `{"part": "panel"}` (or `summary`): earlier releases' button and column;
  they draw nothing now, until install-layout takes them out of the layout.
- `{"queue": "<folder>"}`: another queue (passed through to the CLI).
- Key commands (`keys.json`: `"<key>": "attention:<command>"`): `toggle` (the palette's: the pane
  on the item shown last, else the newest, or closed), `open` (the same, never closing), `next`,
  `prev`, `discuss`, `drop`; `close` ends Discuss (the agent goes back; the fallback window
  closes). The section answers `toggle` and `open` when the layout has it; without it, the pane in
  the tab shown closes on `toggle` (a mod command reaches only a copy Herdr draws).
- The item the pane shows is shared (`attention.shown`): the section sets it, the pane follows
  it, so a click switches an open pane without opening another.

The mod draws only; every read and write is the CLI, and so is every move of a terminal. It
re-reads when the queue folder changes (`watchFolder`) and every 30 s while the window is visible.

### Failures are loud

The panel fails closed: when it can't read the list it says "unknown", never "nothing needs you".
That alone is not enough, because only the owner sees it. The first time it happened, Herdr was
running a newer mod from memory (loaded from a worktree) against an older CLI (the link had been
moved back without a reload): "unrecognized arguments: --space", and no agent knew. So:

- **The mod and the CLI agree on a version.** `PROTOCOL` in `core/lib/attention.py`, a copy in
  `main.js`, raised together (a test checks they match). The mod asks `attention.py version --json`
  when it starts and whenever a call fails; a CLI without `version` is the first release, v1. A
  mismatch reads "The panel and <home> differ (mod v2, CLI v1): pull <home>, then reload the mod
  (…install-mod)" in the section's tooltip and the pane, instead of an argparse error.
- **A failure is reported, not only shown.** While a face shows "unknown" it writes
  `<home>/attention/.health.json` (`state`, `reason`, `since` in epoch seconds, `mod` and `cli`
  versions, `home`), and `state: ok` once it works again; it writes only when that changes, and
  ignores its own write when the folder watch fires. It writes only in a manager's home (one with
  `manager.toml`) and never from a face given `{queue}` (a trial).
- **The manager's watch reads it.** `core/sources/attention_health.py`: `attention_down`
  (important) after two minutes of "unknown", once per episode; `attention_up` (info) when it
  works again; `attention_mod_link` (info) when `mods/attention` links outside the home or to a
  folder that is gone, once per target.
- **`install-mod` reloads, and checks.** It touches the link (`touch -h`: Herdr reads a mod again
  only when its own folder entry changes), every time. `install-mod --check` changes nothing and
  says where the link points, whether that is this home, whether the versions agree, and what the
  panel last reported; it exits 1 when anything is off.

How to try the mod without breaking the owner's panel: `docs/CONTRIBUTING.md`, "Trying a Herdr mod
live".

The pane learns which pane it is while it is drawn: props carry no pane id, and Herdr draws only
the shown tab's panes, and there is one Attention pane at a time. A pane the section has just
opened (its props carry when) sizes itself once, to 45 % of the pane it split; Herdr splits in
half.

## The layout

Herdr's own layouts are read-only, and its sidebar (`sheet-side`) has Spaces and Agents only. So
Attention gets a place of its own, in a layout of its own:

```
python3 core/bin/attention.py install-layout [--switch]
```

makes `layouts/attention.json` ("Herdr + Attention") from `main`, once: a block
`attention-section` (`{"part": "sidebar"}`) goes into the sidebar's `sidebar-lists` column, under
`spaces`, and the two get the same weight (`{"weight": 1}`), so they share the sidebar's height;
the sidebar gets the Manager block and the Initiatives list and loses Agents (below).

With Herdr running it uses `layout.clone {name: "main", as: "attention"}`, which copies the owner's
clicks too (theme, sidebar width), adds the section, and switches back to the layout that was
shown (`--switch` stays on the new one). Without Herdr it copies the file. It checks `main`'s shape
before cloning, never writes `main` or any other layout, and does nothing when the layout is up to
date; a layout named `attention` without Attention is left alone. `layout.switch main` (or
`ctrl-shift-l`) goes back. The layout is a clone: a newer Herdr's `main` doesn't reach it; delete it
and install it again to start from the new one.

**Earlier releases' layouts.** The release before put the tab bar in a row (`attention-tab-row`)
with a button right of it (`attention-button`), and the first release added a column
`attention-panel` right of `panel`. Run on a layout that has them, `install-layout` takes the button
out, puts the tab bar back where the row was (with the row's size), takes the column out, adds the
section, puts the manager chip right of the tab bar (`manager-chip`, in a row with it:
[manager-start.md](manager-start.md)), and keeps everything else in the file (the owner's look);
run again, it changes nothing.
It also changes the sidebar ("The sidebar", below) of a layout an earlier release made, keeping
the heights the owner gave its lists.
When the sidebar isn't shaped as expected it writes nothing and says so. It edits the file in
place: Herdr follows an edit of a layout file while it runs, so the change shows without a restart
or a switch. `bin/manager` runs it on every start when the layout exists (never to make one), so a
pull and `./bin/manager` are enough.

## The sidebar: the manager apart, the initiatives, no Agents list

The owner asked for the manager to stand apart from the spaces, for the rest to be called
initiatives, and for the Agents list to go: what needs them is to come through Attention.
`install-layout` (`core/lib/sidebar.py`) makes `sidebar-lists`, top to bottom:

```
Manager                          manager-block: the manager chip, props {part: "sidebar"}
 👑 manager          ● working
Initiatives                  +   spaces: drawn by core/herdr/initiatives
 ■ shop          needs you
    ■ shop-ticket-42         ●
 ■ blog
▾ Specialists                3   specialists-section: core/herdr/specialists
 card                      [Run]
 Makes a card.
Attention 2                      attention-section
```

- **Manager** (`manager-block`, 66 px): the manager chip's sidebar shape
  ([manager-start.md](manager-start.md)): the manager and its status, a click to its tab; Start
  manager, Starting, Not started with Retry and Log, as the chip at the right end of the top bar,
  which stays. In a folded sidebar, the crown and a dot.
- **Initiatives** (the `spaces` block, its content our `initiatives` mod): every space but the
  manager's (by its name, or a live terminal its hub labelled `cos.role=manager`), in Herdr's
  order, each with the colour mark Herdr's list gives it (`space.colors`), its name, and "needs
  you" when an agent in it is blocked (a dot while one works or has finished unseen). A click shows
  it; a right click opens Herdr's own space menu (rename, colour, close); + makes a space. A space
  opened for an initiative (a ticket run's, on a worktree of its repo, or one an agent labelled
  `cos.initiative`) sits indented under that initiative's own space: `cos spaces --json`
  (`hub.space_owners`, placing spaces as `discover` places agents), asked every 10 s and as soon as
  the spaces change. Its initiative's space not open, or nobody's, it stands on its own. Without an
  answer from cos the list is flat. Folded, the marks with the status as a dot.
  Its keys (`core/herdr/initiatives/keys.json`, merged by install-mod under `layout:attention`):
  `initiatives.next` and `initiatives.prev` step through the list's rows in order (nested ones
  where they sit), wrapping around; from a space the list leaves out (the manager's), next is the
  first row and prev the last. They take the space keys the owner had (`space.next` and
  `space.prev` on Ctrl+A Shift+N/P, Alt+Shift+N/P, Ctrl+Shift+PageDown/PageUp), which wrap through
  every space, the manager's too. `tab.next` and `tab.prev` (Ctrl+A N/P) wrap inside the space and
  never cross into another, so they stay as they are. A mod command reaches only a copy Herdr
  draws: with the sidebar hidden, the keys do nothing but say so.
- **Specialists** (`specialists-section`, our `specialists` mod; GUIDE section 17): every class
  in the manager's store, one row each with what it does, and what it takes in the home of the
  space shown (its initiative; the manager's space: the owner): **Run** when it is ready (it opens a
  job as a tab in that initiative's space, and the specialist asks what the job is:
  `specialist.py open`), **Set up** where it lacks something and ships a setup skill (a tab
  `<class>-setup` in that space writes its interface: `specialist.py open --setup`; on a ready class,
  ↻ sets it up again; while that tab runs, Setting up… and Show), **Open in Attention** when the
  home's MCP binding waits for the owner, else in words: Needs setup, Check failed, Suspended, or
  greyed, Not approved. The row's tip says what is
  missing and where else it is ready. A space that is no initiative's shows the rows without a
  button. Its answers come from `specialist.py list --json --space <id>`, asked when it opens, when
  the space shown changes and every 15 s while it is open; that call checks again a class whose
  check is stale for the home. It starts folded to its heading (30 px); the heading and the
  palette's "Specialists: list" open it (`layout.resize` to weight 1) and fold it, remembered in
  shared `specialists.open`. Folded to a rail, one mark.
- **Agents** is taken out of the layout.

Herdr's list takes no heading or filter, and a mod can't import another mod's files ("resolves
outside the application directory", Herdr 0.1.21), so the Initiatives list is a small mod of its
own. It leaves out what Herdr's list had and the owner's window doesn't use: drag to reorder,
worktrees nested by git with their branch, machine groups. Asked upstream: a heading and a space
filter as props of `sheet-side`'s spaces part.

## Discuss as a split

`discuss <id> --into S:T --below P` (S and T the space and tab of the Attention pane, P the pane):

1. records where the agent is on its own terminal: `attention.space`, `attention.tab`,
   `attention.index` (its tab's place, 1 = first), `attention.name` (empty for a tab Herdr
   names by its place) and `attention.space_name` (the space's name: the space may close behind
   it, and `cos` and the hub know a space by its name);
2. `terminal.park`s it (its pane goes, it keeps running; a tab left empty closes) and waits until
   Herdr has let go of it (its `herdr.tab` label is gone);
3. focuses the Attention pane (`pane.focus`) and `terminal.keep`s the agent "down" of it: below the
   item, in the pane's column; then names its pane with the warning and focuses it.

The agent already in that tab of its own (no `attention.tab` label) isn't moved: it is focused.

`back --from S:T` returns every terminal in that tab with a home elsewhere: parked again, then its
`herdr.space`/`herdr.tab` labels set to its own tab's. Herdr shows a terminal without a pane in the
tab its labels name, and remakes a closed tab with the same id, last in its space, so it is renamed
and moved (`tab.move`) to where it was: an initiative manager's tab is first again. A tab that kept
other panes takes it back as a split. Then the `attention.*` labels go; the hub's (`cos.*`) are
never touched. Any agent already there goes home before another comes in. When the move fails,
Discuss falls back to the window of the first version, and says why.

A conversation Discuss resumed is opened below the pane the same way (`terminal.open` "down") and
labelled `attention.resumed` (the tab): `back` closes it (`pane.close`) instead of sending it
anywhere, so it ends with the discussion. The ended agent's own session is not touched.

Tried live on throwaway shells standing in for agents: the agent's tab closed when it moved below
the item and came back with the same id, name and place; the item re-rendered as soon as the shell
raised it again; Discuss on an item whose raiser had ended resumed it below and sent the first
agent home; Discuss on another item closed the resumed one; closing the pane sent the agent below
it home.

Because the record is on the terminal, any process can send it back: the pane sends back whatever
Discuss left in its tab when it is first drawn after a restart (a reload of the mod, a restart of
Herdr), and closing the pane (its ×, the section's toggle, or Herdr's own close, through the
mod's `close()`) sends it back first. Showing another tab leaves it there: the pane is in the
owner's own tab now, not one of Attention's, so it stays until the owner ends the discussion.

While it is there:

- **its pane's ×, in the views layout, sends it back** (2026-12-16). Every pane header there is
  the space-view mod (docs/design/views.md); on a pane whose terminal's `attention.tab` names
  another tab, its close runs Attention's `close` instead of `pane.close`, and without an Attention
  pane in that tab it has no close at all. Before, that × closed the pane, and an initiative
  manager Discuss had just started light died 36 seconds later with what the owner had typed;
- **closing it any other way, or the tab, still ends the agent** (Herdr's close key, a header
  that isn't the space view's), as closing its own tab would: closing a terminal pane calls no
  mod. So the pane's name, the flash line and End next to Submit say it, and for an initiative
  whose stack builds its space, the manager hears of a stack left without its initiative manager
  (`stack_unattended`, core/sources/initiative_stack.py);
- the agent's `herdr.space` is the owner's space. The hub knows the agents it registered by their
  `cos.*` labels, and places one whose labels don't name its initiative by its home
  (`attention.space_name` and `attention.name`), so an initiative manager below an item is still
  its initiative's; an unregistered one counts as that space's until it is back;
- `cos` counts a part below an item as running, by the same home labels: `cos status` says
  "running (below an Attention item in <space> / <tab>)" and `cos run` doesn't start a second one.
  `cos stop` and legacy `cos restart` send it home first (`back`), then close or reopen its tab as usual;
  a working agent is left below without `--force` (restart: or `--when-idle`), and one that doesn't
  get home is left where it is. Managed fleet reload requires the manager in its registered home tab. End the discussion before requesting the reload.

## Starting a stopped initiative manager

An item an initiative manager raised is its work: Discuss on it while that manager is down starts
it, rather than resume its old conversation below the item (a second initiative manager, closed
at End) or hand the item to an assistant. `discuss` does it in code, never through an agent:

- **Light:** `cos run <i> manager --light`: the initiative manager in tab 1 of the initiative's
  space, made if missing, and nothing it `needs` (services, stacks). One exception: when a part's
  command builds the space (`space_by`) and the space isn't open, that part runs first, as
  `cos run` does, since cos never makes such a space itself. In an open space it only adds the
  initiative manager. Its skill says what to do when it finds its services down.
- **Not blocking:** it runs in a process of its own (`attention.py start-light <i>`, started by
  `discuss`, which outlives it), since the tab, the channels warning and a stack can take a
  minute. `discuss` answers at once `{"starting": <i>, "services": <the space_by part, or "">}`;
  the pane says "Starting <i>'s manager… it comes below when it's ready" (and its services, when
  they run first) and asks again every 2 s. Once the initiative manager runs, the next call finds
  it under its new id, tells it which item the owner opened (and that it was started light), and
  brings it below; End sends it home to tab 1, still running.
- **Kept in** `attention/.starting/<i>.json` (and its `.log`): when it started, then cos's exit and
  what it said. While it is there and younger than 120 s (plus the `space_by` part's `wait`),
  Discuss starts nothing more.
- **When it can't start** (no manager part, problems in `initiative.toml`, cos failed, or it isn't
  up in time): the assistant, and the pane says why.

## A launcher that refuses --resume

`resume = false` on a part (`initiative.toml`) says its launcher refuses `--resume`. Discuss and
`attention.py resume` honour it, judged by the launcher the item's role maps to: the manager
part's for an initiative manager's item, the initiative's `launcher` for any other agent's. A part
without a launcher of its own has the initiative's, so its `resume = false` speaks for the
initiative's launcher too. Such a raiser gets the assistant from Discuss, and `resume` says to
start it with `cos run <i> manager` or brief a worker.

Whatever Discuss reopens (a conversation, an assistant) must still run 2 s after it opened: one
that exits at once is `{"error": <its last line>}`, never "resumed".

## The assistant

When Discuss finds nobody that raised the item to move or resume, `discuss` starts an assistant:
an agent of the item's initiative whose one job is to talk the item over with the owner.

- **Where:** below the item, exactly where a resumed conversation goes (`terminal.open` "down",
  labelled `attention.resumed` and `attention.assistant` = the item's id), focused. End, another
  item's Discuss or closing the pane close its terminal, as for a resumed one.
- **How it starts:** as `open_agent` starts a worker: the initiative's `launcher` from
  `initiative.toml` (its env flag, `--local` say, is on that line), its `env`, its `folder`, and the
  hub as an agent (`--agent`) with `--initiative <name>`: it sits in the owner's tab, whose space
  says nothing of its initiative, so the hub is told. It may then `send` to its initiative manager
  and `raise` the item with the same key. Its session id is made by `discuss` and passed as
  `--session-id`, so it is known before the session starts.
- **Its brief:** `core/templates/attention-assistant.md`, filled by code from the item (no agent
  writes it, nothing is spent before the owner types): who it is, the item in full (header and
  body), the item's path and the file it is about, what it may do (read the initiative's repo and
  records, answer the owner's questions, change the item, tell its initiative manager) and what it
  must not (answer the item, merge, deploy, send anything outside, change code, edit the charter;
  the initiative's mission applies). Written to `initiatives/<i>/briefs/attention-<key>.md`, the
  initiative's home when it has an initiative manager, and named in its first message ("Read …
  and follow it.").
- **On the item:** `assistant` (its terminal), `assistant_session`, `assistant_brief`. Its `raise`
  changes the item and keeps it the raiser's: `raised_by`, `session` and the rest stay, so the
  answer still names the raiser to the initiative manager, and the
  hub doesn't let the assistant `answer` it. The raiser's own update keeps the assistant's fields. The
  panel doesn't count these fields as a change of the item (no "the item changed").
- **The next Discuss:** the raiser running again comes first, as always. Then the assistant, if
  its terminal still runs (brought below the item, or focused there), else resumed
  (`<launcher> --resume <assistant_session>`, with the same hub arguments and no first message).
  A new assistant only when the item has none.
- **Its initiative manager hears of it once**, when a new one starts: an fyi from `owner` naming the
  item, the assistant's terminal and its brief. A resume says nothing.
- **What it refuses, with what to do:** an item of no initiative (the manager's own, or raised from
  outside the initiatives): starting one in the manager's home would make a second manager, and a
  scratch folder would be an agent with no initiative whose `raise` lands on another item; so
  "answer it here, or ask the manager about it in its chat". An initiative with no
  `initiative.toml`, no `launcher`, a launcher not on PATH, or no folder: what to fix. Herdr failing:
  its error.

## Decisions

- **Items are files in the home, not hub messages.** The list survives restarts and reboots, and
  can be read with any editor; the hub's spool (in `$XDG_RUNTIME_DIR`) does not.
- **Every answer goes through a manager.** At first the answer went to the agent that raised the
  item, and only when it had ended to its initiative manager, or into that one's inbox, and an
  item of no initiative answered while the manager was down reached no one. The owner chose one
  path: always the item's initiative manager (the manager, outside the initiatives), which relays
  it. It always knows what the owner decided, an agent that has ended is resumed or replaced
  rather than just told, and every answer passes the one place where recurring patterns can be
  noticed (later, policy lines for the dispatcher). The cost is a hop when the raiser still runs,
  and a wake of the manager per answer. It wakes it on purpose: the delivery is the hub's channel
  push, as for any message, not a queued report. While that manager is down the answer waits in
  `pending/` and its own hub puts it in when it starts, so nothing is lost; the inbox path is gone.
  (For an initiative manager that is down, 2026-12-07 replaced this: next.)
- **An initiative manager that isn't running: the manager, at once (2026-12-07).** The 12-06 rule
  kept such an answer in `pending/` until that initiative manager started. After a reboot nothing
  runs, so every answer waited and nothing happened. The owner's direction: when the manager runs,
  it gets the answer now, told whose it is, and does it when the work is its own or starts that
  initiative manager with it when it isn't. `pending/` is left for when neither runs, and the first
  of the two to start takes it: the manager's hub takes an initiative manager's answers only while
  that one isn't running, and the claim by rename keeps two hubs from both delivering it.
- **Only the panel's click is the owner's (2026-12-07).** The CLI passed `via="panel"` for every
  `answer` and `drop`, so a drop the manager ran from its shell came back as "the owner, through
  Attention". The panel's token, which already guards the relayed prompts, now tells the two
  apart; a shell's answer still goes the same way, saying who decided.
- **Answers travel as hub messages, from `owner`.** The receiver is told it comes from the owner
  through Attention, not from an agent, and the message has no "answer it with send" line: the
  owner reads the agent's tab, not its messages.
- **The owner's click answers Claude Code's prompt, not the agent.** A merge the owner approved
  in Attention was refused twice by the auto-mode check, because the answer arrived while the
  agent was busy and Claude Code marked it "NOT from your user". Of the ways out (a hook that
  checks the item, a line in the auto-mode settings, the owner merging on GitHub), the owner chose
  the permission relay: the click is the harness's own approval, and an `ask` rule makes the
  prompt exist. The token keeps an agent from answering another agent's prompt for the owner, as
  far as the same Unix user allows (above).
- **A running agent is moved, not shown in a window.** The first version showed it in a window
  over the Attention tab (`openOverlay {kind: "window", layout}`), because `terminal.show` shows a
  terminal in another pane only inside its own tab. The owner wanted a real split, and park, then
  keep below the pane (or relabel, to go home), moves it there and back reliably (above). The
  window stays as the fallback.
- **Attention's place is its own, not Herdr's panel.** A third child of `panel-body` would have no
  button (the tab bar knows Files and Changes only) and would be hidden on every space switch (the
  tab bar hides the panel unless it shows Files or Changes).
- **The list in the sidebar, the item beside the work.** The first release had a column of the
  items as well as a tab, so the list showed twice; the next had a button that showed the tab. The
  owner works from an initiative manager's or the manager's tab, one pane, and wanted the item
  next to it and the agent below the item: the list where Agents are, the item a split of the tab
  shown, never a tab of its own. The owner's flow: see the items on any page, click the next one,
  ask the agent that raised it when something isn't clear, have it change the item, watch the item
  change, close.
- **Herdr doesn't see edits through the link.** A mod folder that is a link isn't watched, so
  `bin/manager` touches the link after linking it (Herdr then reloads the panel). Found when trying
  it: saving main.js changed nothing until the link was touched.
- **A resumed conversation gets the hub back.** The resumed session gets the same hub arguments it
  had (`hub.claude_args` with the home it ran with, and `--agent` when it was opened through the
  hub), so the owner can carry on and the agent can still report.
- **An assistant, not an error, when nobody can be resumed.** An item made from an outbox decision
  or a file had no conversation to go back to, so Discuss said so and stopped. The owner wanted
  someone to talk it over with all the same, inside the initiative. A template, filled by code, so
  it costs nothing until the owner types and is the same every time; the manager writing each
  brief is a later option. End closes it (it has no tab of its own to go back to); its session id
  on the item brings it back.
- **Discuss guarantees a live owner, never a second initiative manager** (2026-12-07). An initiative
  manager whose launcher refuses `--resume` (`resume = false`) raised an item and stopped; Discuss
  resumed it all the same, the launcher exited at once, and the pane said "Its conversation is
  resumed below". Resuming an initiative manager below the item was wrong even where it works: a
  second one when it had restarted, and closed at End. Now: the running raiser; else its
  initiative manager under a newer id; else, for an initiative manager's item, a light start
  (only the initiative manager; the `space_by` part only to build a missing space, the owner's
  choice over refusing, so an initiative whose stack makes its space still works after a reboot);
  else a worker resumed; else the assistant. The start doesn't block the pane, since a stack can
  take a minute. `resume = false` is honoured wherever a conversation is resumed, and a
  reopened conversation must last 2 s.
- **A part below an item is running, and goes home before cos stops it (2026-12-07).** `cos
  status` looked for an initiative manager in its own tab only, so one Discuss had moved below an
  item read "stopped, no tab", and `cos run` would have started a second one. cos now finds it by
  its home labels (`attention.parked`); the space's name joined them because Herdr closes a space
  whose last tab went. For `stop` and `restart` the choice was sending it home first or refusing:
  home first, since `restart` reopens the tab where it was anyway and the owner asked for the stop
  or restart, not for the discussion to go on; a working agent and a failed move still refuse.
- **A raiser is told once per discussion.** The hub's "discussing" fyi woke an initiative manager
  four times in a few minutes when the owner clicked Discuss again on the item it was already
  discussing. The terminal now keeps the item it was last told about (`attention.told`), and
  sending it back forgets it.
- **The pane closes itself.** The owner closed it by hand after handling the last item, every
  time, and "Nothing needs you" filled a whole pane until then. It goes on to the next item, and
  closes when the queue is empty. What was typed is the one thing that keeps it: an item answered
  in chat while the owner was writing its note would otherwise vanish with the note.
- **Every CLI call waits until the CLI is found.** The mod finds it with a `readlink` when it
  starts, and a pane opened from the section asks for its item at once, so a call made first failed
  with "starting" and nothing read the item again: the pane said "Reading the item…" until another
  item was picked. The calls now wait for it. An error is about the last attempt only: a read
  that works clears it, and a failed read of the item shown is tried again at the next read of the
  list.
- **Commands act on the item shown, drawn or not.** The pane took the item shown (`attention.shown`)
  only while it drew itself, and Herdr doesn't draw a hidden window (behind another, minimized, on
  another workspace): there `next` then `discuss` discussed the item shown before, and `open` then
  `discuss` did nothing. Next, prev and a pane just opened now select the item themselves, and
  Discuss, Drop and Submit catch up with the item shown before they act. Submit, whose answer was
  picked for the item before, sends nothing then and says so.
- **Work a click starts runs in `cx.spawn`, never on the click's cx past an await.** Herdr's cx for
  a click is good only until the handler returns; kept past an await it throws, and a handler's
  promise isn't adopted, so nothing reports it. The relay's token read put an await before Submit
  and Drop sent anything: they did nothing, the pane stayed busy, and every button after them did
  nothing too (End and × had the same flaw, after the CLI call). Every button's action now runs in
  a task on the task's cx, and the answer's busy is set and cleared inside its task.
  `core/tests/test_attention_mod.py` clicks the buttons under Node with a cx that goes stale as
  Herdr's does.
- **Items made automatically (agents Herdr shows as waiting), TODO.md, remote machines and a browser
  page are out of scope.**
