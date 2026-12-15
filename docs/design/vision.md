# The Vision build: direction

Status: direction for the build. Each track has its own design beside this file; this one holds
what they share. Where a track design and this file disagree, this file wins.

Names of people and initiatives are made up: the owner is Ann; her initiatives are shop, blog
and acme.

## Why

Today one manager and its initiative managers work from one clone, watch signals by re-arming a
script, and hand work over through `inbox/` and `outbox/` folders. The Vision turns that into:

- a framework that installs as a package, apart from the folder the owner's manager lives in,
  and that updates through a signal and a guided skill;
- one signals bus: sources → ingest → a decision tree → a router → delivery through the hub,
  with claim or pass, so nothing is lost and nothing is handled twice;
- one append-only log for signals and messages, and a durable queue per recipient;
- specialists: a class onboarded once, an interface per home, an instance that only exists
  when its interface passes;
- a demo: a second home with made-up initiatives and scripted agents, in its own Herdr window,
  that shows all of it end to end and is removed without a trace.

## What is decided

1. **Nothing changes for a fork that switches nothing on.** Every new behaviour is reached
   through a new setting, command, file or folder, and every setting defaults to today's
   behaviour. The contract snapshot (`core/tests/golden/`) is the mechanical form of this rule.
2. **A home is chosen explicitly, never guessed.** Order: `--home`, then `$MANAGER_HOME`, then
   the home the script was called through (`<home>/core/bin/x.py` behind a `core` link), then
   the code's own folder when it is a clone, then the pointer file when the code is a package.
   A clone never reads the pointer file. No code looks at the working directory or at a fixed
   path. `MANAGER_HOME` stays the one variable.
3. **ROOT is where the code is; HOME is the install.** Code is imported from ROOT only. A home
   reaches the code through links (`core`, `docs`, skills) and one small `bin/manager` script.
4. **Every home has a place.** `core/lib/place.py` gives a home its key, Herdr core session,
   Herdr home, hub folder and unit suffix. A home with no `[machine]` table in `manager.toml`
   is the primary and gets exactly today's values. Any other home names a `key`; two homes
   share nothing but the code. Herdr variables are set from the place for a non-primary home,
   never inherited. `COS_HUB_DIR` carries the hub folder to child processes.
5. **The hub is a package behind the same command.** `core/bin/cos-mcp.py` stays the entry.
   Tools live in `core/lib/hubtools/`, one module per concern; `catalog.py` holds the order.
   A new tool is one module (or one spec in its module) and one name in the order.
6. **The big old files grow only by registration** (`cos-mcp.py`, `cos.py`, `attention.py`,
   `hub.py`, `policy.py`, `watch.py`, `instance.py`). Logic goes in a module of its own.
   Three folders are found by listing them, so two tracks never edit one list:
   `core/lib/hubtools/` (tool modules), `core/lib/checks/` (what `cos check` verifies; each
   module returns problems for a home), `core/lib/commands/` (extra `cos` subcommands).
   `core/lib/overview.py` is the one place that says how an initiative is doing; `cos status`
   output stays as it is and the hub's `status` prints the overview.
7. **One log.** `<manager home>/.signals/bus/log/YYYY-MM.jsonl`, append-only, one global
   sequence number, kept (closed months compressed). Entry types: `event`, `delivery`,
   `resolve`, `message`, `drop`, `dead`, `source`. Every entry has `seq`, `ts`, `type`.
   An event keeps `kind, text, action, tag, level, within` and adds `id, facts, labels,
   classified_by, confidence`.
8. **One bookmark file per listener, two cursors**: `signals` and `messages`. A message never
   moves the signals cursor. A listener's first cursor is the log's end.
9. **Listener names are stable**: `manager`, `im.<initiative>`,
   `specialist.<initiative>.<name>`, `agent.<session id>` (a worker's queue survives close
   and resume). Never a terminal id.
10. **The manager owns every listener and the whole tree.** The tree is a Python file in the
    install exporting `ROOT`; rules never see the event's text. Leaves: route (owner chain and
    FYI listeners, at a level), keep for the briefing, raise an Attention item, drop (logged,
    in the digest). An urgent event is never dropped. Unsure inside a branch goes to that
    branch's initiative manager; unsure at the root goes to the manager.
11. **Claim or pass.** Only an event the router gave an owner can be resolved:
    `resolve(event, handled | delegated | passed, note)`. Auto-pass after the wait of its
    level; the chain ends with an Attention item. All waits are read from settings (seconds in
    the demo), never constants.
12. **Messages are delivered at once; signals by level** (urgent now, important 10 minutes,
    info 1 hour). A `report` stays quiet: queued and counted, never pushed.
13. **Three switches, each off by default**, each usable alone:
    `[signals] engine = "watch" | "bus"`, `[hub] messages = "mailbox" | "both" | "log"`,
    `[cos] stop = "now" | "wind-down"`. The spool stays the last-metre transport to a live
    terminal; the log and the cursors decide what is owed.
14. **A source is a program that prints events.** The plumbing does scheduling, the bookmark,
    dedupe, timeouts and the declared secrets. A source runs only when its file hash was
    approved. Old `Source` classes run unchanged through an adapter.
15. **No interface, no specialist.** A class (`store/specialists/<class>/`) plus a home's
    interface gives an instance; the interface check must pass or the instance is refused or
    suspended. Launch is refused when a declared input is missing or the class changed since
    the owner's yes. State: `initiatives/<i>/specialists/<name>/` or `owner/specialists/<name>/`
    with `interface/ memory/ jobs/<job>/ transcripts/`. An instance can only narrow its class's
    policy. Ad hoc agents stay as they are.
16. **One skill store, one provider.** `core/lib/skillstore/` says exactly which skills a
    session gets and assembles them at launch. Exact on pi, additive on Claude Code: say so.
17. **One version truth**: `core/VERSION` (`N.N.N`), tag `v<VERSION>`, a note in
    `core/releases/`. An install records its version in `<home>/.cos/version.toml`.
    Migrations are idempotent steps with a `done_when`; today's recommendations are read as
    migrations of kind `ask`. An update is only ever installed with the owner's yes.
18. **The owner profile** is `<home>/owner.toml`. Who sees what is code: name, language and
    time zone reach every agent; company and tools reach the manager and initiative managers
    only. The time zone is inferred from the machine each session.
19. **The demo is a real home with a key.** It never touches the primary home, its Herdr
    home, core or hub folder; it refuses when it cannot prove that. Its agents are scripted
    stand-ins that talk to the real hub over the real wire. One tour, defined as data, has two
    drivers: headless (the build's end-to-end test) and the window.
20. **The framework is plumbing only.** No source for an outside service, no client tree, no
    owner data in this repository. Examples and the demo seed are made up.
21. **Approved for this build:** everything the Vision page marks proposed or designed.
    Wind-down ships behind its switch; exact-action grants ship inert (nothing tells agents to
    use them until the owner has seen one fire).

## Words

- **ROOT, HOME, place, primary home**: as above.
- **Fork layout**: ROOT and HOME are one clone (every install today). **Split layout**: ROOT
  is a package or another folder, HOME is a folder the owner picked.
- **Listener**: a named recipient with a bookmark. **Owner chain**: the listeners that must
  act on an event, in order. **FYI listener**: gets a copy, owes nothing.
- **Class, interface, instance, job**: the parts of a specialist.
- **Beat**: one step of the demo tour: a cue, what must be true after, what a person sees.
- **Contract snapshot**: what a session sees (hub tools, instructions, arguments, defaults),
  stored byte for byte under `core/tests/golden/`.

## The map: who owns what

| Area | Code | Design |
|---|---|---|
| Home and place | `core/lib/paths.py`, `core/lib/place.py`, `core/lib/checks/` | `foundation.md` |
| Hub | `core/bin/cos-mcp.py` (entry), `core/lib/hubtools/`, `core/lib/hub.py` | `foundation.md`, `hub-messages.md` |
| Signals bus | `core/lib/bus/`, `core/bin/cos-bus.py`, `core/bus-sources/` | `signals-bus.md` |
| Messages on the log | `core/lib/message_log.py`, `core/lib/message_queue.py`, `core/lib/agent_record.py`, `core/lib/overview.py` | `hub-messages.md` |
| Wind-down, grants, loops | `core/lib/winddown.py`, `core/lib/action_grants.py`, `core/lib/loops.py` | `lifecycle.md` |
| Specialists | `core/lib/specialists/`, `core/bin/specialist.py`, `core/examples/specialists/` | `specialists.md` |
| Skills | `core/lib/skillstore/`, `core/skill-sets.toml` | `specialists.md` |
| Versions and updates | `core/lib/release/`, `core/releases/`, `core/migrations/`, `core/lib/commands/` | `packaging.md` |
| Install and wiring | `core/lib/wiring/`, `chief_of_staff/`, `pyproject.toml` | `packaging.md` |
| Owner profile | `core/lib/owner/`, `core/templates/owner.toml` | `packaging.md` |
| Demo | `core/demo/`, `core/lib/demo/`, `core/bin/demo.py`, `bin/demo` | `demo.md` |
| Quality | `pyproject.toml` (tools), `tools/quality/`, `core/tests/test_architecture.py`, `core/tests/test_contract.py` | `foundation.md` |

State on disk, all in the manager home unless said: `.signals/bus/` (`log/`, `bookmarks/`,
`listeners/`, `sources/`, `seen/`, `agents/`, `status.json`, `service.lock`); `.cos/`
(`root` link, `version.toml`, `migrations.log`); `store/` (skills, specialist classes);
`owner/` (the owner's own specialists); `signals/tree.py` and `signals/fixtures/`;
`sources/<name>.py` with `<name>.toml`. The hub folder (runtime, per place) holds the spool,
the assembly of a session's skills, and nothing durable.

## What a fork that changes nothing sees

Nothing. With no `[machine]`, `[signals] engine`, `[hub] messages`, `[cos] stop`, no `store/`,
no `owner.toml`, no `.cos/`, no `[loops]` table: every argv, every tool, every default home,
every link target and every line a session reads is byte-identical to before. New hub tools
appear only for a session whose home switched the feature on, except where a phase is marked
as changing the contract, names the tool in the `CHANGED` list and ships a news note.

## How it is built and tested

- **The bar** is in `pyproject.toml` and `tools/quality/check.py`: a new file is clean under
  the full lint set, formatted, and passes `mypy --strict` when it is library code; an old
  file may not get worse and a line a change adds must be clean. A new file holds at most 400
  lines, a function 50, complexity 10. Python 3.9, standard library only.
- **Shape**: a package per area under `core/lib`; one job per module; layers inside a package
  go model → store → logic → service and nothing imports upward; a library module takes the
  clock, the environment and every path as parameters and runs nothing at import; entry
  points are argparse plus one call. No module is named like a standard library module, and
  no program is run from inside a package folder.
- **Tests, three levels.** (1) Every component has a test module of its own, named after it
  (`core/lib/bus/router.py` → `core/tests/test_bus_router.py`), that passes alone in a fresh
  process and covers the component in-process. (2) Tests between neighbouring components
  where they meet (ingest → tree → router → log; send → log → queue → delivery). (3) The
  demo tour, headless: every user-visible behaviour is a beat, and the whole tour runs in
  the test suite. Old tests are frozen unless a phase names the file.
- **Tests never touch the machine**: a temp home, a temp hub folder, a stand-in Herdr, a
  passed-in clock; no network, no real session, no sleep.

## Tracks and phases

Foundation first, in order; then the tracks side by side where their files do not meet; then
the phases where tracks meet, and the tour of each.

| Track | Phases |
|---|---|
| Foundation | F0 quality bar · F1 contract snapshot · F2 one rule for the home · F3 places · F4 the hub in modules · F5 the panel's pointer |
| Demo | D1 home and seed · D2 scripted stand-in · D3 the tour, headless · D4 the window · D5 the guide |
| Signals bus | B1 ids and facts · B2 log, bookmarks, queue · B3 the tree · B4 router, claim or pass · B5 schedules, source contract, runner · B6 service and the engine switch · B7 the connector in the hub · B8 fixtures, replay, digest, lookup and model nodes · B9 skills and docs |
| Hub messages | H2 status says what check says · H3 session ids and resume · H4 a worker reaches the manager · H5 messages written to the log · H6 the durable queue · H7 messages point at documents · H8 the mailboxes retire |
| Lifecycle | L1 wind-down · L2 exact-action grants · L3 loop watch |
| Specialists | S0 store paths · S1 class manifest · S2 interface, check, registry · S3 which skills a session gets · S4 assemble at launch · S5 class policy and narrowing · S6 jobs and opening an instance · S7 closing a job · S8 standing instances and health · S9 skills and docs |
| Packaging | P1 version and stamp · P2 release notes and migrations · P3 wiring · P5 the launcher · P6 `cos install` · P7 owner profile · P8 backup reminder · P9 the package · P10 update check, `cos update`, the update skill · P11 adopting a clone |
| Where tracks meet | I1 a standing specialist as a route leaf · I2 the update source on the source contract · TB, TH, TS, TP the tour of the bus, of messages and lifecycle, of specialists, of updates |

## Not built by an unattended run

Each needs the owner: switching any of the three settings in a real home; installing or
loading a unit; running `cos adopt` on a real clone; publishing or tagging a release; a live
session to prove exact skills and strict MCP on Claude Code; a live check that an exact-action
grant fires; the demo in its window (the build proves it headless and with a stand-in Herdr).

## Rules for whoever builds this

1. Read this file and your track's design before anything else. Look a name up; never invent
   one.
2. Build your phase and nothing else. Its "not in this phase" list is binding.
3. Made-up names only. The repository is public.
4. Write a component's tests with the component. A change with no failing-without-it test is
   not done.
5. Never weaken a check to pass it: no `noqa`, no `type: ignore`, no skipped test, no
   regenerated snapshot in a phase that may not change the contract.
6. Never touch a real home, a real Herdr, a real session, the network or a credentials file.
