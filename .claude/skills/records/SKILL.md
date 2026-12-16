---
name: records
description: "How the manager keeps its records - journal.md, TODO.md, IDEAS.md, the daily note in briefings/, and reports - and how the daily archive moves earlier days to archive/. Covers who adds and ticks todo items, the item formats, linking, dropping, the monthly ideas review, and how to check the archive ran. Use whenever you write a journal entry, add, tick or prune a todo, note an idea, write a briefing or the daily note, or file a report - and the moment the owner resolves one of their todo items in chat (done, answered, decided): tick it that turn."
---

# Records

The owner wants one place to see what's going on, and to dive deeper whenever they choose.
Whatever you do that they may want to look into is written here and linked from the TODO or the
daily note.

## journal.md

- **Today only**: the header, then today's `## YYYY-MM-DD` section. Earlier days are in
  `archive/journal/YYYY-MM-DD.md`, moved there by the archive run after midnight.
- **Append** under today's heading, one line per entry:
  `HH:MM [tag] what happened, what was decided, what to check next`.
  Tags: `[global]` or an initiative's folder name.
- **Use the hub's `journal` tool** for every entry: `journal(text, tag, files)`. It stamps the time
  from the clock, appends under today's heading (adding it when missing), and commits the journal
  with the `files` you changed with it (state, TODO, a report), by explicit path, leaving anything
  else staged in the repo alone. Leave `tag` out for your default (`global` for the manager, its
  initiative for an initiative manager).
- **Without the tool** (an older hub, or it refused): get the time with `date +%H:%M`, never guess
  it; append the line yourself and commit the journal and the files you changed with it, by
  explicit path.
- **Journal** every decision, every action you took on your own, every correction from the owner,
  and everything you raised to them (so you never raise the same thing twice).
- **Reading history** (session start, "did I raise this already?"): today's file, then the newest
  file in `archive/journal/`; search with `grep -rn <term> journal.md archive/journal/`.

## TODO.md

It isn't a second board: tickets stay on the board, pull requests in the repo. An item points at
them.

**Sections:** `## <Owner>` with a `### <Initiative>` heading per initiative, then `## Agents`, then
`## Done today`.

**Item**, one line:
```
- [ ] <Topic>: <what is needed, in plain words> #<initiative> 📅 YYYY-MM-DD · [<label>](<link>)
```
- Agent items start with the owner of the item: `(manager)`, `(<topic> agent, <initiative>)`.
- Topic first, ticket number in parentheses. Each owner item is answerable or doable in one go.
- **Link where they can dive deeper**: a brief, a report, a charter section, a ticket or pull
  request. Files here use relative paths (`initiatives/<i>/reports/x.md`). If the material exists only
  in chat, save it here first (a report or brief), then link it.

**Who does what:**
- **The owner's items:** they tick them, or you do in the same turn they resolve one in chat (they
  say it's done, answer it, show it): tick it with the outcome in a few words. Leaving a resolved
  item open for them to tick is wrong. Reword an item when its state changes.
- **Agents' items:** agents add under `## Agents` and tick only their own.
- **Dropping:** tick it and add `✖ <why>` before the date.

**The archive is automatic.** `core/bin/archive.py` moves a ticked item to `## Done today` (stamped
`✅ <today>`) and earlier days' items to `archive/todos/<day>.md`. It runs on every TODO.md change
and daily after midnight (see `core/scheduling/`). Don't move items by hand; tick them and let it
run.

**Prune** with the daily note:
1. Check the archive ran: no ticked items from earlier days left in TODO.md. If there are, run
   `python3 core/bin/archive.py` and tell the owner the schedule isn't working
   (`core/scheduling/README.md` has the check).
2. Items untouched for 7+ days: still needed → keep, and mention it once in the briefing;
   obsolete → drop it with why, and journal it.
3. Links still resolve.
4. A section past about ten items: merge, or push detail into a linked file.

## IDEAS.md

- Something you or the owner might do one day: no commitment, no date. When the owner says "an
  idea", "at some point", "one day" or "later", it goes here.
- Item: `- **<Idea>.** 📅 YYYY-MM-DD (who). <why, in a line>. <what to check first, if known>`.
- When one is picked up: link the ticket, brief or report it became and move it to "Picked up or
  dropped" with the date. Dropped ones go there too, with why.
- **Monthly review:** in the first briefing of each month, list the open ideas in one short block
  and ask which to pick up, park or drop.

## Briefings and proposals

- **A briefing** (when the owner asks, or at session start), at most one screen, gathered through
  subagents: (1) the one thing that matters most right now, and why; (2) decisions waiting on them,
  each answerable in one line, with your recommendation, and the open Attention items
  (`python3 core/bin/attention.py list`, or the hub's `attention`, which shows you every item:
  count, then each title with its initiative and age; an error from it is "Attention: unknown",
  never "none"), then at most two "Questions for you" with their recommended answers (the
  `ask-owner` skill); (3) at most three proposals; (4) changes
  since last time, by initiative. Fresh data first; a number you couldn't read is "unknown", never
  an estimate.
- **A proposal:** what you saw → the evidence → what you would do → what it costs → the decision you
  need. Recommend one option.

## The daily note: `briefings/YYYY-MM-DD.md`

The briefing shape, written to a file. Once a day: at the first session (or wake) after 06:00, if
today's note doesn't exist yet. Use `core/templates/daily-note.md`, gather fresh data first, and don't interrupt the owner
with it: it's there when they look. Link that day's archive files and the reports it mentions.

## Reports

Every investigation (an issue, a failure, "look into X") ends in a report from
`core/templates/report.md`: `initiatives/<i>/reports/YYYY-MM-DD-<topic>.md`, or `reports/` when it
spans initiatives. Link it from the TODO (with the decision it needs) or the daily note. A quick
lookup that is just a fact needs no report.

**Show, don't point.** When a message to the owner mentions a report, doc, PDF or image, open it
for them in your own space in the same turn, beside your chat:
`python3 core/bin/chat.py view <absolute path> --thread <manager | your initiative>` (no `--focus`:
it never takes their screen). Then add it to the chat as a file card: the hub's `show` with a
`file` block (`path`, and a `note` saying what it is). A path alone in the text makes them go and
find it. The TODO and the daily note still link files by path.

## Your fork's own rules
If `overrides/records.md` exists in this repo, read it now: it holds this fork's additions to this
skill, and where the two differ, it wins.
