# Design: `cos`, one verb to start and stop an initiative

A design record: what `cos` and its hub do, and why. The guide (sections 13 and 14) says how to
use them.

## Status

The initiative CLI and hub commands are built. Herdr has been used to check that a detached
restart can outlive its calling tab. Running the demo's worker open-and-close beat in a live
window still waits for the owner on a display.

## Why

Without it, every initiative starts differently: `shop --local --gui --no-apps`, `claude-shop`,
`claude-acme --pm`, `claude-blog --pm`. The settings are spread over each initiative's launchers,
its stack CLI, its `manager.toml` and its charter. The manager has to remember each one, and gets
it wrong (an initiative started with the full app instead of a light one). `cos` is the same words
for every initiative, and one file per initiative says what those words mean there.

## Commands

```
cos run <i> [word…] [--light]   start the parts the words name; no words = the default profile
cos stop <i> [word…]    stop them, in reverse order; no words = the default profile
cos restart <i> [manager]   close <i>'s initiative manager's tab, open it again on its conversation
cos restart --manager   the same for the portfolio manager; legacy installations can start it fresh
cos start --manager [--status]   a fresh manager session in the background, when none runs
cos status [<i>]        what runs: every initiative, one line each, or one initiative part by part
                        and pane by pane
cos new <i> [--folder F] scaffold initiatives/<i>/ (charter, state, initiative.toml) and its space
cos check [<i>]         validate initiative.toml (every initiative when no name)
cos views [--build]     what each space's [view] shows; --build puts the views in Herdr (views.md)
cos views --chats [--fix]  whether each manager has one chat tab; --fix closes the extras (views.md)
cos spaces [--json]     which initiative each Herdr space belongs to (the window's Initiatives list)
```

- **Words** after the name are part names or profile names, mixed freely: `cos run shop`,
  `cos run shop agent`, `cos run shop services agent`, `cos run shop full`. No `--profile`.
- **`run` is idempotent.** It starts only what isn't running and says so for the rest. A part's
  `needs` start first, also only if they aren't running (`cos run shop agent` brings the
  services up when they're down). If a part fails to start, the parts that need it are skipped
  and `run` exits 1.
- **`run --light` starts only the parts named**, never what they `need`: `cos run shop manager
  --light` is the initiative manager alone, in tab 1, with the services down. A `space_by` part
  still builds the space when it isn't open (cos never makes that space itself); in an open space
  nothing else starts. Discuss starts a stopped initiative manager so (docs/design/attention.md).
- **`stop` touches only what the words name**: never a part's `needs`, never a tab no part names,
  never the space itself. An agent tab whose agent is working is left alone unless `--force`.
- **`restart` brings a manager back on its own conversation, from any state**, so it has the hub's
  new tools (the `cos` server's tools are fixed when a session starts) and the skills as they are
  now, and keeps its context. Its agent runs, its tab holds only the shell its agent left, or it
  has no tab: it opens the tab again with the same arguments plus `--resume=<session id>`, and a
  first message that says it was restarted. It takes only the `manager` part, or `--manager`;
  other parts restart with `stop` and `run`. Below.
- **A reopened tab keeps the labels other programs gave it** (`core/lib/tab_labels.py`). A stack CLI
  may find its space by a label on one of the space's terminals, and stop its stack when no live
  terminal has it. `restart`, and `run` on a tab whose program ended, carry every label that isn't
  Herdr's or cos's over to the new terminal. When no other tab has them, a stand-in tab
  (`restarting`) holds them until the new one runs; if it never does, the stand-in stays and cos says
  so. The managed reload (`[reload] enabled`) doesn't do this yet.
- **What else runs in the tab stays open** (`core/lib/still_open.py`). The owner's command pane
  (`for-owner.py`) sits in the manager's tab and may wait there for hours. When a pane beside the part's own
  runs something, `restart`, `stop` and `run` close only the part's pane and call the tab
  `<name> · still open`: nothing moves, and the next start makes its own tab. cos says what stayed, and a
  restarted manager gets a `still_open` line in its own signal watch. Shells at their prompt go with the tab.
  A wind-down's sweep and the closing of a stack's space leave such a tab, and any tab where a
  command waits for the owner, `--force` or not. Managed reload refuses a tab that holds more than its agent.
- **One start of a part at a time.** `run` and `restart` take the part's start lock
  (`<hub dir>/starting/<i>.<part>.lock`) before they look and open a tab: a second start waits for
  the first, then finds it running ("already running; to restart it: cos restart <i>") instead of
  opening a second one beside it. While the first runs, `status` says "starting".
- **A tab that holds a shell is not a running agent.** hc names a terminal's `agent`; an agent
  that ended (or a launcher stopped at a prompt) leaves the tab's shell (`zsh`, `bash`), which is
  live. `status` says "stopped, holds a shell (zsh)", `run` starts it again, and the hub doesn't
  list such a terminal when the hub its labels name has gone (a labeled shell whose hub runs is a
  stand-in, kept).
- **Two spaces with one name.** When more than one space answers to the initiative's space (by
  name, or a stack CLI's by its id), `run` and `restart` act only when exactly one runs the
  manager's agent and it is the one cos finds, and name the other; otherwise they do nothing and
  name each space, its tabs and whether its manager tab runs an agent, with the `space.close` to
  run after a look. cos never closes a space itself.
- **`status` reads, never changes anything.** Exit 0 always; `check` is the one that fails.
- **`status <i>` says what runs where in its spaces** (below), so an agent knows what a stop, a
  restart or a cleanup would touch before it acts.
- **No `cos add …` grammar.** The manager edits `initiative.toml` directly; `new` scaffolds it and
  `check` validates it.

## `initiatives/<i>/initiative.toml`

It lives in the initiative's notes folder, next to `charter.md` and `state.md`, so it is in the
fork's git and the initiative's folder sees it as `.manager/initiative.toml`.

```toml
folder   = "~/code/shop"                 # the initiative's own folder; default: this folder
repos    = ["~/code/shop-api"]           # repositories outside it whose worktrees are its too
space    = "shop"                        # its Herdr space; default: the initiative's name
space_by = "services"                    # the part whose command builds the space; default: cos does
launcher = "claude-shop --local --new"   # how its agents start; parts may override

# A command part that manages itself: cos runs it and waits, `up` says whether it runs.
[parts.services]
run  = "shop --local --gui --no-apps --no-attach"
up   = "ss -ltnH 'sport = :8080' | grep -q ."     # exit 0 = running
stop = "shop stop"
wait = 180                                        # seconds `up` may take after `run`; default 60
health = "shop health"                            # read-only check for the hub's status with health
logs = "shop logs --tail 50"                      # read-only; prints its recent log lines

# A command part without `up`: it runs in a tab of its own, and the tab is the process.
[parts.worker]
run = "npm run worker"

# An agent part: a tab with an agent, started through the launcher.
[parts.agent]
tab   = "agents"                 # default: the part's name
needs = ["services"]

[parts.manager]                  # the one fixed name: the initiative manager, always tab 1
launcher = "claude-shop --pm"
mcp      = ["plane"]

[parts.marketing]
prompt = "agents/marketing.md"   # first message: "Read <its absolute path> and follow it."
env    = { BRAND = "acme" }

[parts.apps]                     # shop's apps exist only in a stack started with them
run  = "shop --local --gui --no-attach"
up   = "ss -ltnH 'sport = :3000' | grep -q ."
stop = "shop stop"

[profiles]
default = ["services", "agent"]
full    = ["apps", "agent"]      # the full stack also answers `services`' up, so agent's need holds

[board]                          # its ticket board: what its agents may write with no prompt
tools   = ["mcp__claude_ai_Plane_MCP__*"]   # the board connector's tools (Claude Code tool names, * patterns)
project = "<the board's project id>"         # calls on this project are its own board
names   = ["SHOP", "Web Shop"]               # its short and full name, when calls may carry those instead
# project_arg = "project_id"                 # the argument that names the project (default)
# action_arg  = "action"                     # the argument that names the action (default)

[mcp.plane]                      # servers an agent part names in `mcp`, as in .mcp.json
command = "plane-mcp"
args    = ["--workspace", "x"]
```

**`repos`** (optional) lists folders, besides `folder`, that are the initiative's: the hub counts
an agent in a space of its own as the initiative's when the space is in one of them, or on a git
worktree of a repository there (section "Which initiative a space is", below). It is needed only
when the initiative's runs branch from a repository outside `folder`. Each must be a folder;
relative paths are from this notes folder, as for `folder`. `cos check` says when one isn't.

**PATH.** Herdr and the hub may be started at boot by a service manager that never reads the
owner's shell files, so a tool those files put on `PATH` (one from nvm, say) would be missing. cos
asks the owner's login shell (`$SHELL -ilc`) for its `PATH` and runs every command part's `run`,
`up`, `stop`, `health` and `logs` with it, keeping this process's own extra folders in front
(`core/lib/login_path.py`). The answer is reused for 10 minutes. Only `PATH` is taken: another
variable a stack CLI needs goes in `env`. A shell that gives no answer within 10 s leaves the
`PATH` as it was, and a start that then fails says so. Agent parts are not changed.

**Parts.** A part is either a command part (`run`) or an agent part (no `run`). Keys:

| Key | Command part | Agent part |
|---|---|---|
| `run` | the command (a shell line, run in `folder`) | — |
| `up` | a shell check, exit 0 = running. With it, cos runs `run` in the foreground and then waits up to `wait` s for `up`. Without it, `run` goes in a tab named after the part, and the tab's terminal being live is "running" | — |
| `stop` | the command that stops it (with `up`); without `up`, stop closes the tab | — |
| `wait` | seconds `up` may take to pass after `run` (default 60) | — |
| `health` | a read-only check the hub's `status` runs with `health`: exit 0 = healthy, its last line is shown. Never run by `cos run` or the up wait | — |
| `logs` | a read-only command printing the part's recent log lines; `status` with `health` shows the last of them and counts error lines. Without it, a part in a tab shows the end of its tab | — |
| `launcher` | — | the command that starts the agent (default: the top-level `launcher`). Required one way or the other: cos never falls back to a bare `claude` (writing `launcher = "claude"` is fine) |
| `prompt` | — | a file (relative to this folder), sent as the first message "Read `<path>` and follow it." |
| `task` | — | a literal first message instead of `prompt` |
| `mcp` | — | MCP server names, each defined in `[mcp.<name>]` here or in the folder's `.mcp.json`; the `[mcp]` ones are passed as `--mcp-config` |
| `tab` | tab name (without `up`) | tab name (default: the part's name) |
| `folder` | where it runs (default: the top-level `folder`) | where the agent starts |
| `env` | extra environment (merged over the top-level `env`). `PATH` is the owner's login shell's (below); one set here replaces it whole | same, set with `env K=V` before the launcher |
| `needs` | parts to have running first | same |
| `resume` | — | `false` when its launcher refuses `--resume` (it always starts a new session): `cos restart` then starts it afresh, with its first message, instead of trying. Default `true` |
| `off` | — | `true` keeps the part from starting: `cos run` skips it (it says so), `cos restart` refuses, and a fleet launcher that reads `initiative.toml` leaves it. For an initiative whose owner wants no running manager. Default `false` |

A plain string is a command part: `worker = "npm run worker"` is `{ run = "npm run worker" }`.
`manager` must be an agent part, and needs `initiatives/<i>/manager.toml` to say
`kind = "initiative"` (an initiative manager exists, section 12 of the guide).

**Profiles** are named lists of parts. A profile may not share a name with a part. `default` is
what `run` and `stop` use with no words; an initiative with no `default` needs words.

**`[view]`** (optional) is what the initiative manager's space shows (design: `views.md`): the
agent's chat and its terminal in one slot, the panes beside it, and which of the two shows after a
start. The manager's own space takes the same section in `manager.toml`. With chat on and no
`[view]`, a space shows the chat and the terminal alone.

```toml
[view]
front = "chat"         # chat (default) or terminal
side  = ["board"]      # panes beside the slot, left to right; "attention" is shipped

[view.board]
mod    = "herdr/board" # a mod folder of the initiative's, or a mod already in Herdr's mods/
width  = 360           # px (default 360)
column = "doing"       # every other key is a prop the mod gets
```

`cos check` and `cos views` say what each view shows, or what is wrong with it. A start of a
manager or an initiative manager builds every view once its tab runs; `cos views --build` does it
by hand after a change.

**That's all it holds.** Merge policy, repos, boards, signals and secrets stay where they are
(below).

## How a part maps to Herdr

```
 space "shop"  (top-level `space`, default the initiative's name)
 ├ tab 1  manager      the `manager` part, moved to position 1 when cos opens it
 ├ tab    agents       an agent part (`tab = "agents"`)
 ├ tab    worker       a command part without `up`
 └ tab    shop-33    not a part: a worker the manager opened. cos lists it, never touches it
 services              a command part with `up`: the stack CLI builds its own tabs
```

- **The space** is found by name in `herdr-app ls`, else by its id (a stack CLI's space can have its
  name as its id). When a part needs a tab and there is no space,
  cos makes it with `space.new` (that tab first); otherwise `tab.new` in it, with `focus: false`,
  so the window doesn't jump. A stack CLI that builds its own space (shop does) makes it first,
  and says so with `space_by`: then cos never makes the space. When a tab part needs it and it
  isn't open, cos starts the `space_by` part (if it isn't running) and joins the space it builds;
  if none appears, the tab part fails. Reason: a stack CLI looks its space up its own way, may not
  see one that `space.new` made, and builds a second one with the same name beside it.
- **The manager's tab is first.** In a space that already exists, cos moves it to the front
  (`tab.move`, index 1) and watches the order until it has held for 3 s, moving it back each time
  a tab lands in front (for up to 30 s, then it says so). Reason: a stack CLI's tabs can join the
  space a moment after a single move, and push the manager's tab back.
- **The space keeps its name.** Herdr calls a space nobody named after the repo its first tab is in, so
  the name changes when that tab closes. Before cos opens a tab there, or closes the manager's to
  restart it, it stores the name (`space.rename`). A name someone gave it is never changed.
  Reason: a stack CLI built its space without storing a name; the manager's own restart closed the first
  tab, the space took the next tab's folder name, and the restart could not find it
  (`core/lib/space_names.py`).
- **No second space.** Before `space.new`, cos looks for a space open on the initiative's folder
  under another name. If there is one, it makes nothing, fails the tab part, and says what to set
  (`space = "<that name>"`, `space_by = "<the part>"`), or, for a space nobody named, how to name
  it: a name Herdr made up is never one to configure. Reason: a stack CLI that names its space its
  own way (`shop-local`) and an initiative.toml that doesn't say so left two spaces for one
  initiative.
- **One space, one initiative manager.** Every start of a command part with `up` goes through one
  place (`start_services` in `core/bin/cos.py`): `cos run`, a restart's needs, a fleet keeper, the
  hub's start tool. When the space was open before the command and the command built a second
  space under the same name (by name or by id), cos moves every running terminal of the second
  space into the first, one at a time, in a tab of the same name (`agents-2` when that name is
  taken), and closes the emptied space; mod tabs with nothing running close with it. Nothing that
  runs is ended. `cos hub-check`, which a fleet keeper runs every minute or so, does the same for a
  second space it finds, once its newest terminal is 15 s old (a stack CLI may still be adding tabs
  to it). The space kept is the one the initiative manager runs in, else the one open before.
  `core/lib/space_merge.py`. A stack CLI may start its own initiative manager in its first tab; the
  hub refuses that one when it registers while another runs (`core/lib/one_manager.py`): it closes
  its pane, and only when Herdr won't close it does the owner get an item naming the terminal.
  Reason: a stack CLI that missed the open space built its own beside it, and its first tab started
  a second initiative manager. cos changes nothing in a CLI it doesn't own; a CLI that can start
  without its agent (`--no-agent`) should be run so in `run`, which saves the refused start.
- **Running** means: for a tab part, a tab of that name in the space with a live terminal (`hc ls
  --json`), or its terminal below an Attention item, moved there by Discuss (its `attention.*`
  home labels name this space and tab: docs/design/attention.md); for a command part with `up`,
  its `up` exits 0 within 10 s.
- **Stop** closes the part's tab (`tab.close`, confirmed) or runs its `stop`. A space cos made
  closes when its last tab goes (Herdr does that). A space a stack built (`space_by`) keeps the
  stack's own tabs, shells once it is down: when a stop leaves every part stopped, cos closes that
  space, if nothing but shells at their prompt (or nothing) is left in it: never with an agent,
  a terminal Discuss moved, or a shell running something someone started by hand (a dev server, a
  build: `hc get`'s foreground is another process than the shell), and it says why it left it
  open. `core/lib/stack_space.py`. A part below an Attention item is sent home
  first (`stop` and `restart` alike), then its tab is closed.
- **A stack's own tab is its part's.** A command part with `up` has no tab cos opens, but a stack
  that builds its space usually names one after it (`services`): `cos status` marks that tab's
  terminals as the part's (`· part services`), and a wind-down's sweep leaves it while the part runs.
- A tab whose program ended is closed and opened again by `run` (it is the part's, by name).
- Every `herdr-app` and `hc` call runs without the caller's Claude Code and Herdr markers, as
  `bin/manager` does, so an agent cos opens never thinks it is nested.

## How it fits what exists

| What exists | With `cos` |
|---|---|
| `bin/manager` | The entry point. Its first run also links `~/.local/bin/cos` to `core/bin/cos.py` (never over another command of that name), as it links itself. |
| `core/launchers` | Unrelated: those are the Manager.app / desktop entries that open the 👑 space. |
| The initiatives' launchers (`claude-shop`, `claude-acme --pm`, …) | Stay, and are what `launcher` names. cos adds only `--mcp-config` (for `mcp`), the hub's arguments for the `manager` part, and the first message. |
| The initiatives' stack CLIs (`shop`, …) | Stay; a command part calls them, never replaces them. Their own status and log commands stay theirs. |
| `core/bin/new-initiative-manager.py` | Makes the initiative manager's home, and prints the `manager` part to add to `initiative.toml`. |
| `initiatives/<i>/manager.toml` | Stays: the initiative manager's scope and secrets. cos only reads `[instance] kind`. |
| Charters | "How an agent starts here" says `cos run <i>`; the launcher detail is in `initiative.toml`. |
| The `open-agent` skill | Workers for one task get a tab through the hub's `open_agent`, with a brief; `cos` is for the standing parts. |

Merge policy, repos, boards, signals and secrets are not in `initiative.toml`: they stay in the
charter, the initiative's own repo and its sources.

**Code:** `core/bin/cos.py` (the CLI), `core/lib/initiative.py` (read and validate
`initiative.toml`), `core/lib/toml_lite.py` (the TOML subset it uses: tables, arrays, inline
tables; Python 3.9 has no `tomllib`), `core/lib/herdr.py` (the Herdr calls), tests in `core/tests`.
The template `core/templates/initiative.toml` is what `cos new` writes.

## Decisions

- **Left to the stacks:** remote machines, restarts and logs stay with each
  initiative's stack CLI.
- **`cos stop <i>` with no words** stops the default profile, not every running part (which would
  close more than was asked).
- **`cos new` opens the space**, with one `term` tab in the folder.
- **A part a stack starts only with a flag** (apps on a stack started without them) can't be added
  to a running stack: `cos run` says so and exits 1. The stack CLI can grow a way to add it.
- **`up` checks** are whatever exits 0 when the part runs: a port probe works; a stack CLI's own
  "is it up" command is better.
- **`health` and `logs` are for looking, not starting (2026-12-16).** `up` says whether a part
  runs; `health` says whether it works (a health endpoint, the stack CLI's own check), and `logs`
  prints its recent lines. Only the hub's `status` with `health` runs them, each with a 20 s limit,
  so an agent sees the stack's state in one call instead of running the stack CLI in a shell.
  They must change nothing.
- **A part Discuss moved below an Attention item runs (2026-12-07).** `cos status` said "stopped,
  no tab manager" for an initiative manager sitting below an item in another tab, and `cos run`
  would have started a second one. `stop` and `restart` send it home first rather than refuse: the
  owner asked for them, and restart reopens it in its own tab either way. When Herdr can't be asked
  whether it was moved, `run` starts nothing and says so.

## What runs where: `status <i>`'s space section (2026-12-16)

`cos status <i>` and the hub's `status` for one initiative end with its spaces, one line per pane,
grouped by tab: the initiative's own space, then every other space the hub counts as its (a ticket
run's or a worktree's, by its agents' labels or its folder: `hub.space_owners`, the rule `cos
spaces` and the sidebar use too).

```
  space shop · on screen · tab web shown
    viewer: docs/plan.md
    tab im
      t2 claude-code · initiative manager · idle 4m · session 0f3c9a2e-… · part manager
    tab web
      t3 shell ~/work/shop · runs node · part web
      t4 shell ~/work/shop · at prompt
    tab notes
      chat
  space ticket 42 (~/work/shop/wt/t42) · not on screen · tab 1 shown
    tab 1
      t6 claude-code · ticket run · needs you 2m
  elsewhere: t5 claude-code · worker, opened by t2 · idle · in 👑 manager / review
```

- **An agent**: its harness, its role (initiative manager, worker, ticket run), its status and for
  how long (`hc get`'s `status_ms`), and its session id when known. "needs you" is Herdr's
  `blocked`: waiting on a prompt in its terminal, the same signal the sidebar and the chip use.
- **A shell**: its folder and what runs in front of it (`herdr.in_front`, which `stack_space`
  uses to keep a space open), or "at prompt".
- **A mod**: `viewer: <file>` for the doc viewer, `chat`, `Attention`, else `mod <name>`. A space
  with its own view (design/views.md) says what its viewer shows first.
- `· part <name>` marks a part's tab (by name, a stack's own tab too). An agent of the initiative
  outside these spaces (Discuss moved it) is listed last, with where it is.
- Only terminal ids are shown: they are what `read_agent`, `close_agent` and `send` take.
- **Read-only and bounded.** It is read in a thread given 8 s (`SPACE_TIMEOUT`): a Herdr that
  isn't running, errors, or doesn't answer in time makes the section one line, `space: unknown (…)`,
  and `status` still answers. `core/lib/space_status.py`.

Without an initiative, each line adds a count from the window it already read:
`space: 3 tabs, 1 needs you` (the hub), `space open (3 tabs, 1 needs you)` (`cos status`).

## `cos start --manager`

The one way to start the manager again, for the launcher, the manager chip in the window, `cos
restart --manager` with no tab, and an agent's shell: always a fresh session that loads
`session-start`, never a resumed one. It does nothing when the manager runs or a start or restart
of it is under way, and otherwise starts in the background (a session of its own, a clean
environment, `MANAGER_HOME` the manager's home) and returns at once. `--status` prints JSON for the
chip: `running`, `starting` or `down` (and whether the last start failed, and why). Its pid file,
result and log are in the hub's `restart/` folder. Design: [manager-start.md](manager-start.md).

## `cos restart`

### Managed launcher protocol

Managed reload is selected only when the owner set `[reload] enabled = true`, or when the request
asks for it (`--new`, or a queued request resuming). Otherwise `cos restart` restarts as before,
whatever the tab runs: an installed adapter, a leftover receipt or a Codex manager in the tab does
not select it, so turning it off never blocks a restart.
The owner configures the scopes described in the [guide](../GUIDE.md#managed-fleet-reload). The
on-disk CLI runs the same coordinator as the MCP tool. A request from a registered Herdr session
hands off to a detached process. The host command outside Herdr runs synchronously. A shared
`~/.cache/cos-fleet.lock` serializes reload with the installation's fleet launcher. Fleet launchers
that support reload should take the same lock.

The coordinator runs the installation-owned `overrides/herdr-launchers/reload.py` with Python and
passes one JSON object on stdin. The request has `version` 1, `home`, `role`, `initiative`, `harness`,
`session`, `cwd`, `terminal`, `tab`, `space`, `pid`, `space_name` and `tab_name`. The adapter must
verify that the reported launcher, session and identity agree with the live target and installed
configuration. Planning must leave the session and Herdr layout alone. A plan returns
`{version: 1, harness, argv, task}` with the same harness. The argv is invoked directly in the
original slot. Set `task` to an empty string if argv already includes the startup prompt. Do not
return credentials or depend on a shell.

An adapter can also return a `verification` value for native resume. COS resends that value with
`action="verify"` and the replacement registration while retaining the original session ID. Return
`{version: 1, harness, pending: true}` while verified evidence is still being established, or
`{version: 1, harness, session}` after proving that exact conversation. An adapter with an independently
verified native binding may omit the extra phase. A nonzero exit, invalid response, wrong harness or
wrong session produces a refusal or uncertain receipt, according to whether the old tab was closed.

The receipt at `.signals/reload/manager.json` or `.signals/reload/initiative-<name>.json` records the job and
the observed replacement. A matching live registration alone does not establish tools-ready.
The coordinator observes the replacement's flushed MCP `tools/list` response and records the
role-appropriate inventory. Use `--status` to read the receipt in another process. Treat the
configuration, adapter, state folder and Herdr socket as part of the trusted installation.

### Legacy launcher path

Why: a release can add a hub tool, and a manager or initiative manager that runs all day would
only get it at its next start. Stopping and starting it loses its context; `--resume` keeps it.
How a session hears that it should restart: the `news` source (`core/news/README.md`).

- **The session id.** Claude Code gives a session's MCP servers its id in
  `CLAUDE_CODE_SESSION_ID`. Each hub server labels its terminal with it (`cos.session`, beside
  `cos.role`), so `cos restart` reads the id of the session it is about to close. A session whose
  hub started before this existed has no label: cos then reads the id from its hub's process, the
  `cos-mcp.py` whose environment has that terminal's `HC_TERMINAL_ID` (Herdr gives it to every
  process in the terminal) and a `CLAUDE_CODE_SESSION_ID` (`/proc/<pid>/environ`, so Linux only).
  `/clear` and `/resume` move a session onto another conversation without restarting its hub, so
  that variable goes stale: the SessionStart hook `core/bin/cos-session.py` records the new id
  (`<hub dir>/claude-sessions/<terminal>`), the hub moves the label, and `cos restart` reads that
  record first, then the label, then (from inside) its own environment. `--session <id>` gives one
  by hand.
- **No session to read.** A manager that never registered (it stopped at a prompt), a tab that
  holds the shell its agent left, or no tab at all: for the shell, the hook's record for that
  terminal, when that conversation was held in the part's folder; else its last conversation from
  Claude Code's transcripts of the part's folder (`~/.claude/projects/<folder>/`, or
  `$CLAUDE_CONFIG_DIR`): the newest one whose first prompt is the part's first message (its `task`
  or `prompt`). Workers run in the same folder and start with their own briefs, so the first
  prompt tells a manager's conversations from theirs; that is also why `--continue` ("the newest
  conversation here") is never used. None found: it starts afresh and says so. Not for pi (its own
  records) or the manager itself (below).
- **The tab comes back as `cos run` makes it** (same launcher, `--add-dir`, `--settings`, hub
  arguments, the channels warning passed, the initiative manager's tab moved first), plus
  `--resume=<id>`. Its first message tells it to arm its signal watch again and journal the
  restart. A home with no `.claude/settings.json` (no `MANAGER_HOME` for its session) gets only
  "carry on": told to arm "the" watch, a session with no home of its own goes looking for one, and
  can find the live manager's.
- **Up means Claude Code, not a live tab.** A Herdr tab runs the argv as its terminal's process,
  and a shell when it exits: a launcher that exits leaves the shell, and the tab still counts as
  live. So after opening it, cos waits (up to 60 s from the open) until `hc ls` says its terminal's
  `agent` is `claude-code`, and stops waiting sooner when the terminal holds a bare shell at its own
  prompt three polls in a row (`hc get`: the launcher has exited). A Herdr that reports no `agent`
  can't tell, and the live tab is taken as up.
- **Folder trust.** An initiative manager starts with its home as `--add-dir`. Claude Code asks
  before it adds a folder with no trust record ("Adding a new directory: … trust?"), and a trusted
  parent doesn't cover a folder that is a repository of its own (it holds `.git`, even an empty
  one). A tab nobody watches sits at that question. So before it starts an initiative manager, cos
  records the trust Claude Code records for "yes": `projects[<home>].hasTrustDialogAccepted =
  true` in `~/.claude.json` (`$CLAUDE_CONFIG_DIR/.claude.json`), the rest of the file kept, written
  whole and renamed into place (`core/lib/claude_home.py`). Only the home, which the framework made:
  the initiative's own folder is the owner's to trust. `cos trust [--check]` does every home at
  once (the `im-home-trust` migration runs it); `new-initiative-manager.py` does a new one.
- **The window goes away mid-restart.** A Herdr call that fails after the tab was closed (the
  window was killed, say) ends the restart with a `restart_failed` line; run it again once the
  window is back: it finds the conversation itself. A failure while only putting the tab back in
  its place doesn't fail a restart whose agent runs.
- **A launcher that won't resume.** Some launchers refuse `--resume` (they always start a new
  session). `resume = false` on the part says so: cos doesn't try, and starts it afresh with its
  first message (the part's `task` or `prompt`), saying in its output (and so in the restart log)
  that it came back fresh, not on its conversation. Without the key, the resumed tab that runs no
  Claude Code is seen as above; cos says what the tab showed, starts it afresh the same way, and
  says to set the key. Both, because the key costs a minute less and leaves no refused tab, and the
  check is needed anyway (below), so a launcher nobody marked still comes back.
- **A failed restart is loud.** If the fresh start runs no Claude Code either, the part is down: cos
  says so and drops a `restart_failed` line (important) into the manager's signal watch
  (`.signals/inbox/`), with the initiative, the part, why, the tab's last lines and the command
  that starts it again (`cos run <i> manager`). The restart that waited for a session's turn to
  end runs detached, with no one reading its output, so the line is the only way the manager hears.
  The tab is left as it is, to show what went wrong. For the manager, the start again is
  `cos start --manager`, or the manager chip's Start manager.
- **The manager with no tab** is started afresh (`cos start --manager`, below): a restart can't
  resume a conversation whose tab is gone.
- **Restarting yourself.** Run from inside the tab it restarts (`HC_TERMINAL_ID` is one of the
  tab's terminals: the hub's `restart`, `cos restart` in that session's shell, or a pane split into
  the tab), closing the tab would kill the caller mid-call. So cos starts a copy of itself in a
  session of its own (`start_new_session`, output in `$XDG_RUNTIME_DIR/cos-hub/restart/<i>.log`)
  with `--session <its id> --when-idle --detached`, and returns at once, whatever it was given:
  `--when-idle` too, since waiting in the caller ends the same way once the turn is over. The copy
  waits until Herdr has seen the agent not working twice in a row (its turn has ended; at most 5
  minutes, then it restarts anyway, as asked), then restarts it. Checked in Herdr: a process
  started that way outlives the tab it was started from; a plain child does not. `--detached`
  (hidden) marks the copy; whatever is given, cos never closes a tab that holds its own terminal,
  and says so.
- **A watch left behind.** A Claude Code session's background shells run in sessions of their own,
  so its `signals.py --wait` may outlive the closed tab. It would keep the home's lock: the new
  session's watch would exit 3 ("already running") and the old one would print its lines to nobody.
  `signals.py --wait` writes its pid into `.signals/watch.lock`, and `cos restart` ends (SIGTERM)
  the watch still holding that lock once the tab is closed. Only that home's session runs its
  watch, so it can only be the old one. The queue was saved before the watch went to sleep, so
  nothing is lost.
- **Not while it works.** A restart from outside (the manager restarting an initiative manager)
  leaves a working agent alone unless `--force`, as `stop` does; `--when-idle` waits instead.
- **The rules** (the hub's tool description, the news notes, GUIDE section 13): an initiative
  manager restarts itself at a quiet moment (no worker waiting on it, nothing mid-flight),
  journaling first; the manager restarts only after the owner says yes, since its tab is gone for a
  few seconds.

## The hub: `cos` as an MCP server

The owner wants the manager and the initiative managers to talk through one MCP server, as a rule;
the same server starts initiatives and agents (no Bash needed for it), and wakes an agent when
something happened for it.

**What Claude Code offers (checked with Claude Code 2.1):**
- **Channels** (research preview): a stdio MCP server that declares `experimental.claude/channel`
  can send `notifications/claude/channel`, which lands in the session as a `<channel>` message and
  starts a turn when the session is idle. A server of our own needs
  `--dangerously-load-development-channels server:<name>`; it needs a claude.ai login, the org's
  `channelsEnabled`, and `-p` ignores it. A Herdr tab's first message still arrives. Plain MCP
  notifications (`resources/updated`, logging) don't reach the model, so channels are the bridge.
- **The warning.** That option shows a "Loading development channels" prompt at startup, default
  "go on". `herdr.pass_channels_warning` presses Enter on it, and never on the folder-trust prompt or the
  `--add-dir` one ("Adding a new directory"): those it reports.
- **`--opt value` swallows the first message.** `--mcp-config` and the channels option each take a
  list, and Herdr appends a tab's `task` to its argv, so the task would become one more config.
  Every such option is written `--opt=value`, including the `mcp` key of agent parts.
- Claude Code's own cross-session `SendMessage` exists too. Not used: it ties the protocol to one
  vendor's session sockets, and the mailbox files are already the record.

### Every agent, a registry, one queue

Every agent can talk, not only the managers: the manager to anyone; an initiative manager to the
manager and its initiative's agents (ad hoc and ticket agents); a ticket agent to its initiative
manager only. `list_agents` lists the live agents by id (the manager sees all, by initiative; an
initiative manager its own and the manager), and `send` takes that id. The mailbox alone is too
slow (the signal watch can wait an hour), so a message goes straight into the session: by
channel, or typed through Herdr.

A send result reports queuing or terminal handoff. A successful channel write or terminal
paste can advance the transport queue. Recipient receipt remains unconfirmed because the
transport has no acknowledgment that the harness displayed the message or began a turn.

**What it builds on (Claude Code 2.1, Herdr):**
- A stdio server inherits `HC_TERMINAL_ID`: each session's hub knows its own address.
- `initialize` is identical with and without the channels option: a server can't tell whether its
  session listens. The arguments say so (`--channel`).
- Herdr has terminal labels (`hc label`, `hc ls --label`, `hc get`): a registry keyed by address
  that ends with the terminal. `hc send` pastes and presses Enter, waits for a person's draft, and
  refuses a terminal blocked on a dialog unless forced.
- A just-started session shows up in Herdr (its program detected) a few seconds after `cos run`
  returns.

**How it works (core/lib/hub.py; the server in core/bin/cos-mcp.py):**
- **Registry:** each hub labels its terminal (`cos=1`, `cos.role`, `cos.initiative`, `cos.hub=channel|tools`,
  `cos.pid`, `cos.opened_by`) and clears it on exit; `discover` joins the labels with Herdr's
  spaces, so agents without the hub are found by where they run (the `manager` tab of
  `👑 manager`; the `manager` part's tab; any other agent in an initiative's space, or in a space
  of its own in the initiative's folder, is a ticket agent). When two claim the manager, the one
  with the hub wins.
- **Rules** in one function (`may_message`), and `list_agents` is exactly that set.
- **One queue** (`$XDG_RUNTIME_DIR/cos-hub/mail/<id>/`, one JSON file a message). A receiver
  whose hub listens (label, and its pid alive) gets a channel push from its own hub; anyone else
  is typed into by whichever hub claims the message first (an atomic rename); a blocked receiver
  is retried every 15 s, in order; a claim of a hub that died goes back; a receiver that ended is
  reported to the sender. Mailbox entries written by hand go through the same queue, once (a
  ledger; on first sight of a home its existing entries count as handled).
- **A message wakes once.** The hub records each mailbox entry it put into a session (the ledger,
  `delivered:<path>`), and `instance.unseen`, which both mailbox sources read through, skips
  those. An entry the hub couldn't deliver (its receiver not running) still raises its line.
- **Only mailbox kinds are filed.** Between the manager and an initiative manager, `task` and
  `ticket` (down) and `report`, `escalation` and `decision` (up) go into the mailbox too; any
  other kind (a question, an FYI) is only delivered, and can't reach a session that isn't running.
- **Start on send:** a task for an initiative manager that isn't running is filed, its `manager`
  part started, and the message handed to the new session.
- **Initiatives without an initiative.toml** are known by their initiative manager's home: their
  space is their name, and an initiative manager's hub registers its initiative
  (`cos.initiative`). `cos status` lists only initiatives with an `initiative.toml`.
- **Agents opened through the hub** carry it (`--agent --opened-by <id>`), and `cos` passes the
  channels warning for any tab whose argv loads the channel. `send` types into an agent,
  `list_agents` lists them; `read_agent` and `close_agent` take an id, and `close_agent` closes the
  tab by its Herdr id: space and tab names repeat (`conflict-pr-12` in two initiatives).
- **From a shell:** `cos-mcp.py send <id> <text> [--kind --title]` and `cos-mcp.py agents`, for a
  ticket agent a project's loop started without the hub; every typed message says how to answer.
  `cos-mcp.py feedback <text>` files feedback when a session's hub tools fail (GUIDE section 19).
- **An initiative's own launcher** can start its initiative manager with the hub: add the
  arguments `python3 core/lib/hub.py args <home>` prints, and run `hub.py confirm <terminal>` on
  its tab.
- **The header line.** "server:cos · no MCP server configured with that name" shows for any channel
  server given with `--mcp-config` (inline, as a file, before or after the option). The channel
  works, so it is documented, not worked around.

### Which initiative a space is

A ticket run may have a space of its own, named after its ticket and opened on its git worktree,
which the window's Initiatives list nests under the initiative's own space. Its name then says nothing about its
initiative, and an agent a loop started carries no `cos.initiative` label, so `discover` places
the space by where it is (`hub.Folders`):

1. **The space's name**, when it is an initiative's `space` (or, without an initiative.toml, its
   name). Cheapest, and right for every initiative's own space. Only this rule finds an initiative
   manager by its tab.
2. **The space's folder:** its first live terminal's working folder (`cwd` in `hc ls --json`),
   then the folder the space was opened in (`folder` in `herdr-app ls`). The first that places it
   wins. The `👑 manager` space is never placed this way.
3. That folder is the initiative's when it is under the initiative's `folder` or one of its
   `repos` (realpaths); when it is a git checkout whose common dir (`git rev-parse
   --git-common-dir`) is under one of them (a worktree anywhere, of a repository in the folder, or
   in a subfolder of it); or whose common dir is the common dir of the checkout the initiative's
   folder is (that folder being the top of a checkout, possibly a linked worktree itself). When
   folders overlap, the deepest wins.

`cos spaces` places every space the same way (`hub.space_owners`), with an agent's
`cos.initiative` label in it before its folder, and says whether it is the initiative's own: the
window's Initiatives list nests the others under it (attention.md, "The sidebar").

An agent placed by folder is a ticket agent of that initiative (or what its labels say), never its
initiative manager. Git runs at most once per folder in one `discover`, with a 5 s timeout and no
`GIT_*` variables; a failure is no match, so the agent is "other", as before.

Why the common dir: a worktree in `~/.herdr/worktrees/<repo>/<branch>` is nowhere near the
initiative's folder, but its common dir is the repository's `.git`. Why the top-of-checkout
condition: an initiative whose folder is a subfolder of a larger repository (its notes folder in
the manager's own repository, say) would otherwise claim every worktree of that repository.

**Trade-offs kept:**
1. **Ticket agents get the tools only if their loop's launcher adds the two arguments.** Until
   then they use the shell command; the launchers aren't in this repo.
2. **A hub in a session that ignores channels** (an org without `channelsEnabled`) still says it
   listens, and its messages are pushed into nothing. Accepted: it is the owner's own setup; the
   alternative is to type into every session and give up the channel.


### Changing a registered Codex manager’s model

The portfolio manager can call `set_codex_model` with an initiative, an exact
model ID and an explicit reasoning effort. This requires an existing Codex
app-server connection for the target. In the private installation, set the
initiative’s entry in `[codex_control]` to the absolute path of its private
Unix socket. COS checks the registered target and Codex’s model catalog, waits
for the thread to be idle and reads back the effective settings. The change
applies to subsequent turns in the same conversation.

Call the tool with the initiative alone to check the latest request. A
pending request lives in the current portfolio MCP process and expires if
that process exits. An unconfirmed result requires inspecting Codex before
retrying. A standalone Codex TUI can use its native `/model` command directly.
