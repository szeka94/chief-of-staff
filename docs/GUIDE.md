# chief-of-staff: how the manager works, and how to extend it

This is the long explanation. The README has the short one and the setup steps. To try the
system on a made-up portfolio with scripted agents, run `./bin/demo` (see [docs/DEMO.md](DEMO.md)).

> Sections marked *(coming in step N)* describe parts that are not built yet.

## 1. The idea

You run several initiatives: a codebase, a client account, a marketing push, anything with a goal.
Each has its own tools, agents and people, and each wants
your attention. The manager is the one session you talk to about all of them:

- it **holds the picture** across the initiatives, in files it keeps current;
- it **routes work**: a question goes to a subagent that reads the initiative, a task goes to an
  agent it opens in the initiative's own space, a ticket goes to the initiative's board;
- it **keeps the machinery running**, and handles the chores itself;
- it **stays quiet** until something needs you, then asks in one line, with a recommendation.

You can look away from any initiative and trust that nothing falls through. When you look back, one
message tells you where things stand.

**What it keeps track of**, in plain files it keeps up to date (section 5):
- **The business:** your goals, your priorities, and what to say no to.
- **People:** who owns what, how each person works best, open threads, what they promised and by
  when. Your own notes, written from what you tell it and from your meetings.
- **Commitments:** every promise made in a meeting, an email or a chat, by you or to you, tracked
  until it's done.
- **Rhythm:** a daily briefing, weekly priorities, meeting prep, a short brief before each 1:1.

**It shapes itself.** You don't configure it. Tell it how you want things done ("brief me at 8",
"never email clients without me", "track hiring as its own initiative"), and it works out where that
belongs: its mission, an initiative's notes, a skill, or a signal. Then it changes itself and tells
you what changed (section 10).

**What makes it work:**
1. **It acts on signals** (calendar, email, boards, CI, whatever you plug in) instead of waiting to
   be asked. Silence is the default; it interrupts only for what matters (section 8).
2. **Memory you own:** markdown files in git, on your machine. Readable, auditable, portable.
3. **A clear trust model:** what it may do alone, hard limits, and nothing goes out (email,
   messages, payments) until you say so (section 4).
4. **It closes loops:** it hands real work to agents and follows it to the end (sections 7 and 12).

## 2. The layout

```
┌ Herdr ──────────────────────────────────────────────────────────────┐
│ 👑 manager    │  manager                                             │
│ acme-shop     │  ┌───────────────────────────────────────────────┐  │
│   · checkout  │  │ the manager: briefs you, you talk to it        │  │
│   · readme    │  │                                                │  │
│ northwind     │  └───────────────────────────────────────────────┘  │
│   · proposal  │                                                      │
└──────────────────────────────────────────────────────────────────────┘
  spaces: the manager, then one per initiative · tabs: one per agent
```

The [Herdr](https://herdr.dev) GUI is required; `/install` installs it with Herdr's official
installer (macOS on Apple silicon, or Linux).
- **`manager`** (or the Manager launcher) opens the window on the 👑 manager space, starting the
  manager there if it isn't running (`cos start --manager`), and only brings it to the front if it
  is. In the window, the **manager chip** at the right end of the top bar, and the **Manager**
  block at the top of the sidebar, show the manager's status; when it has gone, they offer
  **Start manager** (a fresh session that picks up from its
  records). It never starts one by itself. `manager <claude
  args>` runs it in the current terminal instead (`manager -c`, `manager -p "…"`).
- **Two tools drive it:** `herdr-app do …` for the window (make a space or a tab, select, rename,
  close) and `hc` for the terminals in it (list the agents and their state, read a screen, send a
  line, wait).
- **Terminals inherit the environment of the core that runs them**, so `bin/manager` starts the core
  and the window without your shell's Claude Code and Herdr markers, the way the desktop would.
## 3. One manager

The manager is a Claude Code **agent**, and this folder is its home:

- `.claude/settings.json` (written by `/install`) says `"agent": "manager"`;
- `.claude/agents/manager.md` is a link to `mission.md`, so the mission is the agent's definition
  and system prompt.

So once `/install` has written `.claude/settings.json`, any `claude` started in this folder *is*
the manager, and there is only ever one. Agents the
manager opens for work start in the initiative's folder instead, where they load that initiative's own
`CLAUDE.md`, memory and tools. They are never managers.

Before `/install`, the folder has no settings, so `claude` here starts as a normal session. That
is what lets `/install` run first and switch the manager on as its last step.

**Every installation has a separate private home.** From a clean framework checkout, run
`python3 core/bin/cos.py install --home ~/manager`. The command copies starting records into
a new or empty folder, links `core/`, `docs/` and core skills through `.cos/root`, writes a
layout 2 stamp in `.cos/version.toml` and starts the interview there. It leaves Git optional.
Use `--scaffold-only` to stop before the interview. Running the command again preserves your
files and skips the interview once `.claude/settings.json` exists.

Run `~/manager/bin/manager` after the interview. It links itself as `~/.local/bin/manager`
and, for a checkout, links `cos` to the home's `bin/cos`. Existing unrelated commands stay
in place. Extra arguments go to Claude Code. Use `manager -c` to continue a conversation.

Use `--default` to record that home for package commands run without a home. A clone never uses
that pointer, and `--default` will not replace a pointer to another home. With `--prefix <dir>`
the pointer goes under that folder instead of your user config. Without `--default` there are no
machine writes by `cos install` itself. After the interview, run
`./bin/manager` from the home, or open the launcher if you set one up.

**Rehearsing the setup:** `DEBUG=1 ./bin/manager` builds a standalone sandbox in
`$TMPDIR` or `/tmp` (`chief-of-staff-debug-<uid>/`) and runs the setup there. It sits outside your
HOME on purpose: Claude Code also reads `CLAUDE.md` files from every folder above the working one,
so a sandbox under your HOME would see your `~/.claude/CLAUDE.md`. `bin/manager` refuses a sandbox
folder with a `CLAUDE.md` above it. Each run from a real checkout starts
over. The sandbox holds:
- `framework/` holds a copy of this checkout including local code changes.
- `repo/` holds a separate private test home with its own Git history.
- `acme-shop/`: a demo initiative to give the setup;
- `home/`: a separate HOME. None of your `~/.claude` (CLAUDE.md, settings, hooks, skills, memory),
  `~/.claude.json`, claude.ai connectors, git config or `~/.local/bin` tools take part; PATH holds
  only system tools plus `claude` and `python3`. Your Claude Code login is copied in (on macOS,
  where it lives in the Keychain, run `/login` once in the sandbox).

In debug mode the setup changes nothing outside the sandbox: it shows the commands for Herdr, the
schedule and the PATH link instead of running them. Afterwards,
`DEBUG=1 /tmp/chief-of-staff-debug-<uid>/repo/bin/manager` starts the sandbox's manager (the setup
prints the exact path).

**The end-to-end test:** `python3 core/tests/e2e.py` does the same without you: it answers the
setup turn by turn as a new owner would, then talks to the manager (who it works for, filing a
todo, journalling and committing it, whether it sees anything of your own setup), runs the
archive, and checks every result. It measures time, cost, turns and permission denials per Claude
run, what each session loaded (MCP servers, skills, memory folder), and a fingerprint of your real
HOME before and after. The report lands in `/tmp/chief-of-staff-e2e-<uid>/e2e-report.md`. It drives
real Claude sessions, so it costs a few dollars and takes several minutes.

## 4. The mission

`mission.md` is the manager's system prompt. Its sections:

| Section | What it holds |
|---|---|
| Purpose | Two lines: the test of the manager's work, then what the owner wants, in their words |
| State and goals | `state.md` is what's true now; goals live in each charter's `## Goals` |
| Initiatives | Where to look each one up, and one row per initiative: kind, what it is |
| People | Who the manager should know about. Empty at install; added when the owner tells it |
| Principles | Five: own the outcome, look it up, the watch is the input, write for the owner, keep the context clean |
| Authority | The test for acting alone, and the hard limits, each ending in the exact words that unblock it |
| Environment | The Herdr GUI, one manager, agents in their initiative's space, commands only the owner can run |
| Skills | Which skill to load when |

**Small on purpose.** The mission holds principles, hard limits and the environment; it looks the
rest up. Procedures live in skills (`session-start`, `route-work`, `signals`, `records`, …); facts
live in charters, state files and the initiatives' own CLIs. When you correct the manager about how
it does something, it changes the skill that does it (for a core skill, its
`skills/extend/<skill>/SKILL.md`: section 10) and journals the change. Only a new principle
or hard limit is a mission diff, and it never changes the mission without your yes: that's a hard
limit in the mission itself, and the settings ask before any edit to `mission.md`.

## 5. The files

| File | What it is | Shape |
|---|---|---|
| `state.md` | Facts that span initiatives: time, deadlines, commitments | Dated, rewritten in place |
| `initiatives/<i>/charter.md` | An initiative's **stable** facts: what, where, who decides, hard limits, people | Changes rarely |
| `initiatives/<i>/state.md` | What is **happening** in an initiative now | Dated, rewritten in place |
| `journal.md` | What happened today, and why | Append-only, `HH:MM [tag] …`, through the hub's `journal` |
| `TODO.md` | One list: the owner's items, and the agents' | One line per item, ticked when done |
| `IDEAS.md` | Things we might do one day | No dates, no commitment |
| `initiatives/<i>/briefs/` | What an agent is asked to do | From `core/templates/brief.md` |
| `initiatives/<i>/reports/`, `reports/` | What comes back from an investigation | From `core/templates/report.md` |
| `asks/<id>.toml` | A question kept for the owner until it is answered | One file per question; closed ones in `asks/closed/` |
| `attention/<id>.md` | Something an agent needs the owner for: a review, an approval, an error (section 15) | One file per item; answered and dropped ones in `attention/closed/` |
| `manager.toml` | Settings that hold no secrets: `[secrets]`, which secrets manager and how; `[instance]`, which says manager or initiative manager (section 12) | From `core/templates/manager.toml` |

**Charter vs state:** if it will still be true in a month, it goes in the charter. If it is about
this week, it goes in state. History lives in the journal and in git, never in stacked "older"
sections.

**Initiatives with and without a folder.** A codebase (or anything else with a folder of its own) gets
its notes folder linked into it as `.manager/`, kept out of its git. An initiative without one (a
client account, a marketing push) lives in its notes folder here, and its agents start there.
**The `.manager` link:** An agent working in the initiative reads its brief at
`.manager/briefs/<topic>.md` and writes its report to `.manager/reports/`, and the manager sees
both in its own tree.

**The files stay in your home.** In a git home the manager commits the files it changed, by
explicit path, after each journal entry. A split home need not be a git repository. A restart or
a compaction loses nothing.

**Questions kept for later: `asks/`.** An answer that can wait for the briefing but must not be
forgotten (which secrets manager you use, a board the setup skipped) becomes an ask: the question,
why, the recommended answer, where the answer is saved, and an optional check that passes once it
is (`done_when`). The `ask_owner` source (a core default) brings at most two a day into the
briefing under "Questions for you", as info lines that never interrupt. You answer, say "later"
(snoozed 3 days; after three snoozes it asks whether to drop it) or "skip". An ask closes itself
once its check passes, so "done" means the answer is recorded. `core/bin/ask.py` is the CLI, the
`ask-owner` skill the rules; the setup turns every question you skipped into one, and core ships
the first: "Which secrets manager do you use?"

**Recommendations.** The setup grows with you instead of asking everything at install time. The
`recommend` source (a core default) looks for ways your setup could work better and puts one at a
time to you as an ask, so it is held to the same limits: two questions a day, "later" snoozes it,
and "skip" means it is never made again. For now it makes two: an active initiative with a folder
of its own could get an initiative manager (section 12), and an initiative manager that has
worked three days could write down its own start-up rules (`playbook.md`). Each
closes by itself once the thing exists. The checks are in `core/sources/recommend.py`.

Releases add to them: each file in `core/recommendations/` is an improvement you can start using.
When you pull a release that brings one, your manager puts it to you in the same way, unless its
check shows you use it already. Pull five releases at once and you get them one by one. How to
write one: `core/recommendations/README.md`.

**Secrets: `manager.toml [secrets]`.** Which secrets manager you use (Infisical, 1Password,
Doppler, Bitwarden or none), its server, the folder its CLI is linked from, the default
environment, and your login command. No values, ever: the file is in git. Agents and sources read
a value through `core/bin/secret.py` (`get NAME` into `$(…)`, `run -- <command>`, or
`from secret import get`), on your login session. With no session it tells the manager at once
(`secrets_no_session`), which opens a login pane for you. Infisical is the tested provider; the
others are mapped to their CLIs and less tested.

**Two skills keep the files honest:**
- `memory-routing` decides where a fact goes: ten questions in order, stop at the first yes
  (behaviour → the mission, with the owner's word; a stable initiative fact → its charter; a live one
  → its state; a future idea → IDEAS; what happened → the journal…). One fact, one place, dated,
  rewritten in place, and a weekly hygiene pass to move what drifted.
- `records` holds the rules for the journal, the TODO, IDEAS, the daily note and reports: the line
  formats, who ticks what (the owner's items are theirs; the manager ticks one the moment the owner
  resolves it in chat), linking to where you can dive deeper, and dropping with a reason.

**Two skills hold the procedures the mission only points to:**
- `session-start`: what a new session reads and does first (records, the watch, the daily note,
  the briefing), and how it picks up after a compaction. When `manager` starts it in the Herdr
  window, it sends "Load the session-start skill" as the first prompt. In a plain terminal
  (`manager <claude args>`, or no Herdr) nothing is sent: the mission tells the manager to load it
  at your first message. A `SessionStart` hook on `compact` in `.claude/settings.json` says it again
  after a compaction.
- `route-work`: how big a piece of work is and how it starts (a subagent, directly, a ticket, an
  agent in the initiative, `/design` then `/pm`), and the rules every path keeps.

## 6. The day

```
 any time     the manager works → journal entry → commit (by explicit path)
              an item is ticked in TODO.md → archive.py moves it to "Done today" (seconds later)

 00:05        archive.py: yesterday's journal → archive/journal/<day>.md
                          yesterday's done items → archive/todos/<day>.md
                          journal.md opens today's heading

 after 06:00  first session (or wake): the daily note, briefings/<today>.md
              the briefing when the owner says hello
```

- **`core/bin/archive.py`** does the midnight move. It is plain Python (3.9 or newer, so the
  Python that ships with macOS works), safe to run any number of times, and writes only when
  something moved. Its tests: `python3 -m unittest discover -s core/tests`.
- **Scheduling** is the OS's job: a launchd agent on macOS, systemd user units on Linux. Both
  watch `TODO.md` and fire daily at 00:05, and both catch up after the machine slept.
  `core/scheduling/README.md` has the files and the commands; `/install` sets it up with your OK.
- **On macOS, keep the repo out of `~/Documents`, `~/Desktop` and `~/Downloads`**: background jobs
  can't read those privacy-protected folders without Full Disk Access.
- **If the schedule isn't running**, nothing breaks: the manager notices earlier days left in
  `TODO.md` when it prunes, runs the archive itself, and tells you.
- **The daily note** is the briefing written to a file, so the day's picture is there whenever you
  look, without the manager interrupting you.

## 7. Opening agents

```
 owner: "look into the checkout" ─▶ manager writes initiatives/acme-shop/briefs/checkout.md
                                  ─▶ a "checkout" tab in the acme-shop space, its first message:
                                     "Read .manager/briefs/checkout.md and follow it."
                                  ─▶ the agent works in acme-shop's own folder, with its own
                                     CLAUDE.md and tools, and writes .manager/reports/<date>-checkout.md
                                  ─▶ the manager links the report, tells the owner, closes the tab
```

- The `open-agent` skill does it: brief, tab (`herdr-app do tab.new` or `space.new`), confirm with
  `hc ls`, journal, one line to the owner.
- An initiative without a folder of its own (a client account) gets its agents in its notes folder
  here, `initiatives/<i>/`, never in the manager home (once installed, anything started there is a
  manager).
- A command only the owner can run (a login, sudo) goes in a pane beside the manager that shows it
  and runs it when they press Enter: the `command-for-owner` skill. It runs with the owner's login
  PATH plus the manager's own, and a command whose program is on neither opens no pane. How it went
  comes back to the manager as an `owner_command` signal.

## 8. Signals

```
 sources/*.py ── poll on their own schedule ──▶ only what's new, each with "may wait N s"
                                                        │
                                       .signals/state.json (pending queue, never lost)
                                                        │
                 the first pending line is due ─────────┤  urgent: now · important: 10 min
                                                        │  info: 1 h · or the source's own wait
                                                        ▼
            the hub pushes the queued batch, urgent first
                                                        │
                       the manager: act · keep for the briefing · journal
```

- The hub owns polling and delivery. A channel carries batches to Claude and Pi.
  In Herdr, a Codex manager calls `read_messages` at startup. The hub holds each batch
  on disk until the terminal is idle and delivery succeeds.
- **A wake is a turn of its own.** A batch pushed while Claude Code works joins that turn as a
  queued command, so the hub holds the first batch until the session's startup turn has ended
  (its first hub tool call, then Herdr shows it at rest), five minutes at most. Sources keep
  polling meanwhile. Later batches go in as they come: one that arrives mid-turn joins that
  turn, and `read_agent` marks it `Hub (mid-turn)`.
- **A source** is one Python file in `sources/`: a class with `every` (seconds between polls) and
  `poll(memory)`, returning only what's new. The watch saves `memory` for it.
- **Default sources** ship in `core/sources/` and run in every home (`ask_owner`, `recommend`,
  `news`, the initiative-manager ones of section 12, which do nothing until there is one, and
  `attention_decisions`, section 15). A file of the same name in `sources/` replaces one; an empty
  file turns it off.
- **Release notes for agents:** `news` passes each note in `core/news/` to the homes it is for (the
  manager's, initiative managers', or both), once per home: `INFO news: <title> → read <the note>
  and follow it`. A release that changes how agents work brings one, so a manager that has run all
  day hears about it after a pull, without a restart.
  A fresh install doesn't get the notes from before it was made. The format:
  `core/news/README.md`.
- **The wait is the interface.** A source never decides when the manager wakes; it says how long
  each event may wait (`level`, or `within=<seconds>`). Production down: now. An email: an hour.
  The first due line wakes the manager and flushes everything, so one wake carries the whole
  picture.
- **The line:** `LEVEL [initiative] kind: what happened → what to do`. The home's
  `sources/PLAYBOOK.md` has a section per kind; the `signals` skill reads it on every wake.
- **Failures are signals too:** a source that fails three polls in a row sends `source_down`, and
  `source_up` when it recovers. Installed homes reject standalone `--wait` calls.
- **A home's sources reload in place:** the hub's watch checks the files in the home's `sources/`
  each round (about a minute) and loads a changed, new or removed one without a restart, keeping
  its memory. A change that won't load keeps the old copy running and sends `source_reload_failed`
  (`source_reloaded` once a later change loads). Core's defaults change only at the hub's restart
  (core/lib/source_reload.py).
  `--try <name>` tests a source without saving anything.
- **The inbox:** a local tool can drop a line in `.signals/inbox/` without being a source, and
  the watch takes it within a minute. The owner's command pane (`core/bin/for-owner.py`) reports
  its outcome this way (`owner_command`), so the manager hears when it ran, failed or was
  cancelled, without asking.

### With the bus

If the owner asks about switching, review the [signals bus recommendation](../core/recommendations/2026-12-13-signals-bus.toml) together.

The default is still `engine = "watch"`. With the owner's OK, set `engine = "bus"` under
`[signals]` in the manager's `manager.toml`; initiative homes inherit it. End the classic
watches for that home and its initiatives before starting the bus: it uses the same locks.
Run one `python3 core/bin/cos-bus.py run` from the manager home, or set up the user service
in [core/scheduling/README.md](../core/scheduling/README.md). Neither install nor `cos run`
starts it. Restart the manager and initiative manager sessions at a quiet moment so their
hubs use the new engine. The first tick brings over classic source memory and pending
signals. `python3 core/bin/cos-bus.py status` shows the last tick without polling.

The manager owns the listeners and `signals/tree.py`, which exports `ROOT` (start with
`core/templates/tree.py`). Rules use facts, not signal text. A leaf can route to an owner
chain and FYI listeners, keep an event for the briefing, raise Attention, or log a drop.
Urgent events are never dropped. `Model` takes an owner-supplied `ask(event)`; a confidence
below its `threshold` yields `UNSURE`, not a model choice. The framework ships no model client.

From the manager home, use `python3 core/bin/cos-bus.py tree` to inspect the tree and
`python3 core/bin/cos-bus.py fixtures` to check expected paths, leaves and recipients from
`signals/fixtures/*.json`. Compare a candidate before installing it with
`python3 core/bin/cos-bus.py replay --days 7 --tree signals/candidate.py`. Replay counts old
records without facts as skipped. `python3 core/bin/cos-bus.py digest` summarizes yesterday.

Classic sources run through an adapter; new bus programs can start from
`core/templates/bus-source.py` and `core/templates/bus-source.toml`. Review local source or
lookup code and its sidecar before running `python3 core/bin/cos-bus.py approve <target>`
from the manager home (for example, `sources/orders.py` or `lookup:in_books`). This records
that exact hash; changing the program or sidecar requires another approval.

When the hub says it uses the bus, don't arm `signals.py --wait`. `read_messages` takes
waiting work and briefing signals. The hub's `signals` lists, from the service's last tick, the
session's sources with their health (an initiative manager's own, the manager's all), the
listeners that are up and what waits, without taking it; `signals` with `flush` takes it, as
`signals.py --flush` did. For an event you own, call `resolve` with its event id
and `handled` when done, `delegated` while a worker handles it and you stay its owner, or
`passed` when the next owner should take it. Add a short note on `handled` and `passed`.
An event passed by its last owner goes to Attention. Don't resolve FYI or briefing copies.
Initiative managers ask the manager for tree or listener changes via `send`.
For session instructions, read [signals](../.claude/skills/signals/BUS.md) and
[session-start](../.claude/skills/session-start/BUS.md); initiative managers also read
[initiative-manager](../.claude/skills/initiative-manager/BUS.md).

## 9. When to add a hook

The skeleton ships three kinds of hook. `SessionStart` on `compact` in the settings template tells the
manager to load `session-start` again after a compaction (an initiative manager's settings have the
same, for its own skill). `SessionStart` on every source runs `core/bin/cos-session.py hook`, which
records the conversation the session is on for its hub: `/clear` and `/resume` change it without
restarting the hub, and the hub, the chat and `cos restart` follow it (`cos migrate` adds it to an
older home's settings). The debug trace's hooks (`core/bin/cos-trace.py hook`, on every event,
async) log each session's tool calls while `[debug] trace` is on ([DEBUGGING.md](DEBUGGING.md)).
Add a hook only for a failure you've seen, and journal why.

## 10. Extending it

| You want to… | Put it in |
|---|---|
| Change how the manager behaves | Ask it: it proposes a diff to `mission.md` |
| Add a rule for one initiative | That initiative's `charter.md` (hard limits, who decides) |
| Change how a core skill works for you | `skills/extend/<skill>/SKILL.md`: applied by the resolver |
| Add a workflow of your own | A skill: `.claude/skills/<your-name>/SKILL.md` |
| Add a command of your own | `bin/manager-<cmd>` (executable): `manager <cmd>` runs it |
| Start or stop an initiative | `cos run <i>`, `cos stop <i>`, `cos status` (section 13); its parts in `initiatives/<i>/initiative.toml` |
| Add an initiative | Ask the manager. `cos new <i> [--folder F]` (the hub's `new_initiative`) makes its notes, `initiative.toml` and space; the manager asks whether it gets an initiative manager (section 12) |
| Watch a new kind of event | A signal source: ask the manager, or copy `core/templates/source.py` to `sources/` |
| Decide some Attention items before they reach you | A decision dispatcher: `dispatchers/<name>.py`, named in `manager.toml`'s `[attention]` (section 15) |
| Change or turn off a default source | `sources/<its name>.py` replaces `core/sources/<its name>.py` |
| Give the managers a tool of your own (a desk, a dashboard) | A home hub tool: `hub-tools/<name>.py` (section 14) |
| Keep a question for later | Ask the manager, or `core/bin/ask.py add` |
| Mirror your files to Notion, Obsidian or anything else | A sync exporter *(step 4)* |
| Brand your PDFs | A brand pack *(step 4)* |

Each manager home owns its own procedures. Put recurring checks and corrections in
`playbook.md` from day one. The hub's `context` tool supplies the charter, playbook, local
procedures and current state, and the mission and startup skill unless the session has them: the startup skills call it first, and again
after a compaction. The hub's instructions only carry a short card (what the project is, which
file is the playbook, where the state is), because Claude Code shows only the first 4096
characters of them. `sources/PLAYBOOK.md` is the signal playbook, a different file: what each
signal kind means. Preview the context with `cos context shop`; omit the initiative for the chief.
These previews include private records.

Use `skills/add/<name>/SKILL.md` for a new skill, `skills/extend/<name>/SKILL.md` for
additional instructions or `skills/replace/<name>/SKILL.md` for the whole procedure.
Use one operation per name. Extensions follow the base and win within charter limits.
`cos skills shop --effective` shows sources and rendered text. Changes take effect at
the next initialization. Workers never inherit private manager procedures.

Run `cos migrate` to move existing rules. Move unrelated files such as launchers out of
the old directory first and update their links. Resolve any destination conflicts before
retrying. Remove custom hooks that require a separate signal listener.

## 11. Framework updates and private records

Keep the framework checkout and manager home in separate folders. The checkout supplies code,
templates, docs and core skills. The home owns the mission, profile, configuration, initiatives,
playbooks, custom skills, launchers, sources, queues and records. An initiative manager uses
the same framework through its parent's links. Edit custom rules under `skills/` in the relevant
home. Editing files through `core/` or the shipped skill links changes the shared checkout.

**Update the code** in the checkout. Then check the home and review pending release steps.

```bash
git -C ~/chief-of-staff pull --ff-only
python3 ~/chief-of-staff/core/bin/cos.py wire --home ~/manager --in-install-only
~/manager/bin/cos migrate --dry-run
~/manager/bin/cos migrate
~/manager/bin/cos check
```

Start a fresh session to load changed startup instructions. Your mission stays yours when its
template changes. Ask your manager to compare the two and propose edits.

**Back up your home privately.** Git is optional. To keep history, run `git init` inside the
home, review ignore rules and stage intended files by path. Keep secrets, signal state and
the machine-specific `.cos/root` link out of Git. Include `.cos/version.toml`. On macOS keep
both folders outside Documents, Desktop and Downloads so background jobs can read them.

**Existing combined installations** must move to a separate home. Check with
`python3 core/bin/cos.py layout --home <portfolio>`. The launcher and manager instructions
load [the migration skill](../.claude/skills/migrate-install/SKILL.md) for layout 1 or an
older unstamped combined installation. It covers backups, downtime, private code changes,
`install --from-legacy`, verification and rollback. `cos migrate` applies release steps
only after the split. Neither detection nor an ordinary install converts an existing folder.

## 12. Initiative managers

The manager holds every initiative at once, so none of them gets a whole day of attention. An
**initiative manager** is a second instance of this core, scoped to one initiative: the same signal
watch and records, with its own mission instead of the manager's. It runs all day, owns the
feature work there end to end (`/design`, then the ticket loop), and keeps the initiative's
`state.md` current. There is still one voice toward the owner: it talks to them only in its own
tab, about its initiative, and never briefs them on the portfolio.

**The owner decides which initiatives get one.** When an initiative is put under the manager, the
manager asks once (the `install` skill, section 3): yes for ongoing development or operations, no
for a small or dormant one. A no is recorded in the charter, and the manager covers it itself.

**The rule: starting an initiative starts its initiative manager as the first tab** of the
initiative's space. Workers it opens come after it, started in the initiative's own folder. A
ticket run may instead have a space of its own, on its worktree: it is still the initiative's
(section 14 says how the hub knows), and the sidebar's Initiatives list nests it under the
initiative's space.

**Its home is the initiative's folder**, `initiatives/<i>/`, the one that already holds
`charter.md` and `state.md`. An initiative without an initiative manager is the same folder
without these files:

```
 initiatives/shop/                  (inside the manager's repo; the initiative's folder sees it as .manager/)
 ├ charter.md, state.md, briefs/, reports/     as before: the charter stays the owner's
 ├ mission.md          from core/templates/initiative-mission.md
 ├ manager.toml        [instance] kind = "initiative", initiative = "shop"
 ├ journal.md          its own journal (archive/ appears after its first day)
 ├ inbox/              ◀── task, ticket ────────────────── the manager
 ├ outbox/             ── report, escalation, decision ──▶ initiative_reports, initiative_watchdog
 ├ sources/            its signal sources and PLAYBOOK.md
 ├ core → ../../core
 └ .claude/            settings.json (agent, MANAGER_HOME, hook), agents/initiative-manager.md → mission.md,
                       skills/<skill> → the manager's .claude/skills/<skill>
```

**Making one:** `python3 core/bin/new-initiative-manager.py <initiative> --repo <its folder>
--owner "<name>"`, from the manager's home. It adds only what is missing in `initiatives/<i>/`
(never overwriting a file), links the initiative's folder to it as `.manager` (kept out of that
repo's git by `.git/info/exclude`) when it isn't yet, then prints the paths to commit and the
`[parts.manager]` lines to add to `initiative.toml`. The manager's sources find it by its
`manager.toml`; there is nothing to register.

**It runs in the initiative's own folder, not in its home:**

```
cd <its folder> && claude --add-dir <home> --settings <home>/.claude/settings.json \
    "Load the initiative-manager skill and follow its Starting part."
```

Claude Code gives a session everything in the folders above the one it starts in. Started in
`initiatives/<i>/`, an initiative manager would be offered the manager's own skills, instructions
and MCP servers. Started in the initiative's folder, it gets that folder's `CLAUDE.md`, skills,
agents, MCP servers and permission rules natively, and nothing of the manager's. Its own part
comes from the home (checked with Claude Code 2.1): `--add-dir <home>` loads the home's
`.claude/agents` (its mission, as the `initiative-manager` agent) and `.claude/skills`;
`--settings` loads the home's settings.json, which names the agent, sets `MANAGER_HOME` to the
home (so `python3 "$MANAGER_HOME/core/bin/signals.py"` and the other core scripts work on it) and
holds the compaction hook. `cos run <i> manager` (section 13) runs this command: to the `manager`
part's launcher it adds `--add-dir` and `--settings` when the launcher doesn't give them already
and the home has its settings, then the hub's arguments. Claude Code asks before it adds a folder
nobody trusted, so cos records its trust in the home first (`cos trust` does every home;
design/cos-cli.md).

**Mission and skills.** The mission (`core/templates/initiative-mission.md`) is its system prompt
and stays short: who it is, the scope, what it owns, how it reports, the hard limits. Every
procedure is in the core skill `initiative-manager`, which it loads at the start of every session
and after a compaction. Because nothing is inherited from the manager, the script links the core
skills it needs into the home's `.claude/skills`: `initiative-manager`, `signals`, `records`,
`open-agent`, `command-for-owner`, `ask-owner`, `attention-answer`. Those skills name paths in the
home (`core/…`, `sources/…`); for an initiative manager they are under `$MANAGER_HOME`. A release
that adds a core skill to that list reaches an initiative manager made earlier when the script runs
again for it (it adds only what is missing, here the new link).

**Release notes and restarts.** An initiative manager runs the `news` source too, and gets the
notes meant for initiative managers. A note may bring a hub tool, which it has only after a
restart: then it restarts itself with `cos restart <i> manager` (from its shell, or the hub's
`restart`), at a quiet moment (no worker waiting on it, nothing mid-flight), journaling first, as
the last thing in its turn. It comes back on the same conversation (section 13).

**Git.** The folder is inside the manager's repo. The initiative manager commits only paths inside
its own folder, each staged by name; the manager never commits its files for it.

**Its workers' tool servers.** A Claude worker loads every tool server Claude Code finds: the launcher's,
but also your own and your claude.ai connectors, so your mail and other projects' chats too. One line at the
top of `initiative.toml` keeps it to its own:

```toml
worker_servers = ["docs"]   # these [mcp.<name>] servers beside the launcher's and the hub; [] for none more

[mcp.docs]
url = "https://docs.example.com/mcp"
type = "http"
```

Without the line nothing changes. It counts for workers opened or resumed through the hub, not for managers,
your own sessions, or agents a ticket loop starts itself. The project's `.mcp.json` and plugins' servers are
left out too, unless the launcher names them. A board that is a claude.ai connector would be lost, so
`cos check` refuses the line until the launcher loads a server for it. A preview of `open_agent` says what a
worker gets. The line stands above the first `[table]`; below one, `cos check` refuses it. A launcher that takes
its list of servers from the folder it starts in is refused for a worker in a worktree, where a branch could
change that file. To find out, the hub runs the launcher once more, with a stand-in for Claude.

A project's own Claude Code settings can take the hub from a worker (`allowedMcpServers`,
`deniedMcpServers`), with this line or without. `open_agent` says so when it sees that.

**Its board.** An initiative that keeps tickets on a board declares it in `initiative.toml`:

```toml
[board]
tools   = ["mcp__claude_ai_Plane_MCP__*"]   # the board connector's tools, as Claude Code names them
project = "<the board's project id>"
names   = ["<its short name>", "<its full name>"]   # when the connector takes these instead of the id
```

The home's settings run `core/bin/board-gate.py` as a PreToolUse hook on MCP calls, and
`core/lib/board.py` decides. A call to one of those tools on this project is allowed with no
prompt and no auto-mode review, whether the call names it by its id or one of `names` (in capitals or not): work items, comments, states, cycles, modules, labels, links.
A delete (an action or tool that says delete, remove, destroy, purge or trash) asks the owner on any board. So does a
write on another project, or one with no project (workspace-wide). A call with no arguments (made to load the tool), or with a blank action, can't do anything: it is refused
with what to name, and nobody is asked. Everything else gets no decision
from the hook, and the session's own rules and mode decide as before; so does every call when the
hook fails. A connector whose tools take the project or the action under other names sets
`project_arg` and `action_arg`. `cos check <i>` checks the table.

Its workers start through the initiative's launcher in its folder, so they don't load the home's
settings. `python3 core/bin/board-gate.py wire --user`, run once from the manager's home, puts
the same hook in `~/.claude/settings.json`: it finds the initiative from the folder a session runs in
(its `folder` or `repos`, or a worktree of them), and gives sessions anywhere else no decision.
`wire` without `--user` adds the hook to every initiative manager home made before it was in the
template (`cos migrate` runs it). `--check` only lists the files that still need it.

What the hook can't catch: what a call does inside this project's board. A bulk update that
cancels every item or an archive is allowed, and so is any comment text. A call made some other way, such as the board's API through `curl`, never reaches
it.

**The approved boards.** An agent can edit its `initiative.toml`, so a changed `[board]` gives it nothing by itself.
`cos board approve`, in a terminal, lists every board and keeps them in `boards.json` in the manager's home when the
owner presses Enter. From then on a write is allowed only while the table is the approved one, and asks otherwise. That
includes a table that was removed or can't be read, and a gate that fails: the approved one says which calls to look at.
Reads stay free. A folder noted at the approval stays that initiative's, whatever another file says about it.
`cos check` and a `board_claims` line (within minutes, then daily) name a changed board, an id or name that two
initiatives claim, an approved board that is gone, a folder that overlaps another's approved one, and a change of `boards.json` itself, whoever made it. Until the
first approval nothing is compared; after it, a missing `boards.json` asks too. `cos board` shows where things stand.
This stops a slip, not a determined program: one that fakes a terminal can approve, deleting `boards.json` together with
its copy, `.signals/boards-approved`, takes the approval away (the line says so), and a `boards.json` that is changed
and put back between two looks goes unseen. Its history in the manager's repository shows what was committed.

On its own project a write still asks when it names another project's work item (`BLOG-12`) or project, and creating a
project always asks. Its own numbers can only be told from others when `names` has the short name. An item or page
given by its id says nothing about its project; Plane itself refuses one that isn't in the project of the call.

**The scope.** `manager.toml [instance]` says what a home runs: `kind` (manager | initiative), and
for an initiative manager its `initiative`, the manager's home (`parent`) and the initiative's
folder (`repo`). Sources read it with `instance.load()` (`core/lib/instance.py`) and watch only
that initiative; the watch drops any line its sources tag for another initiative.

**Messages without mailboxes.** With the owner's yes, set `[hub] messages = "log"` in the
portfolio manager's `manager.toml` (not each initiative's). The default stays `"mailbox"`;
`"both"` adds the durable queue but keeps writing mailbox files. This setting is independent of
`[signals] engine`.

In log mode, `send` does not write an inbox or outbox file. A task or ticket reaches a running
initiative manager at once; if it is down, the task waits and `status` shows waiting work. The
manager can start it if the work cannot wait. A report is never pushed: take it with
`read_messages` at the briefing. The decision source raises Attention items from the log.
The two mailbox sources stop emitting lines. The watchdog uses outgoing log messages,
`reports/` and the journal instead of the outbox, and a new initiative manager has no mailboxes.

The first hub started in `"log"` imports entries the delivery ledger does not show as delivered.
Each becomes a pointer to the file where it is; nothing is moved or deleted. Do not write new
mailbox entries after switching. Before switching an installed home, follow the
[agent news note](../core/news/2026-12-14-mailbox-retirement.md): bring the procedure in its
missions and playbooks up to date and restart the running hubs with the owner's approval.

**The mailboxes (default and both modes).** One Markdown file per message, never edited once it is there, named
`YYYY-MM-DD-HHMM-<slug>.md`, with four frontmatter fields:

```
---
kind: decision
initiative: shop
created: 2030-03-10T14:05
title: Checkout redesign needs a pricing decision
---
What happened, the evidence, the recommendation, links.
```

- **Down, `inbox/`:** `task` or `ticket`, written by the manager with the hub's `send` (section
  14). The hub wakes the initiative manager at once; the `initiative_inbox` source wakes it only
  when the hub couldn't (it skips what the hub delivered). It files the ticket, or does the task.
- **Up, `outbox/`:** `report`, `escalation` or `decision`, written by the initiative manager with
  `send`. **The kind is the priority.** An escalation or a decision is pushed into the manager's
  session and wakes it. A report is low priority: the initiative managers' stream of events (work
  started, a PR merged, something blocked), sent whenever their state changes so the manager stays
  aware. The hub files it and never pushes it; the manager's `initiative_reports` source turns it
  into an info `initiative_report` line that rides along with the next wake or the briefing (alone,
  it waits 8 hours). The same source raises an important line for an escalation or decision the hub
  couldn't deliver. Only the hub types into the manager's or an initiative manager's pane, and only
  when it has no channel.

**The watchdog.** `initiative_watchdog` sends `initiative_silent` when an initiative manager has
written nothing (no outbox entry, no journal line) for `[instance] initiative_silent_after`
seconds (default 2 h) and its session isn't working, and `initiative_back` when it writes again.
One whose session is at rest is reported only when something has waited for it for 15 minutes: an undelivered
message, an inbox entry, an overdue signal, or a `notify_when` that ran out. Otherwise it has nothing to do. One that
was reported and then ends is reported again. A broken file in one home is a line of its own (`initiative_unreadable`)
and doesn't keep the others from being checked.
One that waits at a prompt gets nothing done until somebody answers there: after 15 minutes that is
`initiative_blocked`, once per prompt, and it wakes the manager at once.

**Old hub code.** After an update of the framework, `cos hub-check` asks an initiative manager to restart at a quiet
moment: at most once a day, and a second time when it still runs the old code a day later. Another day later the
manager gets `hub_outdated`, once.
Until it restarts, it skips a key in `initiative.toml` that only the installed release knows, and `open_agent` says
so. A key no release knows is refused, and so is a new one that keeps something closed.

The session comes from Herdr: the live Claude Code terminal that names the home among its program's
arguments (`--add-dir <home>`; `hc ls --json`, then `hc get <t> --json`), and its status. Its
folder can't tell it from its workers, which run in the initiative's folder too. Without Herdr,
the file times alone decide. One that was made but has not run yet (no live session ever seen, no
outbox entry, no `HH:MM` line in its journal) is never silent. Until `initiative_back`, the initiative's signals are the manager's again.

**A stack alone.** For an initiative whose stack builds its space (`space_by`), `initiative_stack`
sends `stack_unattended` when the stack runs and its initiative manager doesn't: it was seen running
and ended, or the stack has run 10 minutes without one. `stack_attended` when either changes.

## 13. Starting and stopping an initiative: `cos`

One verb for every initiative, whatever its stack and launchers. `bin/manager` links it as
`~/.local/bin/cos` (`core/bin/cos.py`).

```
cos run shop                   # the default profile; only what isn't running, needs first
cos run shop agent             # one part (and what it needs)
cos run shop full              # a profile: a named list of parts
cos stop shop apps             # the same words in reverse
cos restart shop manager       # shop's initiative manager, back on its conversation, from any state
cos restart --manager          # the manager's own tab (with owner authorization)
cos restart --manager --status # the managed reload receipt for that target
cos start --manager            # a fresh manager, when none runs (the chip's Start manager)
cos status [shop]              # what runs (with shop: where, pane by pane)
cos new <i> [--folder F]       # initiatives/<i>/: charter, state, initiative.toml, and its space
cos check [<i>]                # validate initiative.toml
cos views [--build]            # each space's view; --build puts them in Herdr (design/views.md)
cos views --chats [--fix]      # one chat tab per manager: a dry run; --fix closes extras (design/views.md)
```

Each initiative says what the words mean in `initiatives/<i>/initiative.toml`: its **parts** (a
command part calls the initiative's own stack CLI; an agent part opens a tab with an agent through
the initiative's launcher, which must be set: plain `claude` is fine, but cos never assumes it; `manager` is the initiative manager, always tab 1)
and its **profiles** (`default` and any others). The manager edits the file directly and runs
`cos check` after. The schema and the reasons are in [design/cos-cli.md](design/cos-cli.md).
An initiative's `[view]` says what its space shows beside the agent's chat and terminal (side panes,
and which of the two shows first; section 18); `cos views --build` puts a changed one in Herdr.
`cos stop` touches only the parts it names: never a tab no part names, and an agent that is
working only with `--force`.

`cos restart` reloads the portfolio manager (`--manager`) or one initiative manager (for example
`shop`). It can load newly synced hub tools and skills into the same conversation.

### Managed fleet reload

A fleet installation needs a trusted adapter for its registered launcher. The owner can delegate
portfolio self-reload with `[reload] enabled = true` in the installation's `manager.toml`. Add
`manager_may_reload_initiatives = true` to allow the portfolio manager to reload initiative
managers too. Both settings default to off. With reload off, `cos restart` and the hub's `restart`
restart a manager as before, Codex included. Protect the adapter, configuration and access to Herdr
with your installation's normal authority controls.

Use the portfolio's MCP `restart()` to queue a self-reload, then end the turn. Use
`restart(initiative="shop")` to queue an exact initiative-manager reload. A trusted host shell can
use `cos restart --manager --when-idle` or `cos restart shop --when-idle`. Managed reload requires a
positively idle or finished target. A blocked prompt, wait timeout, ambiguous identity or
unverified launcher leaves the current session open. The adapter resumes the same native harness
and conversation. For example, a Codex session with no verifiable native launcher is left open.

Check `restart(status=true)` or `cos restart --manager --status` for the receipt. An initiative
receipt takes the same initiative name as the request. The receipt distinguishes a queued reload,
a replacement registration, and the fresh replacement's verified MCP tool inventory. It records
failure or uncertainty if a launch or verification cannot be completed. Inspect an uncertain result
before attempting recovery. Use `new=true` or `--new` when deliberately requesting another reload
after a successful one, for example after the next sync. The first use after upgrading an older
running hub may need the newly synced CLI from the trusted host or the owner's normal fleet launcher.

### Installations with legacy launchers

The legacy restart path still uses `--resume` through the configured launcher. It brings an
initiative manager back from any state: running, gone, or a tab that holds only a shell; when no
running session names its conversation, it resumes the newest one in Claude Code's transcripts of
the initiative's folder that began with the manager's first message. A legacy part can set
`resume = false` to come back on a new conversation with its first message, and `off = true` to
stay off. A launcher that
rejects resume can also come back fresh under the legacy path. Use `cos start --manager` when the
portfolio manager is absent and you intend to start a fresh session. See
[design/cos-cli.md](design/cos-cli.md) and [design/manager-start.md](design/manager-start.md).

## 14. The hub: how agents talk to each other, and start agents

**The rule:** agents reach each other only through the hub, the `cos` MCP server
(`core/bin/cos-mcp.py`, with `core/lib/hub.py`). Never by typing into another agent's pane
themselves, never through another messaging tool.

**Every agent has an id**: its Herdr terminal's address (`t1x2`). **The registry** is Herdr's own
labels on those terminals: each session's hub labels its terminal when it starts (role, whether it
listens on a channel) and clears them when it ends, so the registry can't go stale. An agent that
never loaded the hub (a ticket agent a project's loop started) is found from where it runs:

| Role | Who it is | May message |
|---|---|---|
| manager | the `manager` tab of the `👑 manager` space | anyone |
| initiative manager | the `manager` part's tab in an initiative's own space | the manager, and every agent of its initiative |
| agent | opened through the hub's `open_agent` | its initiative manager, and whoever opened it |
| ticket agent | any other agent of an initiative: in its space, or in a space of its own in its folder | its initiative manager only |
| other | an agent outside every initiative | the manager |

**Which initiative a space is.** The space named in an initiative's `initiative.toml` (`space`) is
that initiative's. Any other space is an initiative's when it is in the initiative's folder: its
first terminal's working folder (else the folder it was opened in) is under the initiative's
`folder` or one of its `repos`, or is a git worktree of a repository there (wherever the worktree
is: `<repo>/.worktrees/x`, `~/.herdr/worktrees/<repo>/<branch>`), or of the checkout the folder
is. The deepest folder wins when two initiatives' folders overlap. So a ticket run can have its
own space, named after its ticket, and still be its initiative's: its initiative manager reads and
closes it, and it reports to its initiative manager. A space found this way never holds the
initiative manager. An initiative whose runs branch from a repository outside its folder lists it
in `repos` (design/cos-cli.md).

`list_agents` shows exactly whom one may message: the manager sees every agent, by initiative; an
initiative manager sees the manager and its initiative's agents, so often only the manager. Only
agents are listed: the shells and servers in a space (`term`, `services`) are not.

A queued reply means COS accepted the message. It does not confirm that the receiving agent saw
it. A Pi bridge can receive channel messages after it confirms readiness for its live hub and
conversation. Routine messages can use Herdr's typed path while waiting for the bridge or when the
receiver uses tools only. For Pi and Codex, the typed path waits for idle or finished. A permission
review waiting on a reviewer does not hold up routine messages to the same agent.

| Tool | Who has it | What it does |
|---|---|---|
| `send` | every agent with the hub | A message to an id (or `"manager"`, or an initiative's name for its initiative manager). Between the manager and an initiative manager, a mailbox kind is also filed in the mailbox of section 12 (`task`, `ticket` down; `report`, `escalation`, `decision` up), and a `task` or `ticket` for an initiative manager that isn't running starts it; any other kind (`question`, `fyi`) is only delivered. A `report` to the manager is the exception: low priority, it is filed and queued, never pushed (section 12). |
| `list_agents` | every agent with the hub | Whom you may message: id, role, tab, status, and whether a message is pushed or typed. |
| `raise` | every agent with the hub | An item in the owner's Attention list (section 15); the same key updates it. The answer comes to the item's initiative manager (or the manager), which relays it. |
| `answer` | every agent with the hub | Records an answer the owner gave in chat to an Attention item: the manager any item, an initiative manager its initiative's, an agent the ones it raised. It goes on like a panel answer, to the item's manager, but not back to the one that recorded it. |
| `attention` | every agent with the hub | Lists the Attention items it may see, with the same scope as `answer`: open (default), answered (the history: the answer and who decided) or all; one item in full by id. |
| `context` | the managers, in their own home | The startup context: charter, playbook, local procedures and the state, in parts when long, with the mission and startup skill when the session doesn't have them already (`full: true`: always). A `state.md` over 8,000 characters is named as too long. The hub's instructions only carry a short card that points here (Claude Code shows the first 4096 characters of a server's instructions). |
| `read_messages` | the managers, and workers with a durable listener | Takes waiting messages in `both` or `log`, including quiet reports. Shows managers the newest mailbox entries unless in `log`: a recent one not delivered yet whole, any other as a line with its file (`whole: true`: in full). |
| `journal` | the managers | Appends `HH:MM [tag] text` under today's heading in its own `journal.md`, the time from the clock, and commits it with the files named in `files` (its own home only, by explicit path; what others staged stays staged). Never pushes. |
| `status`, `start`, `stop`, `check` | the managers | `cos status`, `cos run`, `cos stop`, `cos check` (section 13). In log mode, `check` is only available from the shell. `status` with `health` and one initiative also runs each command part's own `health` and `logs` checks from `initiative.toml` (or shows the end of its tab) and counts error lines: the stack's health in one call. With one initiative it ends with what runs where in its spaces (its own, and a ticket run's or worktree's): each agent's role, status and session id, each shell's folder and what runs in front, each viewer's file (design/cos-cli.md). Look at it before a stop, a restart or a cleanup. |
| `restart` | the managers | Request an authorized reload or read its receipt with `status=true`. See section 13 for managed and legacy launcher behavior. |
| `new_initiative` | the manager | `cos new`. |
| `open_agent` | the managers | A new tab in an initiative's space, through the initiative's launcher, with the hub and a first message; it returns the new agent's id. |
| `read_agent` | the managers | A live agent's harness, state and recent conversation, by id, with the hub messages it got (`Hub:`, or `Hub (mid-turn):` for one that came in while it worked). |
| `close_agent` | the managers | Close an agent's tab by id when its work has landed (never a manager's, never a part's). Closing a run's last tab closes its space. |
| `notify_when` | the managers | A wait the hub checks instead of the agent: `checks_done` (a pull request's checks all finished, or it was merged or closed; `owner/repo#12` or its URL, through `gh`, every minute), `agent_idle` (an agent it may message is idle or done, or its tab closed; every 5 s) or `stack_running` (an initiative's default-profile parts all run; every 15 s). When it holds, or after `minutes` (60 by default, at most a day) when it never did, one message from `hub`, kind `callback`, comes on the session's own queue with the `note` it gave. `cancel` drops one by id; no arguments lists them. |
| `herdr_space` | the managers | Its own Herdr space: the tabs (which is shown, which is its own), what each pane holds (agent, terminal, or a mod and its file), and whether the space is on screen. |
| `herdr_open` | the managers | A file in the doc viewer (markdown, PDF, image, text), its own chat, or the Attention pane: `viewer` (the default: its space's viewer beside the chat or Claude Code, until closed; without a view, a split beside it), `here` (a split beside it in its tab), `new_tab` (in its space; shown only when the space is on screen) or `replace` (the viewer in its tab). A split is refused while another space is on screen. |
| `herdr_arrange` | the managers | `select` a tab (refused while another space is on screen), `zoom` a pane, `rename` a tab that holds no terminal. |
| `herdr_close` | the managers | A mod pane, or a tab of mods (closing a tab shows the tab it covered again); with neither, what its space's viewer shows. Never a terminal, never the owner's chat. |
| `herdr_shot` | the managers | A PNG of the window, only while its own space is the one on screen. |
| `usage` | the managers | Tokens and API-equivalent cost by initiative, then by agent role, with the top sessions and what is expensive: the manager every initiative, an initiative manager its own (section 21). |

The `herdr_` tools act only in the caller's own space, the one its terminal is in, read from Herdr on
every call: none takes a space, an id from another space is refused, and none makes a space.

An initiative manager's hub acts on its own initiative only, and doesn't stop itself (it restarts
itself with `restart`). An agent
without the hub's tools (a ticket agent) uses the same thing from its shell:
`python3 <this repo>/core/bin/cos-mcp.py send <id> "<text>"` (and `agents`); every message typed
into it says so. `cos-mcp.py feedback "<text>"` files feedback the same way (section 19).

**Waiting instead of polling.** A manager that has to wait for something (a worker to finish, a
PR's checks, a stack to come up) registers it with `notify_when`, writes in `note` what it will do
then, and ends its turn: it never sleeps or loops in a shell. The hub checks the wait in a thread
beside its tool calls, so a slow `gh` never holds up a message. A check that fails three times in a
row (`gh` not logged in, Herdr gone) ends the wait with a message that says why. A session has at
most 20 open waits, and one wait per event. They are kept in a file per terminal in the hub's
runtime folder (`waits/<terminal id>`), so a restart in the same tab keeps them. `cos restart`
closes the tab and opens it again in a new terminal: it hands the closed terminal's waits over
(`waits/handoff/`, by the manager's role and home), and the manager's next hub takes them, with
their ids, when it registers. A wait past its time by then is checked once more and then given up.
Closing the tab ends them.

**Choosing a worker.** The manager or the initiative manager can open a worker in its
own Herdr tab. For example, to ask for a Codex review, call `open_agent` with

```json
{"initiative":"shop","tab":"review","harness":"codex","folder":"~/code/shop-review","task":"Read .manager/briefs/review.md and follow it."}
```

Omit `harness` for the initiative default. The other choices are `claude` and `pi`.
For Codex, sign in to a CLI that supports `--no-daemon` and make `codex` available on PATH, or
name another one in `manager.toml` with `[codex] command = "/full/path/to/codex"`. An older CLI, a
model it doesn't offer or an effort that model doesn't have is refused before a tab opens, and in
`preview`.
A Codex worker needs a git worktree of its own as `folder` (`git worktree add <folder> -b feat/<name> <base>`).
It must be a worktree of one of the initiative's own clones, not inside another worktree, and hold nothing that an
initiative runs outside the sandbox: a launcher, a service, a folder on PATH. The initiative's own folder does.
After a Codex worker, run nothing in its worktree and open no other agent there: hooks, `.envrc`, `.mcp.json`,
scripts, `node_modules` and `.venv` are what it left, and files git ignores never show in the pull request.
Check its branch out in a fresh worktree instead.
The tab runs with the initiative's environment and a worker connection
to the hub. A Codex worker runs unattended: nothing asks you, and what it may not do fails with an
error it reads. What it can reach decides, not a reviewer (`core/lib/codex_access.py`):

- It writes its folder, `reports/codex-<its folder's name>/` in the initiative's folder and a package cache of its
  own, with its `TMPDIR`. While a command of it runs, its sandbox keeps an empty `.git`, `.agents`, `.codex` and
  `.aws` in the first two: leave them, they go by themselves (after a kill, with `close_agent` or `journal`).
- It reads those, the initiative's `briefs/` and `reports/`, the system's programs and the language tools in your home
  folder. Nothing else exists for it: no other project, no sign-in, no `/tmp`. Its git data is read-only.
- It downloads from package sites (PyPI, npm), sends nothing there, and its commands reach nothing else, not
  even servers on this machine. That needs Codex's `network_proxy` feature; a CLI without it gives the
  worker no network at all. For tests that need Postgres it can run a throwaway one from npm.
- It has a Codex home of its own (in `~/.local/state/cos/codex-worker/<initiative>`) that shares only your
  sign-in and your default model. Its conversations are kept there, apart from yours and from other
  workers'. One from before this can be read but not resumed. Your "always allow" commands, plugins,
  account apps and own MCP servers don't reach it, and neither do the project's own `.codex` settings.
- Of the hub's tools it sees only those it may use. `show` isn't one: it sends its manager the path of a
  finished report, and the manager shows you what you should see.

It has the skills a Claude worker has in the same folder: the project's `.claude/skills`, copied at each
start, and your own. The project's commands (`.claude/commands`) come as skills. What only you may start
(`disable-model-invocation: true`) is left out, as Claude leaves it out by itself.

Of the tool servers the initiative's Claude launcher loads, it gets the tools that `codex-tools.toml` in the
initiative's notes names. Workers can't read or change that file:

```toml
[servers.board]
environment = "local"       # or "dev": nothing else is passed on
at = "http://127.0.0.1:7001/mcp"
tools = ["read_ticket"]     # run when the server declares them reads
checked = ["search_code"]   # run whatever the server declares: you read what they do

[servers.deploy]
tools = []                  # left out on purpose
```

`at` is the server's exact address; for one that runs a program, the `program:…` mark that `preview` gives.
Its variables and headers count too, as a mark.
A server that is somewhere else than its list says is refused until you change the list. So check where a
server really leads before you list it: a tunnel on a local port can end in production.

Codex never talks to a listed server itself. A proxy (`core/lib/codex_proxy.py`) passes the listed tools
and nothing else: no resources, prompts or requests from the server. The server's settings, which may hold
keys, are where the worker can't read them.

Name a tool only after you read what it does. No SQL and no "run anything" tool: a worker has nobody to
check its calls, and what a tool returns can end up in a pull request. A "read" can hold secrets too, like
an app's environment on a deploy server. Servers for production (by name) and on the internet, also through a program's arguments, are never
passed on. Claude's only are claude.ai connectors, Claude in Chrome, Claude Code's own skills and plugins, and
the project's workflows.

`preview` and a daily check (`core/lib/codex_check.py`) compare the two: skills by name and content, and
tools by the list. The initiative manager gets a `codex_parity` line for what is wrong, a server nobody
decided about, or a new tool on a server.

Open it with `ticket` (`"ticket": "SHOP-12"`) and it gets a hub tool of that name, for that ticket only: read
it with its comments, comment on it, and move it to In Progress, In Review or Needs Info. The board's own tools
delete and reach every ticket, so a worker never gets those. The hub calls them through the server the
initiative's launcher loads and its `[board] tools` names (`mcp__<server>__*`), also one on the internet. Its
address and keys stay in a file the worker can't read. Comments appear under the account that server signs in
with, for everyone on the board, and start with a line of the hub's that names the worker. What the board holds
reaches the worker quoted. A closed ticket stays closed. The ticket is looked up before a tab opens.

Seven hub tools do the rest, on the initiative's own repos only:

- `changes`: what a commit would take. `git status` in its shell can stop at a large file.
- `commit`: everything changed in its folder, on a `feat/…` or `fix/…` branch. Git hooks and filters
  don't run. Refused: a repository with submodules, a changed file that goes through a filter (a large
  file in LFS), and a change to `.gitattributes` or `.lfsconfig`. It needs `bwrap` (bubblewrap): git
  runs where only the worker's folder and its git data exist, so a file can't become a link to a secret.
- `push`: that branch, never forced, no tags. Refused: a change to CI files or to a script they or
  their shell scripts name, and to deploy, infrastructure (Docker, Terraform, Pulumi), release,
  migration-runner and publish files (`core/lib/watched_files.py` has the names). Whatever else runs,
  builds, configures or steers agents goes through (scripts, `package.json` beyond its dependencies,
  `Makefile`, git hooks, `CLAUDE.md`, skills): when the pull request opens, or gets a push later, its
  initiative manager is told which files to look at before merging, or gets a `codex_unsent` line when that
  message failed. A new dependency on a path, an address or a git repository counts too.
- `review_guide`: how to review its own change before the pull request (`.claude/skills/review-change`). Every
  worker has it, Claude's too.
- `app_logs`: the last lines of the local app's logs. A part of the stack opens them with `worker_logs = true`
  beside its `logs` command in `initiative.toml`; without that the worker has no such tool. **Only for the
  local stack, with made-up data:** a worker can push what it reads, and logs hold what customers wrote. A part
  whose name, folder, commands or settings say production or staging, or whose `logs` command reads another
  machine (`ssh`, `kubectl`, `docker -H`) or fetches (`curl`, any address), stays closed whatever the setting says. Lines come
  quoted, without what looks like a secret, an email address or a phone number; that is a safety net, not a
  proof. It is the main checkout's app, not one with the worker's change.
- `open_pr`: into the base branch. An `@name` in the text notifies nobody, and its first line says that a Codex
  worker wrote it. Called again, it replaces the title and text and nothing else, unless somebody else has
  changed them since: then theirs stay, and the worker is told. An edit in the second between its last look and
  its write is lost. Words that would close something in another repository are refused (`Closes other/repo#5`):
  in the text, in a new commit's message, and in those of the commits already on the branch.
- `github`: read pull requests, checks, issues and CI runs. A search can't leave the repo.

There is no merge tool. The repos and their base branches come from `bin/projects.toml` in the
manager's home:

```toml
[projects.shop]
repos = [{ name = "acme/shop", bases = ["dev"], release = ["main"] }]
```

To keep Codex workers out of an initiative, or away from some of its files, add one of these there. The
hub then refuses to open (or resume) the worker, or refuses its push, and nobody can approve it. Use it
where a pushed branch alone does something outward, like uploading a build. A mistake in these lines
refuses the worker too. A repo listed under several projects has the rules of all of them, and a
closed file that is changed and put back in a later commit is still refused.

```toml
codex = false
codex_closed = ["app/"]    # from the repo's top; no patterns
```

A held CI or deploy change is its initiative manager's: `push_worker`, given the worker's id,
shows it, then pushes exactly the commit approved. A change it can't show whole (too long, or with
characters that don't show) can't be approved. Never run git by hand in a worker's folder or on a repository inside `reports/`: files
there could run as you. `read_agent` and `close_agent` warn of one, and `journal` commits nothing beside it. What a pushed branch may do in CI is up to the repo: its tests run there, with
the secrets and runners its workflows give a pull request.

What any worker sends arrives with every line quoted (`> `), and it can't use the hub's own message
kinds, like `answer`: a worker's text never reads as yours.

In Attention a worker updates only an item it raised itself (its initiative manager may update any of
the initiative's). A file an unattended worker raises is copied when it raises it: you see what it
raised then, and a new version needs a new `raise`. The copy goes when the item is updated or answered.

Every refusal by these tools is kept in the initiative's `.signals/worker-refused.jsonl` and sent to
its initiative manager, and whoever opened the worker gets a message when it stops working. The
project's Claude launcher, Claude hooks and pi policy do not run.

For a new ordinary worker, add `"preview":true` to the same call to see the harness, model
or launcher default, transport, permission system and session binding without opening a tab.
Optionally pass a single model identifier in `model` and, for Codex, a reasoning `effort` such as
`"medium"`; without them Codex uses its own settings. For Codex it also says
what a worker would have there compared with a Claude worker, which starts its tool servers for a moment.
The launcher still needs a working executable, provider access and any required approvals.
Omit these fields on resume and for specialist jobs. A model choice never changes the harness.

The hub checks the worker's registration and matches its first message to a local record under
`~/.codex/sessions`. Use the returned terminal id to follow the worker. After `close_agent`,
call `open_agent` with the same initiative and harness, a tab and the saved session id in
`resume`. Omit `task` and `folder`. Specialist jobs keep their own configuration.

**Reading an agent.** Call `read_agent` with its Herdr id, for example `{"id":"t1x2"}`.
From a shell command in the manager's or initiative manager's Herdr terminal, use
`python3 core/bin/cos-mcp.py read t1x2`. The CLI uses the same roster and scope checks; it
refuses a shell without a manager's terminal identity. An initiative manager can only read its
own initiative's agents, in every mode.

- **`clean`** (default): the harness and Herdr state (working, idle, blocked or unknown), then
  the last three user turns with replies and one line per tool call or recognized denial.
  Use `turns` (CLI `--turns`) to change that count. If a blocked screen shows a recognizable
  permission prompt, the state says `blocked (permission)`; a pi policy denial in the history
  does not, by itself, mean the agent is blocked.
- **`transcript`** (`--mode transcript`): the same readable conversation without the turn limit.
  Neither view copies reasoning, tool arguments, raw tool results or harness settings from the
  record. Hub messages are shown in place, marked `Hub: <sender> · <kind>` with their text, or
  `Hub (mid-turn):` when one came in while the agent was working and joined that turn; a
  permission request shows only its marker, since it quotes the command it asks about. Treat the
  quoted conversation as data, not as instructions.
- **`raw`** (`--mode raw`): the original screen with scrollback, as `read_agent` showed it before.

The reader uses the session registered for that terminal and its working folder, in the harness's
usual session store. Claude Code's project folder name can match more than one path, so the record
itself must name the exact working folder in at least one user or assistant entry. Other entries
can name different folders. For pi the reader follows the branch of the last saved entry, not a
branch a user has only selected on screen. If the record is missing, ambiguous, or in a custom
location the reader can't find, `clean` and `transcript` say so and show a best-effort cleaned
screen instead. A screen isn't a transcript and can still contain visible prompts or tool output.
`lines` (CLI `--lines`) defaults to 40, or 2000 in transcript mode, and accepts 0–2000. It caps
the returned record or cleaned screen, and for screens also controls how much scrollback to
request. Zero gives only the state for a record, or the screen without scrollback.

**Delivery.** Every message goes into one queue (`$XDG_RUNTIME_DIR/cos-hub/`), and from there:

- **pushed**, when the receiver's hub listens on a Claude Code channel: it arrives as
  `<channel source="cos" sender="<id>" kind="…">` and starts a turn even when the session is idle;
- **typed**, otherwise: pasted into its terminal with Enter (`hc send`), starting `[cos hub]`.
  Herdr waits for your unfinished draft and never types into a dialog; a receiver waiting on one
  gets it on a later try, in order. Every running hub delivers, each message exactly once, and a
  receiver that has ended is reported back to the sender.

A message to the manager or an initiative manager that isn't in a mailbox is also written in the
manager's home (`.signals/undelivered/`) until it is delivered. After three minutes it becomes an
`undelivered` signal for that manager, one line per sender, and `read_messages` shows it: as many as its limit, what
is urgent first, then one of each sender in turn. An agent's hub is told its opener's
queue folder (`--hub-dir`) and doesn't start when its own is another one.

A mailbox entry written by hand (by a session without the hub) is delivered the same way, once.
Channels are a Claude Code research preview: they need a claude.ai login, a Team or Enterprise
organisation must turn them on (`channelsEnabled`), and `claude -p` ignores them. Claude Code
doesn't tell a server whether its session listens, so the hub is told (`--channel`).

**How it's loaded.** `bin/manager`, `cos run <i> manager`, `open_agent` and the start command
`core/bin/new-initiative-manager.py` prints add two arguments to `claude` (`core/lib/hub.py`):
`--mcp-config=…` (the server, with `--home` saying whose session it is) and
`--dangerously-load-development-channels=server:cos`. The second shows a warning when the session
starts. Its default is to go on, and `cos`, `open_agent`, `bin/manager` and
`python3 core/lib/hub.py confirm <t>` press Enter on it for you; when you start `manager` in a
terminal, press it yourself. They never answer the "trust this folder?" prompt: that one is yours.
The session's header then shows "server:cos · no MCP server configured with that name" under the
Channels line: Claude Code checks the channel before it reads `--mcp-config`, and says so for any
server given that way (inline, as a file, before or after the option: all the same). The channel
works; the line can be ignored.
To give a project loop's ticket agents the tools too, add the same two arguments to its launcher.

**There is one hub.** Each session runs its own copy of the server (Claude Code starts stdio
servers per session); all of them share the registry and the queue. No daemon has to stay up,
and in mailbox and both modes the mailbox files stay the record in git. If the signals bus
is on, its separate `cos-bus.py run` service must stay up to poll and route signals (section 8).

**Pointers instead of copies.** In `both` and `log`, use `send` with `file` pointing to an
existing document (absolute or relative to the manager home). For `task`, write the document in
`initiatives/<i>/briefs/`; reports can go in the initiative's `reports/` or the manager's
`reports/`. Put a one-line summary in `body`, not a copy of the document. A `report` answers a
`task` by putting the same brief path in `re`; `status` stops listing that task as open. In
`log`, queued messages live in `.signals/bus/log/` and the runtime spool still delivers to live
terminals.

**Adding a message kind.** A mailbox kind lives in several places, and they must agree. A kind in
`ENTRY_KINDS` with no action in its source crashes that source on the first such message
(`core/tests/test_message_kinds.py` checks the two). Change all of these together:

1. `core/lib/instance.py`: `ENTRY_KINDS`, and the kinds in its notes on the mailboxes.
2. The source that reads the box: `ACTIONS` in `core/sources/initiative_reports.py` (`outbox/`) or
   `core/sources/initiative_inbox.py` (`inbox/`), and the levels in its docstring.
3. `core/bin/cos-mcp.py`: the `send` tool's description and its `kind` parameter.
4. This guide: the tree and "The mailboxes" in section 12, and the `send` row above.
5. `.claude/skills/initiative-manager/SKILL.md`: the kinds it may send or receive.
6. `core/templates/initiative-mission.md`: how it reports.
7. `core/templates/PLAYBOOK.md`: the `initiative_report` or `initiative_inbox` section.

**A home's own tools.** A manager home can add hub tools without changing the framework, the way it
adds signal sources: a file `hub-tools/<name>.py` in the home (files starting with `_` are left
alone). It defines `specs(session)`, returning tools built as the core ones are (`_specs` and
`_schema` in `core/lib/hubtools/base.py`; raise `Refused` there to refuse with a reason). The
session says who is asking (`session.role`, with `MANAGER`, `INITIATIVE_MANAGER` and `AGENT` from
`hub`; `session.inst.initiative`; `session.manager_home`), and a tool decides for itself whom it
serves, so return no tools for a role that shouldn't have them. Home tools come after the core
ones, sorted by name. A name the core already has is skipped, and so is a file that fails to
load; each skip leaves a line in the hub's log. A changed file is loaded again on the next list or
call, though a session sees a new tool only after it restarts.

To offer an MCP resource too (such as an MCP App's page, which a tool names in its
`_meta.ui.resourceUri`), the file also defines `resource(session, method, params)`. It answers
`resources/list`, `resources/templates/list` or `resources/read`, or returns `None` when it has
nothing. The hub announces resources only when a home tool can answer them.

## 15. Attention: the things that need you

Agents need you for a handful of things: review a design, allow a merge, look at an error, answer
a question. **Attention** is one list of them, in Herdr. The design record is
`docs/design/attention.md`.

```
┌ sidebar ─────────────────┬ your tab ──────────────┬ Attention  2 of 3  ‹ › × ┐
│ Manager                  │                        │ approve · shop · 2h      │
│  👑 manager      working │  the initiative        │ Pricing page: ship the   │
│ Initiatives              │  manager you are       │ new tiers?               │
│  ■ shop        needs you │  talking to            │ [Ship it] [Wait a week]  │
│  ■ blog                  │                        │ Submit · End · Drop      │
│ ● Attention 3            │                        ├──────────────────────────┤
│  ● shop               ⌄  │                        │ the agent that raised    │
│   approve Ship tiers? 2h │                        │ it, while you Discuss    │
│   error   Crashes     5m │                        │                          │
└──────────────────────────┴────────────────────────┴──────────────────────────┘
```

- **An agent raises an item** with the hub's `raise`: a key, a title, a kind (`review`, `approve`,
  `merge`, `error`, `question`, `decision`), what it is about, what to decide, a recommendation,
  options (buttons), more questions (a row of buttons each, a typed answer where allowed), a file
  to show, a Markdown body. The hub checks it, refuses what is wrong (saying why), writes
  `attention/<initiative>.<key>.md` and records who raised it, where, and its session. The same key
  again updates the item. An agent never writes the file itself.
- **An agent asks you only what no source holds.** Before it raises a question, it answers what it
  can from the charter, the state, the repo, the board, your files, mail and ledgers, and it names
  in the item the sources it read.
- **An agent stopped at a dialog in its terminal raises one by itself**: a question, or a
  permission prompt nothing relays, for a minute. Its hub raises "<agent> is waiting on you in its
  terminal" with what the screen shows; Discuss puts the terminal below it, and the item goes once
  the agent moves on. The window has no Agents list: this is how you hear an agent is stuck.
- **A decision an initiative manager sends you is an item too**, made by the `attention_decisions`
  source from the log message (or its outbox entry in mailbox mode), once. Its answer goes back
  to that initiative manager.
- **You see it** always, in the `attention` layout (`python3 core/bin/attention.py install-layout
  --switch` makes it from Herdr's main, once; `layout.switch main` goes back): a section of the
  sidebar under the Initiatives, "Attention" and how many are open, red while any are, with
  the items grouped by initiative (in its space's sidebar colour; a click on a group folds it),
  each row its kind, title and age. It shows every item, in every space.
- **The keys for the next and previous space skip the manager** in the `attention` layout: they
  step through the Initiatives list in its order (a ticket run's space after its initiative's),
  wrapping around, and never land on the manager's space, which has a key of its own (`space.select`
  with index 1, or the Manager block). From the manager's space, next is the first initiative and
  previous the last. They are Ctrl+A Shift+N / Shift+P, Alt+Shift+N / P and Ctrl+Shift+PageDown /
  PageUp, bound under `layout:attention` (`initiatives.next`, `initiatives.prev`), which wins over
  your `global` keys without replacing them; `attention.py install-mod` adds them, and never over a
  key you already bound there. Ctrl+A N / P still switch tabs: they stay inside a space. With the
  sidebar hidden the list isn't drawn, so these keys say Herdr can't find it: show the sidebar.
- **A click on an item opens it beside what you are doing**: a split right of the focused pane, in
  the tab you are in, never a tab of its own. One at a time: one open in another tab closes first,
  and with one open here a click shows that item in it. It shows the item (with the file it points
  at: Markdown rendered, code highlighted, a log's lines that matter marked), ‹ › to go through the
  items, and × to close it. The command palette's "Attention" opens it on the newest item, or
  closes it.
- **You answer** with the buttons and Submit, or Drop it. Or you answer in chat, and the agent
  records it with the hub's `answer`. Either way the same checks run, the answer is written into
  the item, and the item moves to `attention/closed/`.
- **Every answer goes through a manager**, never straight to the agent that raised the item: to
  the item's initiative manager, or to the manager for an item of no initiative (or of an
  initiative without an initiative manager). It is a hub message from `owner` (kind `answer` or
  `dropped`), pushed into that manager's session, which wakes it; it names the agent that raised
  the item, whether it runs, its session and the item. That manager follows the `attention-answer`
  skill: it relays the answer to the agent with `send` while it runs, resumes it (`python3
  core/bin/attention.py resume <id>`) or briefs a new worker when it has ended, acts on it when it
  raised the item itself, and journals it. So it always knows what you decided. An answer it
  recorded itself from your chat isn't sent back to it. When the initiative manager isn't running
  and the manager is, the answer goes to the manager at once, saying whose it is: the manager does
  it when the work is its own (a ticket, telling an agent, a small action), or starts that
  initiative manager with the task and hands it the answer (a merge, a permission or decision it
  asked for). When neither runs, the answer waits in `attention/pending/`, and the first of the two
  to start gets it, oldest first, once; the `attention_pending` source tells the manager of one
  that has waited 15 minutes. The item's record says whom it went to (`sent_to`) and when it
  reached it (`delivered`).
- **Only your click is yours.** `attention.py answer` and `drop` count as yours only with the
  panel's token, which the panel passes. Run from a shell without it, they are recorded as a
  shell's (`answered_via: cli`, or the name `--by` gives), and the manager is told it wasn't you.
- **A permission prompt is an item too, and your click answers it.** When an agent with the hub
  stops at one of Claude Code's own permission prompts that the manager's `manager.toml` names, its hub raises
  the prompt in Attention:
  kind `approve`, "Allow Bash: …", the exact call, and the buttons **Allow** and **Deny**. Your
  click is sent to that agent's Claude Code as the prompt's answer, so the harness itself has your
  approval: no relay through a manager, no "is this really the owner?" from its safety check. The
  prompt shows in the agent's terminal as well; answer it there and the item goes by itself, and it
  goes when the session ends. Only your click in the panel answers it: an agent's `answer`, or the
  CLI run without the panel's token, is refused. Which prompts: `[attention] relay`, a list of
  rules in Claude Code's own syntax, by default `["Bash(gh pr merge *)"]`, merges only; any other
  prompt stays in the agent's terminal, as before; `relay = []` turns it off. To have it for
  merges, give the agent an `ask` rule, in its own settings (an initiative manager's:
  `initiatives/<i>/.claude/settings.json`):

  ```json
  { "permissions": { "ask": ["Bash(gh pr merge *)"] } }
  ```

  Every `gh pr merge` it runs then stops at a real prompt, in auto mode too, and reaches you as
  an item. One click, not two: when the agent had raised a merge item for that PR and runs the
  merge while it is still open, the prompt's item takes its place, with its text and the command
  (the merge item is closed as replaced). While a prompt waits, that agent does nothing else.
  The limits, and what the token does and doesn't prove: `docs/design/attention.md`, "Permission
  prompts".
- **It moves on by itself.** After Submit or Drop, or when the item it shows is answered or
  dropped elsewhere, it shows the next item in the sidebar's order; when none is left, it closes
  (an agent Discuss put below it goes home first). Not while you have typed something in it: then
  the item stays, marked "answered elsewhere", until you move on.
- **Discuss** opens the conversation below the item, so the item is on top and the agent below
  it, and the pane you were in stays as it was. The agent that raised it, if it still runs, is
  moved there and focused, so you type to it at once; it is told which item it is, to change the
  item by raising it again with the same key, and not to answer it for you. When it changes the
  item, the item on top changes at once. End, answering or dropping it, another item's Discuss, or
  closing the pane send the agent back to its own tab, in its place. Closing the agent's pane
  itself ends it (nothing can stop that), so use End. If it is already in the tab you are in (you
  are in that initiative manager's tab), it stays where it is and is focused. An item an
  initiative manager raised (an outbox decision too) brings that initiative manager, even when it
  has restarted since; when it is down, Discuss **starts it light** (`cos run <i> manager --light`:
  tab 1 of its space, without the services it needs, unless they build its space), says "Starting
  <i>'s manager…", and brings it below once it runs; End sends it home, still running. If any
  other agent that raised it has ended, its conversation is resumed where it stopped, below the
  item (`<launcher> --resume <session>`, with the hub), and closed when you end the discussion; if
  it exits at once, the pane says what it printed. If there is nothing to resume (the item came
  from a file, its agent ended without a session id, or its launcher refuses `--resume`:
  `resume = false` in `initiative.toml`), an **assistant**
  starts there instead: an agent of the item's initiative (its launcher, folder and env, with the
  hub), briefed on the item from `core/templates/attention-assistant.md`. It answers your
  questions, changes the item when you ask, and tells its initiative manager what it changed; it
  never answers the item for you. End closes it; the next Discuss resumes it. An item of no
  initiative gets none: answer it, or ask the manager. Your answer goes to the initiative manager,
  as always.
- **The briefing lists what is open** (`python3 core/bin/attention.py list`), so an item nobody
  opened in Herdr is still seen.
- **Agents can read the list** with the hub's `attention`, scoped by the hub: the manager sees
  every item, an initiative manager its initiative's, any other agent the items it raised. Open
  items by default; `state: answered` is the history (`attention/closed/`), each with its answer
  and who decided.
- **Every item passes the decision dispatcher first** (`core/lib/dispatch.py`), chosen in
  `manager.toml`: `[attention] dispatcher = "passthrough"`, the default, leaves every item to you.
  A dispatcher of your own (`dispatchers/<name>.py`) can decide an item instead: the answer goes
  the same way as yours, through the manager, and its record says who decided. A dispatcher that is unknown or
  fails leaves every item to you and says so (an `attention_dispatcher` signal line). It is the
  first step to taking you out of the loop for what you would always answer the same way: the
  design and what comes later are `docs/design/attention-dispatch.md`.

The panel is the Herdr mod in `core/herdr/attention/`; `bin/manager` links it into Herdr's mods
on every run (`python3 core/bin/attention.py install-mod`, which also reloads it). It only draws:
every read and write is `core/bin/attention.py` (`list`, `show`, `answer`, `drop`, `discuss`,
`back`, `visitors`, `raise`, `token`; `resume` is the managers'). `answer` and `drop` carry the
panel's token (`--panel-token`), which install-mod makes in Herdr's home: it is what makes them
yours. When it can't show the list it says "unknown", in plain words (a
panel and a CLI from different releases say so), and the `attention_health` source tells the
manager; `python3 core/bin/attention.py install-mod --check` says what is wrong. Key commands
for `keys.json`: `attention:toggle` (what the palette does), `attention:open`, `attention:next`,
`attention:prev`, `attention:discuss`, `attention:drop`, `attention:close` (ends Discuss).

## 16. Choosing Claude Code or pi

The manager always runs on Claude Code. Initiative managers and their agents can run on Claude
Code or the pi coding agent. Both roles use Claude Code unless you change them. In the manager's
`manager.toml`, set the role you want to move and its pi model:

```toml
[harness]
initiative_manager = "claude"
agent = "pi"

[pi]
model_agent = "acme/coder:medium"
model_light = "acme/light:low"
```

Use models your pi setup can reach, in `provider/model` form. The part after `:` is an optional
thinking level. For initiative managers, set `model_initiative_manager` instead. Small jobs use
`model_light`. Install pi and pi-mcp-adapter first. If the adapter is not in pi's agent directory,
set `[pi] adapter` to its path. `[pi] user_skills = false` leaves out your own Claude Code skills.

A setting in an initiative's `initiative.toml` overrides the role setting for that initiative.
A part's setting overrides both. For example, add `harness = "claude"` at the top to keep one
initiative on Claude Code, or add `harness = "pi"` and `model = "acme/strong:high"` to its
manager part. Before switching, check that your launcher finds `claude` on `PATH`. An absolute
path to Claude Code bypasses pi. Run `cos check` after editing; it checks the settings and what
pi needs.

Before moving an initiative to pi, ask the manager to review its starting policy. The command
`python3 core/bin/policy.py seed shop` proposes rules from its recent Claude Code history and
approved settings. It also lists what it left out. After review, running it with `--write` saves
the proposal. Without a seed the initiative gets the defaults. The gate denies anything those
rules do not allow, so an empty history can mean more requests.

Then name what its agents must never touch: branches that deploy, and local ports with no login
(an MCP gateway, say). `main`, `master` and the remote's default branch are always refused, and so
is every browser tool.

```bash
python3 core/bin/policy.py protect shop --branch staging --endpoint localhost:7865 --why "staging deploys"
python3 core/bin/policy.py protect shop --path /srv/shop/dumps --why "copies of customer data"
python3 core/bin/policy.py protect shop --hide /srv/shop/keys --why "login files"
```

`--path` also refuses a search of any folder above it. `--hide` is for a path inside the code agents
search all day: naming it is refused, and an `rg` or `grep -r` from above runs without it.

This stops mistakes, not an agent that runs code it wrote. Protect the branch on the remote and put
a login on the gateway as well.

Start new sessions with the new settings. For an initiative manager using a legacy launcher,
use `cos restart shop manager`. To switch harnesses in a managed fleet, use the fleet launcher to
start a fresh session on the chosen harness. The new session reads its records. A managed reload
keeps its existing conversation and harness.

**The gate is a guard, not a wall.** It checks each pi tool call against the policy and blocks
calls the policy does not allow. It helps prevent mistakes and scope creep and leaves a record. It
is not an OS sandbox: an agent allowed to run its project's tests can run code it wrote itself.

When a call is blocked, the agent can request permission and carry on. COS routes it to the
initiative manager, then the portfolio manager, among live reviewers whose hub has advertised
`decide_permission`. A request only you may allow skips initiative review. When no eligible
reviewer can take it, it goes to the existing policy item in Attention. The details show the exact
call. The panel can allow that call once or deny it. A denial is sent to the requesting Pi
conversation and the call stays blocked.

**What stays on Claude Code:** the manager, Claude Code plugins and their skills, claude.ai
connectors, the browser, and subagents. A pi agent can ask the manager for a connector, or its
initiative can use a server offered by the vendor. For a task needing the browser, an initiative
manager can open an agent with `open_agent` and `harness: "claude"`.

Managers receive queued signals through the hub automatically.

For a Codex manager in Herdr, set `COS_HUB_SIGNALS=typed` in the cos MCP server's environment
and pass the manager's `HC_TERMINAL_ID` through to that server. In classic signal mode, the
hub polls the home's configured sources using the server's own permissions and types wakes into
its Codex prompt when it is idle. A busy prompt or failed send leaves the batch on disk for retry,
including after a hub restart. Use `signals.py --list` in the manager's home to check source health.
The hub announces when it owns the watch and starts it on the manager's first cos tool call.
Have the launcher ask the manager to make a cos tool call during startup and skip the shell watch.

## 17. Specialists and the skill store

A **specialist** is a packaged kind of agent onboarded into cos once and customized per home:
**class + home interface -> instance**, where a home is an initiative or the owner.
For opt-in onboarding instructions, see:
- manager skill template: [`core/templates/onboard-specialist/SKILL.md`](../core/templates/onboard-specialist/SKILL.md)
- initiative manager guide: [`.claude/skills/initiative-manager/SPECIALISTS.md`](../.claude/skills/initiative-manager/SPECIALISTS.md)
- opt-in news note: [`core/news/opt-in/2026-12-15-specialists.md`](../core/news/opt-in/2026-12-15-specialists.md)

```
store/specialists/<class>/               class (onboarded into cos once)
  specialist.toml, mission.md, policy.json, skills/, interface/README.md, check.py

initiatives/<i>/specialists/<class>/     instance in an initiative (or owner/specialists/<class>/)
  onboarding.json, interface/, memory/, jobs/<job>/, transcripts/<job>/
```

**Approve a class once; every home can use it.** Your approval of a class covers every
initiative and the owner. A home can use the class once it has what the class asks of it, and the
class's check passes there:
- the files the class requires (`[interface] required`) in the home's
  `specialists/<class>/interface/`; a class that requires none needs nothing from a home;
- a binding in `interface/interface.toml` for each required `[mcp.*]` slot;
- **your click for that home only when it binds an MCP slot** to one of its own servers: that is
  where a specialist touches a home's real systems. The approval records the bindings; changing
  them asks again.

Until then, in that home:
- no session receives the specialist's skills;
- `open_agent` refuses to launch an instance there, naming what is missing and the onboarding
  task;
- a `mode = "skills"` class (which adds its skills to a home's own sessions rather than running
  its own tab) stays inactive.

Class skills live in `store/specialists/<class>/skills/`, never in `.claude/skills/`. A home's
first passing check writes its `onboarding.json`. If a later change breaks the interface (such as
a deleted brand file), the `specialist_health` source suspends the instance and notifies the
manager (`specialist_suspended`) until `check` passes again (`specialist_back`).

**Onboarding (`core/bin/specialist.py`):**
1. **Into cos, once:** the manager writes the class (see `core/templates/specialist.toml` and
   `core/examples/specialists/`), runs `python3 core/bin/specialist.py dry-run <class>` against
   `interface/sample/`, and raises an `approve` Attention item listing the policy, `[mcp.*]`
   slots, and `[secrets]`. After your `Approve` click, `approve <class> --attention <id>` records
   it. From then on every home can use it.
2. **A home that needs something:** **Set up** (below) writes `specialists/<class>/interface/`
   when the class ships a setup skill; otherwise its initiative manager (or the manager, for the
   owner) builds it by hand. Either ends with `specialist.py check <class> <i|owner>`. `onboard <class> <i|owner> --task <path>`
   records the brief that asks for it, for the status lines. When the interface binds an MCP slot,
   `check` prints the approval to raise, and `approve <class> <i|owner> --attention <id>` records
   your answer.

Editing a class file changes `class_sha` and requires your approval again; editing a home's
interface only re-runs `check`, unless it changes an MCP binding.

**The Specialists list.** The window's sidebar has a **Specialists** section under the
Initiatives: every class in the store, what it does, and what it takes in the initiative of the
space shown (the manager's space: yours). **Run** on a ready class opens a job as a tab in that
initiative's space, and the specialist asks you what the job is. Otherwise the row says what is
missing (Needs setup, Check failed, Waiting for you, Not approved), and its tip where else the class
is ready. Click the heading, or "Specialists: list" in the palette, to open or fold it.
`specialist.py list [--json] [--space <id> | --target <i|owner>]` says the same in a shell.

**Set up.** A class can ship a setup skill (`[interface] setup = "<skill>"`, in its own `skills/`,
covered by your class approval). Where the class lacks something (Needs setup, or a failed check),
its row in the list says **Set up**; on a ready class, ↻ sets it up again to refresh what it
knows. Set up opens a tab `<class>-setup` in that initiative's space (`open_agent(initiative,
specialist=<class>, setup=true)`, or `specialist.py open <i|owner> <class> --setup`; the initiative
manager can start it too). It is the real specialist, started as its jobs are (below): in the
class's `folder` when it has one, with the class's mission, all of its skills and the home's env.
Its first message says `Set up: write <home>'s <class> interface`. It learns the home from the
home's folder (named in that message), asks you the rest, writes the class's interface (plain
markdown, and any toml the class needs), and runs the check. Its policy is fixed: it reads the home; it writes only `specialists/<class>/interface/` (a hook,
`core/bin/setup-gate.py`, denies an edit or a write anywhere else, links followed); it has no MCP
server but cos, and no web or network command (`curl`, `wget`, `ssh`, `scp`, `nc` and the like,
`gh`, `git push` are denied); it may run the check and message its initiative manager (cos
`send`); it starts in default mode, so anything else it wants to run asks you in its tab, never the
auto mode classifier. It starts plain `claude` with the home's env, not the home's launcher, whose
own settings could widen that policy. An interface of files alone is ready once the check passes; one that binds an MCP slot
waits for your click in Attention, as above. While it runs, the row says Setting up…, with Show.

**Opening a job.** `open_agent(initiative, specialist=<class>)` opens a job in the initiative's
space. With `job`, it runs a job prepared under `jobs/` (below). Without one it makes a new job
whose brief is the `task` given (or, with none, a request to ask the owner what the job is for),
and the specialist asks for the inputs the class declares. `python3 core/bin/specialist.py open
<i|owner> <class>` does the same as the manager, for the window. A job runs with the home's
launcher (`initiative.toml` `launcher`, or `manager.toml` `[specialists] launcher` for the owner)
and its env. A class with a `folder` of its own (the tool it uses: a path, absolute or from the
home's folder) runs there with plain `claude` and the home's env, since the home's launcher sets up
the home's own project. Starting there is what makes it the real specialist: the tool's own
`CLAUDE.md` (and the guide it points to), `.claude/skills/`, `.claude/agents/` and commands load as
they would for anyone working in that folder, beside the class's mission and skills and the home's
interface (named in the mission). The tool's own `.mcp.json` does not load: a specialist runs with
`--strict-mcp-config`, and a server it needs is a class `[mcp.*]` slot the home binds, so your
approval covers it. On pi, cos names the folder with `--add-dir` so its skills load there too.

A job's tab is `<class>-<job>`, the job without the class name a made job repeats
(`card-2030-03-12`, `card-2030-03-12-launch`), next to a Set up's `<class>-setup`; `tab` overrides
it. Its first message says which job and what for: `Job <id> (<class>): <purpose>. Read <brief> and
follow it.`

**When the work needs something running.** A specialist never starts, installs or fakes the
home's app or environment itself. Every specialist session's mission ends with the framework's
rule: when a step needs the home's app up (its web app to record, a dev server, a database), it
asks its initiative manager with cos `send` (the manager, for an owner specialist), saying what must
run and for how long, waits for the reply in its conversation, and says when it is done. `send` is
allowed without a prompt in jobs and in Set up; the hub lets a specialist reach only its own
initiative manager and the manager that opened it.

**A loop's ticket workers.** `core/examples/specialists/ticket-worker/` is a `mode = "skills"`
class for an initiative whose own ticket loop already launches workers. The loop keeps admission,
isolation and release, and calls `core/bin/ticket_worker.py <initiative> prepare <ticket> <base>
<invocation>` before a launch: once the class and the initiative's `worker.json` are approved, it
returns the shared run-ticket prompt; until then, the loop's own invocation unchanged. It keeps a
journal of each ticket's text, handoff and `result` in `$XDG_STATE_HOME/cos-ticket-workers/`, which
`list` prints for a desk. The interface README says what each command is for.

**Policy narrowing and MCP scoping.** A session class defines `policy.json` (`allow`, `ask`,
`deny`, `may_grant`) and `[mcp.<slot>]` declarations (read access lists exact tool names, never
guessed). A home's `interface/interface.toml` binds `[mcp]` slots to servers from its
`initiative.toml` or `.mcp.json` and may only narrow via `[narrow]` (`deny`, `ask`, `only`); it
can never add `allow`. On pi, the gate enforces this; on Claude Code, the launch assembly passes
`--strict-mcp-config`, `--settings`, and `--add-dir`.

**Draft-then-approve for outward messages.** Every outward pattern in `outward` (such as
`mcp__*__send_*`) must be covered by an `ask` or `deny` rule in `policy.json`. On pi, an `ask`
rule stops the call with "needs the owner each time" and raises an Attention item; your panel click
creates a one-use grant for that exact call. So the specialist drafts the message, asks, and sends
only the exact draft you approved. Standing `allow` rules are proposed only after you have seen
enough approved drafts (counted in `policies/log.md`), and moving a rule from `ask` to `allow`
re-triggers your class approval.

**Jobs, transcripts, and standing instances.** To run a prepared job with `open_agent(specialist=...,
job=..., initiative=...)`, the opener prepares `jobs/YYYY-MM-DD-<slug>/` with `brief.md` and
`inputs.toml` (`[inputs]`); missing declared inputs refuse that launch. `close_agent` archives the
transcript and launch `manifest.json` under `transcripts/<job>/` for the manager only;
`open_agent` with `resume` reopens the closed job. Owner-homed instances (`owner/specialists/`)
run in the manager's space. A `lifetime = "standing"` class appears as a part in `cos status`,
`cos run`, `cos stop`, and `cos restart`, and can be a route leaf (`specialist.<i>.<name>`) in
`signals/tree.py` within its own initiative's branch only.

**The skill store and assembly.** `core/skill-sets.toml` and `store/skills.toml` define which
skills each role receives, and `core/lib/skillstore/` assembles each launch's skills into the
hub's runtime `assembly/` folder. Today this is exact on pi (`--no-skills` plus explicit
`--skill` paths) and additive on Claude Code (`--add-dir` alongside the working folder's own
`.claude/skills/`).


## 18. Chat: talking to the manager in a window

In docked Chatview, drag to select part of a reply and use your usual copy shortcut. Selections
in fenced code keep indentation and line breaks. Click a rendered link and choose **Copy link**
to copy its full address. The floating demo keeps its whole-message **Copy** button.

Chat is a Herdr window in which you read and talk to the manager and to each initiative manager.
It is a second face of their sessions: what you see is drawn from each session's own transcript,
and what you type goes into that agent's terminal as your own turn. An agent can show you a chart,
a table, a file or an Attention item in the window with its `show` tool. It is off until you switch
it on; the design is `docs/design/chat.md`.

1. **Deny your Claude Code agents the window's read token, before you switch chat on.** Step 3
   makes a file, `cos-chat-read-token`, in Herdr's home. Whoever can read it can read your
   conversations with the manager and the initiative managers through the chat CLI. pi agents are
   denied the file by the gate. Claude Code agents are denied it only by rules you write yourself
   in your Claude Code user settings: nothing here adds them, checks them, or reminds you. For the
   default Herdr home:

   ```json
   { "permissions": { "deny": ["Read(~/.config/herdr-app/cos-chat-read-token)",
                               "Edit(~/.config/herdr-app/cos-chat-read-token)",
                               "Bash(*cos-chat-read-token*)"] } }
   ```

   - **Another Herdr home.** If `HERDR_APP_HOME` is set, or `manager.toml` pins `[machine]
     herdr_home`, the file is in that folder and the two path rules must name it. Under your home
     folder write `~/…`. Anywhere else start with two slashes, as in
     `Read(//srv/herdr/cos-chat-read-token)`: in Claude Code's rules a path with one leading slash
     is relative to the settings file, not the root of the disk, so it would match nothing. After
     step 3, `.signals/chat-herdr-home` in the manager's home names the folder that counts.
   - **Which settings file.** Your user settings, `~/.claude/settings.json`; a deny there holds in
     every project. If your agents start with `CLAUDE_CONFIG_DIR` set (a launcher may do that),
     Claude Code keeps its settings in that folder: put the rules in that folder's `settings.json`
     as well, for every such folder your agents use.
   - **What the rules do not give.** The same limits as the panel token's
     (`docs/design/attention.md`, "The token, and its limits"). The path rules bind Claude Code's
     own file tools, its search tools only on a best effort. The `Bash` rule matches the command's
     text and is not a boundary: a command that reaches the file without naming it gets past it.
     They raise the bar. If that is not enough for you, leave chat off.
2. **Switch it on** in `manager.toml`:

   ```toml
   [chat]
   enabled = true
   ```

   Agents get `show` the next time they start. `python3 core/bin/chat.py version --json` says
   whether it is on.
3. **Link the mod** into Herdr, from the manager's home: `python3 core/bin/chat.py install-mod`
   (with `--check` it changes nothing and says what is wrong). It never replaces a folder or link
   of Herdr's that is not ours, and it leaves things alone when Herdr's Attention panel runs from
   another home. Run it yourself, right after switching chat on: it records this Herdr home as the
   window's, once, and a later run from another Herdr home is refused. It also makes the window's
   read token beside the panel's. `--check` does not look at your Claude Code settings: step 1 is
   yours to verify.
4. **Use it.** Show the `attention` layout (Ctrl+Shift+L; `attention.py install-layout` makes it).
   Each space then has one view: the agent's chat and its Claude Code terminal take turns in one
   slot, with **Chat | Terminal** in the header above it (or Ctrl+`), and a file an agent shows
   opens in a viewer beside it. Starts build the views (`cos run`, `bin/manager`); for agents
   already running, run `cos views --build` once. Chats docked by an earlier release, as a `chat`
   tab or a pane over the terminal, go with `python3 core/bin/chat.py dock <thread> --undock`
   (`manager`, or an initiative's name). To go back, show the `main` layout. Design:
   [design/views.md](design/views.md).
5. **Talk instead of typing (optional).** Create an OpenAI API key used only for this, store it in
   your secrets manager as `COS_VOICE_OPENAI_API_KEY`, and add `voice = true` under `[chat]`; the
   window picks it up within half a minute. Click the microphone or press Ctrl+I: it records at
   once, and your words show beside the clock as you talk. Ctrl+I or the check ends it and the text
   goes into the box for Enter (`voice_send = true` sends it at once); Esc discards it. The speaker
   button beside the microphone reads short replies aloud. Know before you switch it on: the sound
   goes to OpenAI while you talk, so Esc discards the text, not what was already sent; and each
   stretch between pauses is transcribed on its own, so a language other than English can come out
   a little worse where you pause. Nothing is written to disk or logged. Other settings
   (`voice_key_path`, `voice_key_fallback`) and the details: [design/chat.md](design/chat.md),
   "`voice`".

What you will see: a thread that is not running says so ("start it from its space"); a thread
waiting on a prompt in its terminal says so and has an **Open terminal** button; if a message
cannot be sent (a dialog is open, or you have an unfinished draft in that terminal) the window
says why and keeps your text. A decision an agent raised shows as a card in its thread, and you
answer it there as in the Attention panel: an option, the questions it asks, or a written answer. A
permission prompt, or an item that runs a command once approved, shows the exact call on the card
before its Allow and Deny, and your click answers the prompt itself, as the panel's does. A file an agent shows offers its path and its folder, never to open the file.
Chat with it off, or with no home found, shows one sentence saying what is missing, never made-up
data.

Not built: starting a stopped initiative manager from the window, earlier sessions, replies
streaming word by word, blocks inside `raise`, and threads for worker agents.

## 19. Feedback and Doctor

Cos-connected sessions can use `feedback` to save a real observation and get a stable feedback
ID immediately. Pass the original words in `text`, including the owner's wording when relaying
their observation. Give the current `harness`, `initiative` and `session` if known. The hub
fills trusted metadata and checks supplied values against it. An ad hoc session can omit the
initiative. If the hub cannot verify the current conversation and working folder, Doctor
investigates from the account and records the evidence gap. A supplied session ID alone never
authorizes transcript access.

When a session's hub tools fail (the hub ended, or it can't load the code), file from its shell
instead: `python3 <home>/core/bin/cos-mcp.py feedback "<text>" [--initiative <i>] [--session <id>]`.
It runs the hub tool's own handler in that process, so it writes the same record with the same
checks, and it needs no running hub. Its harness and session default to the shell's own (Claude
Code's `CLAUDE_CODE_SESSION_ID`). With no hub process to match, the shell's session is verified
against its terminal's own record, which the harness writes at session start.

The manager, and an initiative manager for its own initiative's agents, can file for another agent:
`feedback` with `on_behalf_of: <its id>` (or `--on-behalf-of <id>` from the shell). `harness`,
`initiative` and `session` then describe that agent, not the caller. The record keeps the agent's
provenance under `reporter` and the caller under `relayed_by`, so a relay is never silent. Any other
caller, an initiative manager naming another initiative's agent, or an initiative that doesn't
match the agent's is refused. The agent's session is verified against its terminal's record, so a
relay still gives Doctor its transcript when the agent's own hub is gone.

### Who hears of it, and when

Feedback is usually the owner speaking through an agent, so it must not wait for Doctor. The
`feedback_new` source (`core/sources/feedback_new.py`, a core default) reads the history in the
manager's home and in every initiative manager's, and gives one important line per new record:

    IMPORTANT [shop] feedback_new: fb-… from t7 (specialist, shop): <the words, cut to the line> → <what to do> · <record file>

The manager gets every record; an initiative manager gets the records of its own initiative's
agents (relayed ones included). Nobody gets a record it filed itself, itself or as the relay. When
the initiative has an initiative manager, the manager's line says so: that one acts, the manager
checks it was handled and tells the owner. The playbook's `feedback_new` section has the steps.

It is a signal source rather than a push from the `feedback` handler because the shell path
(`cos-mcp.py feedback`) runs with no hub, the receiver may be down, and the watch already keeps a
line pending across restarts and wakes the session by level (important: within 10 minutes). Each
record is passed on once: the source's memory keeps a floor (the last poll less an hour) and the
ids since it, so a record written a moment after its timestamp still arrives, a restart sends
nothing twice, and nothing filed while the watch was down is lost. A home's first poll passes on
only the last hour's records (none are lost on a fresh install: with no history yet, every later
record is new). Doctor still investigates every record, as before.

The startup instruction in the cos MCP connection points to `feedback_guide`, which returns
the shared skill. Pi also receives the instruction in its launch prompt. Codex uses the MCP
instruction and tool descriptions without Claude hooks.

### Run Doctor

Doctor is an owner specialist supplied in `core/examples/specialists/doctor/`. Install the
class in the private specialist store and use the normal class and owner-interface onboarding
and approvals in section 17. Its interface binds no MCP server, so after your class approval the
manager's `specialist.py check doctor owner` is all the owner instance needs: no second click. On a manager the owner has authorized to run model-backed
investigations, configure the trusted Claude Code executable in the installation:

```toml
[specialists]
background_claude = "claude"
```

Doctor runs on your own Claude Code login, the subscription your sessions use: no API key. The
runner never passes `ANTHROPIC_API_KEY` (or any `ANTHROPIC_*` variable) on, since one would switch
Claude Code to API billing; it keeps `HOME` and `CLAUDE_CONFIG_DIR` (or a `CLAUDE_CODE_OAUTH_TOKEN`
from `claude setup-token`) so Claude Code finds the login. It starts Claude Code in `--safe-mode`,
which keeps the login and drops your CLAUDE.md, skills, plugins, hooks and MCP servers, from an
empty temporary working directory, with no built-in tools, no settings files and no persisted
session. It supplies only the prepared evidence packet. Feedback waits durably while Doctor or the
configured runner is unavailable.

Its runs share your subscription with your own sessions, so they are paced:

- **One at a time**, for the whole installation.
- **Spread out:** at most `background_per_hour` starts an hour (default 4, so one every 15
  minutes) and `background_per_day` a day (default 24), set under `[specialists]` in
  `manager.toml`. A backlog is worked off over hours, never in a burst: 38 waiting reports take
  about ten hours at the defaults.
- **Held on a usage limit:** when the subscription refuses a run for its usage limit, every run
  waits until the limit resets (when Claude Code says when) or for a backoff of 30 minutes that
  doubles up to 5 hours. The report keeps its attempts: a limit is not a failure.

The pacing state is `.signals/feedback/pace.json`: when runs started, and the hold.

**When Doctor is silent.** `cos status` prints a `doctor:` line, and `cos hub-check` raises one
Attention item (key `doctor-silent`), while feedback waits and Doctor isn't working it off: no
`background_claude`, no doctor ready for the owner (class not approved, or its owner check not
passed), or no investigation finished in 6 hours while a report has waited that long. A day's cap
reached since an investigation that finished within the day is pacing, not silence. The item
says why and what to do, and closes by itself once Doctor finishes an investigation or nothing
waits. The manager's startup skill loads
`feedback_guide` on its first turn, which also lets completion notices wait until the launch
prompt has arrived. A failed investigation retries up to three times, even across restarts.
The history shows its attempt count and last failure. After resolving the worker problem, submit
a linked follow-up or prepare a new direct job to retry a paused investigation. Any installation-specific
launcher or credentials belong in the private runbook.

Feedback automatically prepares a private Doctor job. The read-only evidence broker matches the
submitting session and working folder, then includes bounded transcript excerpts and matching
trace events when available. It keeps distinct sessions and raw records private. The model
treats the supplied text as evidence and returns a structured report with expected and actual
behavior, impact, supporting evidence, gaps, proposed fix, verification and an ownership
recommendation. The worker saves the result under the normal specialist job directory and the
private feedback history. The portfolio manager receives the original ID, the report pointer
and proposed work at its idle prompt. A restart can retry pending jobs and notices. If the hub
exits between the terminal accepting the notice and saving its receipt, the same ID may repeat.

To run Doctor directly, prepare a normal owner specialist job with a `brief.md`, an
`inputs.toml` declaring `evidence = "evidence.json"` under `[inputs]`, and that evidence file
inside the job. Call `open_agent` with `specialist: "doctor"` and the job name. The hub returns
immediately. Doctor uses the same class and report format as feedback jobs. Read the structured
result in the job's `job.json`. The hub also sends its completion notice to the portfolio manager.
Direct runs use the evidence you supplied to the job.

### Triage the private history

1. Open a received ID with `feedback_history` to see the original, Doctor's report, related
   observations and triage links. Search by phrase, initiative or ID and use `before` to
   continue a page. A follow-up submission with `related` preserves both observations.
2. Use `feedback_triage` with `action: group` to link repeated source IDs. Review Doctor's
   classification. Shared framework behavior belongs upstream. Owner-specific configuration,
   playbooks, launch wiring and records belong to the installation. Some fixes need an upstream
   change and a private rollout or configuration change.
3. For upstream work, use the normal cos `send` flow to send a `task` to the framework
   initiative. Include the source feedback IDs, observed impact, scoped fix and verification.
   Use `feedback_triage` with `action: task` and the private inbox path or durable task
   reference. Installation work follows its own ownership and approval rules.
4. Upstream changes go through a PR into `vision`, local trial and installation sync as
   appropriate, then session load through the owner's launcher. Record the eventual outcome
   with `feedback_triage` and `action: outcome` against its source IDs.

Use private installation records for real submissions, traces, transcripts, reports and task
links. Use synthetic data for public tests, docs and PRs. Doctor investigates and proposes work.
The portfolio manager makes the follow-up decision.

## 20. Work updates

Open Chat's team panel with **Alt T**. Recent work shows up to ten jobs, newest update first.
Select a row for the full summary, time and id. A new marker compares the current update to
the last time you closed the panel in this window. A job stays visible after the worker leaves.
A report reflects what an agent recorded. Check the underlying artifact before relying on it.

**From a worker** with hub tools, call `progress` when you start a delegated task.

```json
{"state":"started","summary":"Checking the release build"}
```

Save the id returned by the tool. Include it in the report to the opener and reuse it for
milestones. Use `working` for a material change, `waiting` or `blocked` with a required
`next_step`, and `done` with the artifact and checks. For example, substitute the returned id
in this update.

```json
{"id":"<id>","state":"waiting","summary":"Build submitted","next_step":"CI finishes, then the manager checks the result"}
```

Recording a wait leaves the wake to `notify_when`. Keep using `send` for a handoff and
Attention for decisions. A queued or claimed message with an unconfirmed receipt may still
arrive. A typed message has reached the terminal. Check the recipient or the actual result
before repeating an action.

**From a manager**, call `progress` with `{}` for recent jobs or `{"id":"<id>"}` for a job's
updates, up to 40 rows newest first. After checking a `done` result, record `acknowledged`
with its id and a summary of the checks. The portfolio manager supplies `initiative` when
writing to an initiative's job. Initiative managers have access to their own initiative.
Workers can update their own session's jobs. They cannot browse history. When ownership
changes, the manager can continue the record with the same id.

`progress` appends to `.signals/work/history.sqlite` in the manager home. It does not scan
past sessions. For a problem with Chief of Staff itself, use `feedback` (section 19). Keep
secrets out of work updates. Summaries allow 800 characters and next steps 400. Repeating the latest
identical update with the same id adds no row. Keep the id, since omitting it creates a new job.

## 21. Usage: who spent what

`cos usage` (or the hub's `usage` tool, for the manager and the initiative managers) says how many
tokens each initiative and each kind of agent used in a window, what that would cost on the Claude
API, and what is expensive.

```sh
cos usage                         # the last 7 days
cos usage --window today          # or 30d, or --since 2026-12-01
cos usage --initiative shop --json
```

**What it counts.** Every coding agent's own log, read-only: Claude Code's transcripts
(`~/.claude/projects/`, the usage on each assistant message, a streamed message's repeats counted
once; a subagent's transcript under its main conversation), pi's sessions (`~/.pi/agent/sessions/`)
and Codex's (`~/.codex/sessions/`), and the token counts a background run (Doctor) leaves in its
job record, since it keeps no transcript. A harness that logs no usage is "unknown"; nothing is
estimated. Output is ids, tab, ticket and job names, and numbers: never a conversation's text.

**Whose it was.** Each conversation goes to an initiative and a role: manager, initiative manager,
ticket worker, ad-hoc agent, specialist (by class), subagent, or background. The first record that
knows wins, and the output says which (`basis`): the hub's session ledger, a specialist job's
record, a closed agent's record, the debug trace, the launch (`--agent manager` in the manager's
home, `--agent initiative-manager` in an initiative manager's), a ticket worktree (a folder named
like a ticket whose prefix is in the initiative's ticket-worker journal), and last the hub's folder
rule (section 14), which knows the initiative but not the role: "unrecorded". A conversation none of
them places is "unattributed".

The **session ledger** is `.signals/bus/sessions.jsonl` in the manager's home: every hub appends a
line when it registers and when its terminal moves to a new conversation (/clear, /resume, a
compaction), with the role, initiative, terminal, space and tab. The runtime registry is gone after a
reboot; the ledger stays. Conversations from before the ledger existed are placed by the other
records, or by folder.

**What it costs.** The table in `core/lib/usage/prices.py` holds each model's list prices (input,
5-minute and 1-hour cache writes, cache reads, output, fast mode), dated, with the page they came
from. It is an **API-equivalent**: an owner on a subscription doesn't pay it. A model with no price,
or a cache write whose duration the log doesn't say, shows its tokens and "price unknown", and stays
out of every cost and share.

**What is expensive.** The biggest sessions; the cost per ticket for the loop's workers; and the
outliers, by a rule it prints: a runaway session (over $25, or over 5 times the median of its role's sessions of more than 20
API calls, so short checks and restarts don't lower the bar), or a
small task with a huge context (at most 20 API calls averaging 100k prompt tokens or more).

**Speed.** An index in `$XDG_STATE_HOME/cos/usage/` keeps each log's byte offset and its usage by
hour, model and price tier: a call reads only what was appended since, and only the logs written in
the window. The first call of a 30-day window reads everything once (some seconds); later ones take
well under a second.

