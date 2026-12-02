# Design: `cos`, one verb to start and stop an initiative

Status: built in this PR (draft for markup) · 2026-11-30

## Why

Every initiative starts differently today: `shop --local --gui --no-apps`, `backoffice --local
--no-loop`, `claude-backoffice`, `claude-acme --pm`, `claude-billing-pm`, `claude-blog --pm`. The settings
are spread over the fork's `bin/projects.toml`, each `initiatives/<i>/manager.toml`, the launchers
and the charters. The manager has to remember each one, and gets it wrong (once: an initiative started
with the full app instead of lite). `cos` is the same words for every initiative, and one file per
initiative says what those words mean there.

## Commands

```
cos run <i> [word…]     start the parts the words name; no words = the default profile
cos stop <i> [word…]    stop them, in reverse order; no words = the default profile
cos status [<i>]        what runs: every initiative, one line each, or one initiative part by part
cos new <i> [--folder F] scaffold initiatives/<i>/ (charter, state, initiative.toml) and its space
cos check [<i>]         validate initiative.toml (every initiative when no name)
```

- **Words** after the name are part names or profile names, mixed freely: `cos run shop`,
  `cos run shop agent`, `cos run shop services agent`, `cos run shop full`. No `--profile`.
- **`run` is idempotent.** It starts only what isn't running and says so for the rest. A part's
  `needs` start first, also only if they aren't running (`cos run shop agent` brings the
  services up when they're down). If a part fails to start, the parts that need it are skipped
  and `run` exits 1.
- **`stop` touches only what the words name**: never a part's `needs`, never a tab no part names,
  never the space itself. An agent tab whose agent is working is left alone unless `--force`.
- **`status` reads, never changes anything.** Exit 0 always; `check` is the one that fails.
- **No `cos add …` grammar.** The manager edits `initiative.toml` directly; `new` scaffolds it and
  `check` validates it.

## `initiatives/<i>/initiative.toml`

It lives in the initiative's notes folder, next to `charter.md` and `state.md`, so it is in the
fork's git and the initiative's folder sees it as `.manager/initiative.toml`.

```toml
folder   = "~/code/shop"                 # the initiative's own folder; default: this folder
space    = "shop"                        # its Herdr space; default: the initiative's name
launcher = "claude-shop --local --new"   # how its agents start; parts may override

# A command part that manages itself: cos runs it and waits, `up` says whether it runs.
[parts.services]
run  = "shop --local --gui --no-apps --no-attach"
up   = "ss -ltnH 'sport = :8080' | grep -q ."     # exit 0 = running
stop = "shop stop"
wait = 180                                        # seconds `up` may take after `run`; default 60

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

[mcp.plane]                      # servers an agent part names in `mcp`, as in .mcp.json
command = "plane-mcp"
args    = ["--workspace", "x"]
```

**Parts.** A part is either a command part (`run`) or an agent part (no `run`). Keys:

| Key | Command part | Agent part |
|---|---|---|
| `run` | the command (a shell line, run in `folder`) | — |
| `up` | a shell check, exit 0 = running. With it, cos runs `run` in the foreground and then waits up to `wait` s for `up`. Without it, `run` goes in a tab named after the part, and the tab's terminal being live is "running" | — |
| `stop` | the command that stops it (with `up`); without `up`, stop closes the tab | — |
| `wait` | seconds `up` may take to pass after `run` (default 60) | — |
| `launcher` | — | the command that starts the agent (default: the top-level `launcher`). Required one way or the other: cos never starts a bare `claude` |
| `prompt` | — | a file (relative to this folder), sent as the first message "Read `<path>` and follow it." |
| `task` | — | a literal first message instead of `prompt` |
| `mcp` | — | MCP server names, each defined in `[mcp.<name>]` here or in the folder's `.mcp.json`; the `[mcp]` ones are passed as `--mcp-config` |
| `tab` | tab name (without `up`) | tab name (default: the part's name) |
| `folder` | where it runs (default: the top-level `folder`) | where the agent starts |
| `env` | extra environment (merged over the top-level `env`) | same, set with `env K=V` before the launcher |
| `needs` | parts to have running first | same |

A plain string is a command part: `worker = "npm run worker"` is `{ run = "npm run worker" }`.
`manager` must be an agent part, and needs `initiatives/<i>/manager.toml` to say
`kind = "initiative"` (an initiative manager exists, section 12 of the guide).

**Profiles** are named lists of parts. A profile may not share a name with a part. `default` is
what `run` and `stop` use with no words; an initiative with no `default` needs words.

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

- **The space** is found by name in `herdr-app ls`. When a part needs a tab and there is no space,
  cos makes it with `space.new` (that tab first); otherwise `tab.new` in it, with `focus: false`,
  so the window doesn't jump. A stack CLI that builds its own space (shop does) makes it first.
- **Running** means: for a tab part, a tab of that name in the space with a live terminal (`hc ls
  --json`); for a command part with `up`, its `up` exits 0 within 10 s.
- **Stop** closes the part's tab (`tab.close`, confirmed) or runs its `stop`. Nothing else. cos
  never closes a space, but Herdr does when its last tab goes.
- A tab whose program ended is closed and opened again by `run` (it is the part's, by name).
- Every `herdr-app` and `hc` call runs without the caller's Claude Code and Herdr markers, as
  `bin/manager` does, so an agent cos opens never thinks it is nested.

## How it fits what exists

| What exists | With `cos` |
|---|---|
| `bin/manager` | Unchanged as the entry point. Its first run also links `~/.local/bin/cos` to `core/bin/cos.py` (never over another command of that name), as it links itself. |
| `core/launchers` | Unrelated: those are the Manager.app / desktop entries that open the 👑 space. |
| The initiatives' launchers (`claude-acme --pm`, `claude-shop`, …) | Stay, and are what `launcher` names. cos adds only `--mcp-config` (for `mcp`) and the first message. |
| The initiatives' stack CLIs (`shop`, `backoffice`, …) | Stay; a command part calls them, never replaces them. Their `--status`/`--brief`/`--tell` stay theirs. |
| `core/bin/new-initiative-manager.py` | Unchanged in this PR. It prints the manager's start command; next, it writes the `manager` part into `initiative.toml` instead. |
| The fork's `bin/projects.toml` | `workspace` → `space`, `cli` → the command parts. Merge policy, repos, `loop_tab`, `factory`, Plane ids stay there (the signal watch and `manager merge` read them). |
| `initiatives/<i>/manager.toml` | Stays: the initiative manager's scope and secrets. cos only reads `[instance] kind`. |
| Charters | "How an agent starts here" becomes "`cos run <i>`"; the launcher detail moves to `initiative.toml`. |
| The `open-agent` skill | Unchanged in this PR. Workers for one task still get a `tab.new` with a brief; `cos` is for the standing parts. |

**Code:** `core/bin/cos.py` (the CLI), `core/lib/initiative.py` (read and validate
`initiative.toml`), `core/lib/toml_lite.py` (the TOML subset it uses: tables, arrays, inline
tables; Python 3.9 has no `tomllib`), `core/lib/herdr.py` (the Herdr calls), tests in `core/tests`.
The template `core/templates/initiative.toml` is what `cos new` writes.

## Migration

1. **Shop (this PR, pilot):** `initiatives/shop/initiative.toml` in the fork, written here,
   committed by the manager. `default` = lite stack + agent, `full` = with apps.
2. **Initiatives with no stack:** one manager part each (`claude-blog --pm`). The simplest after Shop.
3. **Initiatives with a stack and a manager part** (`claude-acme --pm`).
4. **The one with a loop and the most parts** (`backoffice`) last.
Each is its own small PR in the fork: the file, `cos check`, one `cos run` with Attila watching, the
charter line changed.

## Out of scope for this PR

- Migrating any initiative but Shop; changing `projects.toml`, the launchers or any stack CLI.
- `open-agent`, the `install` skill and `new-initiative-manager.py` using `cos` (next PRs).
- Remote machines (`machine` in Herdr), restarts, logs: the stack CLIs keep those.

## Open questions (default in bold)

1. **Apps on a running lite stack.** `shop --no-apps` applies only when the stack starts, so
   `cos run shop full` on a running lite stack can't add the apps; cos says so and exits 1.
   **Default: leave it, and later give the stack CLIs an `--apps` that adds them to a running
   stack**; the other way is a `restart` verb.
2. **`cos stop <i>` with no words** stops the default profile. **Default: yes**; the alternative,
   every running part, closes more than was asked.
3. **`cos new` opens the space** (one `term` tab in the folder), as the brief says. **Default: yes.**
4. **`up` checks are port probes for now** (`ss … :8080` in the Shop pilot). **Default: every
   stack CLI gets an `--up [part]` that exits 0/1**, and the pilot switches to it.

## The hub: `cos` as an MCP server (added 2026-12-02)

Attila, 12-02: the manager and the initiative managers should talk through one MCP server, as a
rule; the same server should start initiatives and agents (no Bash needed for it), and it should
wake an agent when something happened.

**What Claude Code offers (checked 12-02, Claude Code 2.1.334):**
- **Channels** (research preview): a stdio MCP server that declares `experimental.claude/channel`
  can send `notifications/claude/channel`, which lands in the session as a `<channel>` message and
  starts a turn when the session is idle. A server of our own needs
  `--dangerously-load-development-channels server:<name>`; it needs a claude.ai login, the org's
  `channelsEnabled`, and `-p` ignores it. Tried live: an idle session answered a push, and a Herdr
  tab's first message still arrived. This is the bridge: plain MCP notifications
  (`resources/updated`, logging) don't reach the model.
- **The warning.** That option shows a "Loading development channels" prompt at startup, default
  "go on". `herdr.pass_channels_warning` presses Enter on it, and never on the folder-trust prompt.
- **`--opt value` swallows the first message.** `--mcp-config` and the channels option each take a
  list, and Herdr appends a tab's `task` to its argv, so the task became one more config (found
  live). Every such option is now written `--opt=value`; this also fixes the `mcp` key of agent
  parts, which had the same bug.
- Claude Code's own cross-session `SendMessage` exists too. Not used: it ties the protocol to one
  vendor's session sockets, and the mailbox files are already the record.

**Built, first pass:** the server and its tools, the two arguments, `instance.write_entry`, and
pushes from the mailbox files between the manager and the initiative managers.

### Every agent, a registry, one queue (12-02, second pass)

Attila, 12-02: every agent should be able to talk, not only the managers: the manager to anyone;
an initiative manager to the manager and its initiative's agents (ad hoc and ticket agents); a
ticket agent to its initiative manager only. `list_agents` lists the live agents by id (the
manager sees all, by initiative; an initiative manager its own and the manager), and `send` takes
that id. The mailbox alone was too slow (the signal watch can wait an hour), so a message goes
straight into the session: by channel, or typed through Herdr. "Make it solid: a registry that
registers the agent's address, and we list and talk through it." Pi agents may come later; Claude
Code first.

**What we found (live, Claude Code 2.1.334, Herdr):**
- A stdio server inherits `HC_TERMINAL_ID`: each session's hub knows its own address.
- `initialize` is identical with and without the channels option: a server can't tell whether its
  session listens. The arguments now say so (`--channel`).
- Herdr has terminal labels (`hc label`, `hc ls --label`, `hc get`): a registry keyed by address
  that ends with the terminal. `hc send` pastes and presses Enter, waits for a person's draft, and
  refuses a terminal blocked on a dialog unless forced.
- A just-started session shows up in Herdr (its program detected) a few seconds after `cos run`
  returns.

**Built (core/lib/hub.py; the server in core/bin/cos-mcp.py):**
- **Registry:** each hub labels its terminal (`cos=1`, `cos.role`, `cos.hub=channel|tools`,
  `cos.pid`, `cos.opened_by`) and clears it on exit; `discover` joins the labels with Herdr's
  spaces, so agents without the hub are found by where they run (the `manager` tab of
  `👑 manager`; the `manager` part's tab; any other agent in an initiative's space is a ticket
  agent). When two claim the manager, the one with the hub wins.
- **Rules** in one function (`may_message`), and `list_agents` is exactly that set.
- **One queue** (`$XDG_RUNTIME_DIR/cos-hub/mail/<id>/`, one JSON file a message). A receiver
  whose hub listens (label, and its pid alive) gets a channel push from its own hub; anyone else
  is typed into by whichever hub claims the message first (an atomic rename); a blocked receiver
  is retried every 15 s, in order; a claim of a hub that died goes back; a receiver that ended is
  reported to the sender. Mailbox entries written by hand go through the same queue, once (a
  ledger; on first sight of a home its existing entries count as handled).
- **Start on send:** a task for an initiative manager that isn't running is filed, its `manager`
  part started, and the message handed to the new session.
- **Agents opened through the hub** carry it (`--agent --opened-by <id>`), and `cos` passes the
  channels warning for any tab whose argv loads the channel. `tell_agent` and `agents` are gone:
  `send` types into an agent, `list_agents` lists them; `read_agent` and `close_agent` take an id.
- **From a shell:** `cos-mcp.py send <id> <text> [--kind --title]` and `cos-mcp.py agents`, for a
  ticket agent a project's loop started without the hub; every typed message says how to answer.

Tried live with five real sessions: a task to the initiative manager and its report back (both
channel); the manager typing into a ticket agent; the ticket agent answering its initiative
manager from the shell, and refused when it tried the manager; an agent opened by the manager
reporting to it; a task to a stopped initiative manager starting it and reaching it.

**Later the same day (fix/hub-initiative-homes):**
- **Initiatives without an initiative.toml** (most of them, before they move to cos) are known by
  their initiative manager's home: their space is their name, and an initiative manager's hub
  registers its initiative (`cos.initiative`). Before this, `send <initiative>` found none of them.
- **A message wakes once.** The hub records each mailbox entry it put into a session (the ledger,
  `delivered:<path>`), and `instance.unseen`, which both mailbox sources read through, skips
  those. An entry the hub couldn't deliver (its receiver not running) still raises its line.
- The projects' launchers start their initiative managers with the hub (their `--pm` mode adds
  `hub.py args` and runs `hub.py confirm` beside them); those changes live in each project's repo.

**From the manager's first live test (12-02):** a question or an FYI to an initiative manager
had to become an inbox task; now only a mailbox kind is filed, any other kind is only delivered
(and can't reach a session that isn't running). The header's "server:cos · no MCP server
configured" line shows for any channel server given with `--mcp-config` (tried inline, as a file,
and before the option); the channel works, so it is documented, not worked around. `cos status`
lists only initiatives with an `initiative.toml`: writing one for each initiative is a proposal
to the owner, not a fix here.

**Open questions (default in bold):**
1. **Ticket agents get the tools only if their loop's launcher adds the two arguments.**
   **Default: the shell command** until a loop wants them; the launchers aren't in this repo.
2. **A hub in a session that ignores channels** (an org without `channelsEnabled`) still says it
   listens, and its messages are pushed into nothing. **Default: accept** (it is the owner's own
   setup); the alternative is to type into every session and give up the channel.
