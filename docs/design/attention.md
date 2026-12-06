# Design: Attention, the things that need you, in Herdr

A design record: what Attention is, the item format, and the decisions behind it. The guide
(section 15) says how to use it.

## Why

Agents need the owner for a handful of things: review a design, allow a merge, look at an error a
log turned up, answer a question. Today each one is a line in a chat, and the owner finds it only
by reading every tab. Attention is one list of those things: an agent puts an item in it, the owner
sees the list in Herdr, opens an item beside it, reads it, answers it there, or talks it over with
the agent that raised it.

## What the owner sees

1. **The button**, always on, in the `attention` layout (below). Top right, beside the window's
   edge: "Attention" and how many items are open, red while any are. A click shows the Attention
   tab (opening it in the manager's space when there is none; never a second one); a click while it
   is shown goes back to the tab and space shown before it (the last one that wasn't it; the tab
   beside it when that is gone), and the tooltip names it. Going back leaves the tab open: it keeps
   its item, its filter and what was typed, and an agent Discuss moved into it goes home, as it does
   whenever the tab is hidden (closing the tab would end that agent). The button is highlighted
   while the tab is shown. The command palette has the entry "Attention" too. (The first release
   also had a column of the items at the right of the window; the owner found the list shown twice,
   so the button now shows the one screen.)
2. **Every item, everywhere.** The button and the tab show every open item in every space; the
   heading counts them all. Below the tab's heading, when items come from more than one initiative,
   a row of chips (initiative, how many) filters to one initiative when clicked, and back to all
   when clicked again. The filter is off by default, is never set from the space shown, and is
   remembered (localStorage). (A release scoped the
   views to the shown initiative's space; the owner wanted to see everything, with filters only
   when asked for. `list` still accepts that release's `--space`/`--all` and ignores them, so a
   panel of that release running from memory keeps working until it is reloaded.)
3. **Badges.** Each row, and the item's header, shows the kind and the initiative as two badges.
   The initiative's colour is its space's in the sidebar (Herdr's shared `space.colors`), so they
   match; an initiative with no open space gets one of the same six colours from its name.
4. **The Attention tab.** The list on the left (kind, initiative, title, age), the selected item on
   the right; the list stays visible. It opens in the 👑 manager space.
5. **The item.** A header (kind, initiative, who raised it, how long ago); what it is about, what to
   decide, the recommendation; the options and questions as buttons (one row per question) and a
   free-text box where the item allows one; the item's Markdown body, rendered; the file it points
   at, below (Markdown rendered, HTML as text, code highlighted, a log as its last lines with the
   ones that matter marked). A leading front-matter block (`---` … `---`) is never rendered: as
   Markdown it would be a heading of its fields. When the body is the file's text (a decision's),
   the file shows only its path and "open". A web address anywhere in the item opens in the
   browser when clicked (`show` makes a bare one a link; a link to anything else, a file path say,
   does nothing). Three buttons: **Submit**, **Discuss**, **Drop**.
6. **Discuss** puts the conversation beside the item, as a vertical split. When the agent that
   raised it is still running, its terminal moves into the Attention tab, in a pane right of the
   item, so list, item and agent are on one screen, and the hub tells the agent the owner opened
   the item. Its pane's name warns: "<its tab> · closing ends it; End sends it back". **End** (the
   Discuss button while it is open), the key command `close`, picking another item, Submit, Drop,
   or showing another tab or space send it back to its own tab, with that tab's name and place. When
   it has ended, its conversation is resumed where it stopped, in a pane to the right of the item:
   `<launcher> --resume <session id>` with the hub, in the folder it ran in.
7. If the queue can't be read, the button and the tab say "unknown", never "all clear".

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
3. the hub sends the answer to the agent that raised it, as a message from `owner` (kind `answer`,
   or `dropped`); when that agent has ended, to its initiative manager; when that isn't running
   either, it is filed in the initiative manager's inbox as a task. An item the manager raised
   goes to the manager. The item records whom it went to.

The receiver gets the item's path, so it can read the whole thing again.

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
(`<initiative>.decision-<file name>`), so it is made once, never again after an answer, and an
entry older than a week isn't news on its first poll. The item is kind `decision`, its body the
entry's (without its front matter), its file the entry, its About the entry's first paragraph (a
generic line when it starts with a list); it records no raiser, so the answer goes to that
initiative manager (or its inbox).

## Where items live

`attention/` in the manager's home (the home the hub uses), one Markdown file per item:

```
attention/
  shop.pricing-page.md          open
  closed/
    shop.pricing-page-20301214-1530.md      answered or dropped: kept, never deleted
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
also has `answered` (time), `answer` (`{"choice", "answers", "note"}`), `answered_via` (panel, the
agent that recorded it, or `dispatcher <name>`), `decided_by` (`owner`, or who the dispatcher says
decided) and `sent_to`; the status is `answered` or `dropped`. `closed/` keeps every one: it is the
history a decision dispatcher learns from. (Items closed before `decided_by` existed were all the
owner's.)

## The CLI

```
python3 core/bin/attention.py list [--json]           every open item (and, with --json, each initiative's space)
python3 core/bin/attention.py show <id> --json        one item, and its file's content for the panel (bare
                                                      web addresses made links)
python3 core/bin/attention.py answer <id>             the answer as JSON on stdin
python3 core/bin/attention.py drop <id> [--note …]
python3 core/bin/attention.py discuss <id> [--into S:T]   what Discuss should do, as JSON; with the
                                                      Attention tab's space and tab ids, it moves the agent there
python3 core/bin/attention.py back --from S:T         every agent Discuss moved into that tab, back home
python3 core/bin/attention.py visitors --from S:T     which terminals in that tab Discuss moved there
python3 core/bin/attention.py raise                   an item as JSON on stdin (from a shell, without the hub),
                                                      then the decision dispatcher
python3 core/bin/attention.py version [--json]        the protocol it speaks (the mod checks it against its own)
python3 core/bin/attention.py install-mod [--check]   link the mod into Herdr and reload it (bin/manager runs it);
                                                      --check: where it links, versions, what the panel last said
python3 core/bin/attention.py install-layout [--switch]   the `attention` layout, once (and takes the
                                                      first release's column out of it)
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

- `{"part": "button"}`: the top-right button.
- no `part`: the Attention tab (`tab.new {mod: "attention"}`).
- `{"part": "titlebar"}`: the bar of the window Discuss falls back to when the move fails.
- `{"part": "panel"}` (or `summary`): the first release's column; it draws nothing now, until
  install-layout takes it out of the layout.
- `{"queue": "<folder>"}`: another queue (passed through to the CLI).
- Key commands (`keys.json`: `"<key>": "attention:<command>"`): `next`, `prev`, `discuss`, `drop`,
  `open` (the tab); `close` ends Discuss (the agent goes back; the fallback window closes).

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
  (…install-mod)" in the button's tooltip and the tab, instead of an argparse error.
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

A tab's copy of the mod learns which tab it is in while it is drawn: props carry no pane id, and
Herdr draws only the shown tab's panes (and starts a tab's copy when the tab is first shown).

## The layout

Herdr's own layouts are read-only, and its tab bar (`sheet-tabs`) draws buttons for Files and
Changes only. So Attention gets a place of its own, in a layout of its own:

```
python3 core/bin/attention.py install-layout [--switch]
```

makes `layouts/attention.json` ("Herdr + Attention") from `main`, once: the `tabs` block goes into
a row (`attention-tab-row`, the same 46 px) with a block right of it, `attention-button`
(`{"part": "button"}`, 132 px).

With Herdr running it uses `layout.clone {name: "main", as: "attention"}`, which copies the owner's
clicks too (theme, sidebar width), adds the button, and switches back to the layout that was shown
(`--switch` stays on the new one). Without Herdr it copies the file. It checks `main`'s shape
before cloning, never writes `main` or any other layout, and does nothing when the layout has
Attention already; a layout named `attention` without it is left alone. `layout.switch main`
(or `ctrl-shift-l`) goes back. The layout is a clone: a newer Herdr's `main` doesn't reach it;
delete it and install it again to start from the new one.

**The first release's column.** The layout #26 made also had a column `attention-panel` (340 px)
right of `panel`, with the list in it. Run on a layout that has it, `install-layout` takes that
column out and keeps everything else in the file (the button, the owner's look); run again, it
changes nothing. It edits the file in place: Herdr follows an edit of a layout file while it runs,
so the column goes without a restart or a switch. `bin/manager` runs it on every start when the
layout exists (never to make one), so a pull and `./bin/manager` are enough.

Where the system draws no window buttons, the tab bar draws them at its right end, so the
Attention button sits right of them.

## Discuss as a split

Herdr shows a terminal in the tab its labels name (`herdr.space`, `herdr.tab`) when it has no
pane: that is how a terminal started outside Herdr joins a tab. So `discuss <id> --into S:T`:

1. records where the agent is on its own terminal: `attention.space`, `attention.tab`,
   `attention.index` (its tab's place, 1 = first) and `attention.name` (empty for a tab Herdr
   names by its place);
2. `terminal.park`s it (its pane goes, it keeps running; a tab left empty closes) and waits until
   Herdr has let go of it (its `herdr.tab` label is gone);
3. sets `herdr.space`/`herdr.tab` to the Attention tab's: Herdr gives it a pane there, split right
   of the item, and keeps it again.

`back --from S:T` does the same with the recorded place, for every terminal in that tab with a
home elsewhere. Herdr remakes a closed tab with the same id, last in its space, so it is renamed
and moved (`tab.move`) to where it was: an initiative manager's tab is first again. A tab that kept
other panes takes it back as a split. Then the `attention.*` labels go; the hub's (`cos.*`) are
never touched. Any agent already in the Attention tab goes home before another comes in. When the
move fails, Discuss falls back to the window of the first version, and says why.

Tried on a throwaway shell, five round trips (from the first and the middle place, across spaces):
the same terminal and shell state, the same tab id, name and place each time, its labels kept,
about half a second each way.

Because the record is on the terminal, any process can send it back: the Attention tab sends back
whatever was left in it when it is first drawn (a restart of Herdr, a reload of the mod). And
while one is in it, the tab looks every 0.7 s whether it is still shown (a hidden tab's copy keeps
its timers; tried): another tab or space shown sends it home, so it is only ever in the Attention
tab while the owner looks at it.

While it is there:

- **closing the Attention tab, or the agent's pane in it, ends the agent**, as closing its own tab
  would, and nothing can stop it. A mod's `close()` is called when its tab goes, but Herdr has
  ended the terminals in the tab by then (tried: `terminal.park` from `close()` came too late),
  and closing a pane calls nothing. So the pane's name, the flash line and End next to Submit say
  it, and hiding the tab returns the agent; a tab's close button shows only on the shown tab;
- the agent's `herdr.space` is the manager's space. The hub knows the agents it registered by
  their `cos.*` labels, so they are found as before; an unregistered one counts as outside every
  initiative until it is back;
- `cos run` doesn't see the initiative manager's tab while it is moved (don't start one then).

## Decisions

- **Items are files in the home, not hub messages.** The list survives restarts and reboots, and
  can be read with any editor; the hub's spool (in `$XDG_RUNTIME_DIR`) does not.
- **Answers travel as hub messages, from `owner`.** The receiver is told it comes from the owner
  through Attention, not from an agent, and the message has no "answer it with send" line: the
  owner reads the agent's tab, not its messages.
- **A running agent is moved, not shown in a window.** The first version showed it in a window
  over the right of the Attention tab (`openOverlay {kind: "window", layout}`), because
  `terminal.show` shows a terminal in another pane only inside its own tab. The owner wanted a
  real split, and park-then-relabel moves it there and back reliably (above). The window stays as
  the fallback.
- **Attention's button is its own, not Herdr's panel.** A third child of `panel-body` would have
  no button (the tab bar knows Files and Changes only) and would be hidden on every space switch
  (the tab bar hides the panel unless it shows Files or Changes).
- **One screen, behind the button.** The first release had a column of the items as well as the
  tab, so the list showed twice. The button now shows the tab and goes back. Going back leaves the
  tab open rather than closing it: it keeps the selected item and what was typed, and closing the
  tab while Discuss has an agent in it would end the agent.
- **Herdr doesn't see edits through the link.** A mod folder that is a link isn't watched, so
  `bin/manager` touches the link after linking it (Herdr then reloads the panel). Found when trying
  it: saving main.js changed nothing until the link was touched.
- **A resumed conversation gets the hub back.** The resumed session gets the same hub arguments it
  had (`hub.claude_args` with the home it ran with, and `--agent` when it was opened through the
  hub), so the owner can carry on and the agent can still report.
- **Items made automatically (agents Herdr shows as waiting), TODO.md, remote machines and a browser
  page are out of scope.**
