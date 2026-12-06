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

1. **The summary.** A small block at the top of Herdr's right column: "3 need you" and the newest
   titles. A click opens the Attention tab (or shows it, when it is open already). The command
   palette has the same entry, "Attention".
2. **The Attention tab.** The list on the left (kind, initiative, title, age), the selected item on
   the right; the list stays visible. It opens in the 👑 manager space.
3. **The item.** A header (kind, initiative, who raised it, how long ago); what it is about, what to
   decide, the recommendation; the options and questions as buttons (one row per question) and a
   free-text box where the item allows one; the item's Markdown body, rendered; the file it points
   at, below (Markdown rendered, HTML as text, code highlighted, a log as its last lines with the
   ones that matter marked). Three buttons: **Submit**, **Discuss**, **Drop**.
4. **Discuss** puts the conversation beside the item. When the agent that raised it is still
   running, its terminal opens in a window over the right of the Attention tab, so list, item and
   agent are on one screen, and the hub tells the agent the owner opened the item. When it has
   ended, its conversation is resumed where it stopped, in a pane to the right of the item:
   `<launcher> --resume <session id>` with the hub, in the folder it ran in.
5. If the queue can't be read, the summary and the tab say "unknown", never "all clear".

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

One code path, `core/lib/attention.py`'s `answer()` and `drop()`, used by:

- the panel, through `core/bin/attention.py answer|drop <id>` (JSON on stdin);
- the hub tool `answer`, for an agent recording an answer the owner gave in chat (the manager: any
  item; an initiative manager: its initiative's; any other agent: the items it raised).

The same checks whichever way it comes: the choice is one of the options, each question is
answered with one of its options or, where it allows one, typed text. Then:

1. the answer is written into the item (front matter, and an `## Answer` section in the body);
2. the item moves to `attention/closed/`, so it leaves the list;
3. the hub sends the answer to the agent that raised it, as a message from `owner` (kind `answer`,
   or `dropped`); when that agent has ended, to its initiative manager; when that isn't running
   either, it is filed in the initiative manager's inbox as a task. An item the manager raised
   goes to the manager. The item records whom it went to.

The receiver gets the item's path, so it can read the whole thing again.

## Decisions become items

Every outbox entry of kind `decision` (an initiative manager's `send` to the manager) is also an
item, without the sender doing anything new: the `attention_decisions` source
(`core/sources/attention_decisions.py`) runs in the manager's signal watch, a fresh process each
wake, so it works for sessions already running. It keys the item on the entry's file
(`<initiative>.decision-<file name>`), so it is made once, never again after an answer, and an
entry older than a week isn't news on its first poll. The item is kind `decision`, its body the
entry's, its file the entry; it records no raiser, so the answer goes to that initiative manager
(or its inbox).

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
also has `answered` (time), `answer` (`{"choice", "answers", "note"}`), `answered_via` (panel or
the agent that recorded it) and `sent_to`; the status is `answered` or `dropped`.

## The CLI

```
python3 core/bin/attention.py list [--json]           the open items
python3 core/bin/attention.py show <id> --json        one item, and its file's content for the panel
python3 core/bin/attention.py answer <id>             the answer as JSON on stdin
python3 core/bin/attention.py drop <id> [--note …]
python3 core/bin/attention.py discuss <id>            what Discuss should do, as JSON
python3 core/bin/attention.py raise                   an item as JSON on stdin (from a shell, without the hub)
```

`--queue <folder>` points any of them at another queue (the tests, and trying the panel); the
default is `<home>/attention`.

## The Herdr mod

It ships in the repo at `core/herdr/attention/` (CONTRIBUTING says nothing about Herdr mods; this
is the proposed place: upstream's, next to `core/launchers/`). `bin/manager` links it into Herdr
on every run, the way it links `cos`: `~/.config/herdr-app/mods/attention` → the home's
`core/herdr/attention`, never over a folder or a link of something else. Being a link, a pull
updates it, and Herdr reloads it. The mod finds the CLI from where its link points.

- `{"part": "summary"}`: the block for the right column.
- no `part`: the Attention tab (`tab.new {mod: "attention"}`).
- `{"queue": "<folder>"}`: another queue (passed through to the CLI); `{"select": "<id>"}` opens
  on that item (the summary's titles use it).
- Key commands (`keys.json`: `"<key>": "attention:<command>"`): `next`, `prev`, `discuss`, `drop`,
  `open` (the tab); `close` closes the Discuss window.

The mod draws only; every read and write is the CLI. It re-reads when the queue folder changes
(`watchFolder`) and every 30 s while the window is visible.

## Decisions

- **Items are files in the home, not hub messages.** The list survives restarts and reboots, and
  can be read with any editor; the hub's spool (in `$XDG_RUNTIME_DIR`) does not.
- **Answers travel as hub messages, from `owner`.** The receiver is told it comes from the owner
  through Attention, not from an agent, and the message has no "answer it with send" line: the
  owner reads the agent's tab, not its messages.
- **A running agent is shown in a window, not moved.** Herdr's `terminal.show` shows a terminal in
  another pane only inside its own tab: given a pane in the Attention tab it jumps to the agent's
  tab instead (tried 2026-12-06). A window (`openOverlay {kind: "window", layout}`) holding the
  agent's terminal leaves it where it is and shows it over the right of the Attention tab.
- **Herdr doesn't see edits through the link.** A mod folder that is a link isn't watched, so
  `bin/manager` touches the link after linking it (Herdr then reloads the panel). Found when trying
  it: saving main.js changed nothing until the link was touched.
- **A resumed conversation gets the hub back.** The resumed session gets the same hub arguments it
  had (`hub.claude_args` with the home it ran with, and `--agent` when it was opened through the
  hub), so the owner can carry on and the agent can still report.
- **Items made automatically (agents Herdr shows as waiting), TODO.md, remote machines and a browser
  page are out of scope.**
