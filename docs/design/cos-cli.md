# Design: `cos`, one verb to start and stop an initiative

Status: built in this PR (draft for markup) · 2026-11-30

## Why

Every initiative starts differently today: `aerton --local --gui --no-apps`, `connectai --local
--no-loop`, `claude-cai`, `claude-ms --pm`, `claude-inv-pm`, `claude-stratagent --pm`. The settings
are spread over the fork's `bin/projects.toml`, each `initiatives/<i>/manager.toml`, the launchers
and the charters. The manager has to remember each one, and gets it wrong (11-30: Aerton started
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

- **Words** after the name are part names or profile names, mixed freely: `cos run aerton`,
  `cos run aerton agent`, `cos run aerton services agent`, `cos run aerton full`. No `--profile`.
- **`run` is idempotent.** It starts only what isn't running and says so for the rest. A part's
  `needs` start first, also only if they aren't running (`cos run aerton agent` brings the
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
folder   = "~/Documents/personal/aerton"   # the initiative's own folder; default: this folder
space    = "aerton"                        # its Herdr space; default: the initiative's name
launcher = "claude-aerton --local --new"   # how its agents start; parts may override

# A command part that manages itself: cos runs it and waits, `up` says whether it runs.
[parts.services]
run  = "aerton --local --gui --no-apps --no-attach"
up   = "ss -ltnH 'sport = :8733' | grep -q ."     # exit 0 = running
stop = "aerton stop"
wait = 180                                        # seconds `up` may take after `run`; default 60

# A command part without `up`: it runs in a tab of its own, and the tab is the process.
[parts.worker]
run = "npm run worker"

# An agent part: a tab with an agent, started through the launcher.
[parts.agent]
tab   = "agents"                 # default: the part's name
needs = ["services"]

[parts.manager]                  # the one fixed name: the initiative manager, always tab 1
launcher = "claude-aerton --pm"
mcp      = ["plane"]

[parts.marketing]
prompt = "agents/marketing.md"   # first message: "Read <its absolute path> and follow it."
env    = { BRAND = "acme" }

[parts.apps]                     # aerton's apps exist only in a stack started with them
run  = "aerton --local --gui --no-attach"
up   = "ss -ltnH 'sport = :5174' | grep -q ."
stop = "aerton stop"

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
 space "aerton"  (top-level `space`, default the initiative's name)
 ├ tab 1  manager      the `manager` part, moved to position 1 when cos opens it
 ├ tab    agents       an agent part (`tab = "agents"`)
 ├ tab    worker       a command part without `up`
 └ tab    aerton-33    not a part: a worker the manager opened. cos lists it, never touches it
 services              a command part with `up`: the stack CLI builds its own tabs
```

- **The space** is found by name in `herdr-app ls`. When a part needs a tab and there is no space,
  cos makes it with `space.new` (that tab first); otherwise `tab.new` in it, with `focus: false`,
  so the window doesn't jump. A stack CLI that builds its own space (aerton does) makes it first.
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
| The initiatives' launchers (`claude-ms --pm`, `claude-aerton`, …) | Stay, and are what `launcher` names. cos adds only `--mcp-config` (for `mcp`) and the first message. |
| The initiatives' stack CLIs (`aerton`, `connectai`, …) | Stay; a command part calls them, never replaces them. Their `--status`/`--brief`/`--tell` stay theirs. |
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

1. **Aerton (this PR, pilot):** `initiatives/aerton/initiative.toml` in the fork, written here,
   committed by the manager. `default` = lite stack + agent, `full` = with apps.
2. **Stratagent:** no stack, one manager part (`claude-stratagent --pm`). The simplest after Aerton.
3. **Modal Sports:** a stack and a manager part (`claude-ms --pm`).
4. **Invoyce**, then **Kestrel/Greco**, then **ConnectAI** last (the loop and the most parts).
Each is its own small PR in the fork: the file, `cos check`, one `cos run` with Attila watching, the
charter line changed.

## Out of scope for this PR

- Migrating any initiative but Aerton; changing `projects.toml`, the launchers or any stack CLI.
- `open-agent`, the `install` skill and `new-initiative-manager.py` using `cos` (next PRs).
- Remote machines (`machine` in Herdr), restarts, logs: the stack CLIs keep those.

## Open questions (default in bold)

1. **Apps on a running lite stack.** `aerton --no-apps` applies only when the stack starts, so
   `cos run aerton full` on a running lite stack can't add the apps; cos says so and exits 1.
   **Default: leave it, and later give the stack CLIs an `--apps` that adds them to a running
   stack**; the other way is a `restart` verb.
2. **`cos stop <i>` with no words** stops the default profile. **Default: yes**; the alternative,
   every running part, closes more than was asked.
3. **`cos new` opens the space** (one `term` tab in the folder), as the brief says. **Default: yes.**
4. **`up` checks are port probes for now** (`ss … :8733` in the Aerton pilot). **Default: every
   stack CLI gets an `--up [part]` that exits 0/1**, and the pilot switches to it.
