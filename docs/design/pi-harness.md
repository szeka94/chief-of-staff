# Design: a second harness, pi, beside Claude Code

A design statement: what running chief-of-staff's agents on the pi coding agent means, what is
decided, and why. It is written before the code. Whoever builds a part of it reads the part's
section here first, and looks things up here instead of guessing. Where the code turns out to
disagree with this file, stop and say so; don't quietly pick one.

## Status

P0–P7 built. The demo exercises pi permission review with scripted stand-ins. Trials with a live
pi worker and initiative manager wait for the owner; the OS sandbox is not built. See
[Build order](#build-order) for what each phase leaves alone and how it is checked.

## Why

Every agent in a manager's setup is a Claude Code session: the manager, each initiative manager,
and every agent they open. One owner's day of that is thousands of model calls, nearly all of them
long cached contexts read again and again, and nearly all of it in initiative managers and the
agents they open, not in the manager.

The [pi coding agent](https://pi.dev) is a second harness that can run the same agents on any
model provider. This design lets the initiative managers and their agents run on pi while the
manager stays on Claude Code, so an owner can move most of the load to cheaper models and keep the
one agent that needs the most judgement and the widest access where it is.

Three things the owner asked for shape everything below:

1. **It is a manager change, not a project change.** One setting moves every initiative. No
   initiative gets a second launcher, a second MCP config or a second set of skills.
2. **pi agents are restricted, and the manager is in control.** A pi agent can do only what its
   policy allows. When it needs more, it asks; the request climbs from the agent to its initiative
   manager to the manager, and reaches the owner only when it must, in plain words.
3. **pi agents must still work by themselves.** Restriction that stalls work is a failure of the
   design. A request never blocks the agent, the same request is never needed twice, and the
   starting policy comes from what each initiative's agents actually did before.

## What is decided

| Decision | Choice |
|---|---|
| Who runs on what | The manager: always Claude Code (cos refuses anything else). Initiative managers and agents: `claude` or `pi`, by setting. |
| Where the setting lives | `manager.toml` `[harness]`, per role. An initiative or a part may override. Default everywhere: `claude`. |
| How an initiative's launcher reaches pi | Unchanged launchers. cos puts a `claude` stand-in first on `PATH` for a pi session; the launcher's final `exec claude …` runs it, and it translates the arguments and starts pi. |
| The hub on pi | The same `core/bin/cos-mcp.py` over stdio, through pi-mcp-adapter, started with the session and kept alive (not lazily). |
| Messages into a pi session | A small pi extension (`cos-bridge`) turns the hub's channel push into a message that starts a turn. |
| The signal watch | Runs inside the hub and arrives as a pushed message, behind `COS_HUB_SIGNALS=1`. Off by default for Claude sessions; always on for pi, which has no other way. |
| Permissions on pi | Deny by default, with an allowlist seeded from history. A pi extension (`cos-gate`) asks one script, `core/bin/policy.py`, before every tool call. |
| Asking for more | A hub tool, `request_permission`. It goes to an agent, never straight to the owner: agent → initiative manager → manager → owner. |
| What the owner sees | An Attention item in plain words with two or three buttons. Never a raw command to read. |
| The OS sandbox | Not in the first version. Opt-in per initiative afterwards ([The box](#the-box-an-os-sandbox-later-and-opt-in)). |
| Models | Any `provider/model` pi can reach, set per role in `manager.toml` `[pi]`: one heavy, one middle, one light. |
| Upstream | Every part is off until switched on. A fork that never sets `harness = "pi"` or `COS_HUB_SIGNALS` runs exactly as before. |

## Words

- **Harness**: the program an agent runs in: Claude Code (`claude`) or the pi coding agent (`pi`).
  Not the Raspberry Pi.
- **Roles**, as the hub names them (`core/lib/hub.py`): `manager`, `initiative-manager`, `agent`
  (opened through the hub), `ticket-agent`, `other`. In this file "agent" means `agent` and
  `ticket-agent` unless it says otherwise.
- **The stand-in**: the `claude` script cos puts on `PATH` for a pi session.
- **The bridge**, **the gate**: the two pi extensions in `core/pi/`.
- **Policy**: the allow, ask and deny rules for one initiative's pi agents.
- **Reviewer**: the agent a permission request is waiting on.

## Choosing the harness

`manager.toml` (read with `flat_toml`, so plain sections and flat keys only):

```toml
[harness]
# Which program runs each kind of agent: "claude" (Claude Code) or "pi" (the pi coding agent).
# The manager itself is always Claude Code.
initiative_manager = "claude"
agent = "claude"

[pi]
# Models for pi sessions: provider/model, with an optional :thinking level.
model_initiative_manager = ""    # e.g. "openrouter/openai/gpt-6.2-sol:medium"
model_agent = ""                 # e.g. "openrouter/openai/gpt-6.1-terra:medium"
model_light = ""                 # e.g. "openrouter/openai/gpt-6-luna:low"; for small jobs
# Where pi-mcp-adapter is; "" = found in pi's own agent directory.
adapter = ""
# Also load the owner's own skills (~/.claude/skills), as Claude Code does.
user_skills = true
```

`initiative.toml` may override, at the top (the whole initiative) or on one part:

```toml
harness = "claude"                    # this initiative stays on Claude Code
[parts.manager]
harness = "pi"                        # except its initiative manager
model = "openrouter/openai/gpt-6.2-sol:high"
```

- **Order:** the part, then the initiative, then `manager.toml` for the role, then `claude`.
- **`cos check`** refuses a value that isn't `claude` or `pi`, a `harness = "pi"` with no model
  for that role, and a missing `pi` or adapter. It says what to do in each case.
- **`open_agent`** (the hub tool) takes an optional `harness`. An initiative manager on pi uses it
  to open one agent on Claude Code for a task that needs something pi lacks (the browser, a
  claude.ai connector). Without it the agent gets the setting.
- **Going back** is the same setting: set `claude`, then `cos restart`. Nothing is converted, so
  nothing needs converting back. A conversation does not move between harnesses: the restarted
  agent starts fresh and reads its records, as after any new session.

One function decides, `harness.resolve(instance, initiative, part_or_role)` in a new
`core/lib/harness.py`. Nothing else reads these keys.

## Starting a pi session

### Why a stand-in and not a launcher per initiative

An initiative's launcher (`claude-shop --local`) is the owner's own script. It picks the
environment, starts what the stack needs, chooses an MCP config, and ends in `exec claude …`. A
`pi-shop` beside each one would be a project change per initiative, and two launchers that drift.

Every such launcher ends by running the program named `claude`. So for a pi session cos changes
which program that name finds:

```
cos                       builds the same argv as today: [env…] launcher… + the hub's arguments
 └ core/bin/cos-harness.py --harness pi --role agent --initiative shop -- claude-shop --local …
     sets COS_HARNESS, COS_ROLE, COS_INITIATIVE; puts core/harness/pi/bin first on PATH; execs the rest
     └ claude-shop --local …            the owner's launcher, untouched
         └ exec claude --mcp-config … --add-dir …     finds core/harness/pi/bin/claude: the stand-in
             └ exec pi …                 translated
```

- `harness.wrap(argv, …)` adds the first line. It is called in the three places that build an
  agent's argv: `core/bin/cos.py` (`argv`, used by `run`, `restart` and `start_tab`),
  `core/bin/cos-mcp.py` (`open_agent`), and `core/lib/attention.py` (Discuss and `resume`). For
  `claude` it returns the argv unchanged.
- The wrapper uses the tab's own `PATH`, not cos's, so it works wherever Herdr starts the tab.
- A launcher that is plain `claude` reaches the stand-in directly. A launcher that never runs
  `claude` is left alone: the wrapper only set three variables.
- A tab someone opens by hand with `herdr-app do tab.new` and a bare launcher is a Claude Code
  session, as today. The `open-agent` skill says to use `open_agent`, which goes through the
  wrapper.

### What the stand-in does

`core/harness/pi/bin/claude` is a Python script (stdlib only). It reads Claude Code's arguments and
starts pi with the equivalent:

| Claude Code argument | What the stand-in does |
|---|---|
| `--mcp-config <file or inline JSON>` (any number) | Merges them into one file under the hub's runtime folder (`<hub dir>/harness/<terminal>.mcp.json`) and passes `--mcp-config <that file>`: the adapter takes a path, never inline JSON. The `cos` server gets `"lifecycle": "keep-alive"` and `"directTools": true`. Other servers are left as written. |
| `--settings <file>` | Reads it: exports its `env`; its `agent` name is resolved like `--agent`. Permissions in it are not used (the policy decides). |
| `--agent <name>` | Finds `.claude/agents/<name>.md` (beside the settings file, in an `--add-dir`, or in the folder), strips the frontmatter into a runtime copy, and passes `--append-system-prompt <copy>`. |
| `--add-dir <dir>` | Passes `--skill <dir>/.claude/skills` when it exists. Keeps `<dir>` in pi's argv (as `--skill`'s path), because the watchdog finds an initiative manager by its home in the program's arguments. |
| `--resume <id>`, `--resume=<id>`, `--session-id <id>` | `--session-id <id>`: pi opens that conversation, or creates it. |
| `--continue` | `--continue`. |
| no session argument | `--session-id <a new uuid>`. |
| `--append-system-prompt <text>` | The same. |
| `-p`, `--print`, a prompt | The same. |
| `--model <claude model>` | Dropped: the model comes from `[pi]` or the part. |
| `--permission-mode`, `--tools`, `--allowedTools`, `--disallowedTools` | Dropped: the policy decides. |
| `--chrome`, `--dangerously-load-development-channels…`, `--teleport`, `--from-pr`, `--fork-session` | Dropped, with one line on stderr naming each. |
| anything else | **Refused:** exit 2, naming the argument. A guess here would start an agent that is wrong in a way nobody sees. |

It refuses to start a worker in another folder than the one the tab was opened in. A worker's "own folder"
rules follow the folder it starts in, so a launcher that moves to the workspace root would open all of it.
The wrapper passes the folder on (`COS_START_FOLDER`), the stand-in compares, and the opener gets both
folders; the first message never reaches a model. An initiative manager's rules don't follow its start
folder, so it isn't held to this. A launcher that clears the environment drops the variable and with it
the check.

It always adds:

- `--no-extensions -e <adapter> -e <core>/core/pi/cos-bridge.ts -e <core>/core/pi/cos-gate.ts`: the
  owner's other pi packages (subagents, web access, workflows) don't load. An extension outside the
  gate would be a way around it. With the debug trace on, `-e <core>/core/pi/cos-trace.ts` too.
- `--skill <folder>/.claude/skills` when the folder has one (pi does not look in `.claude/skills`
  itself), and `--skill ~/.claude/skills` when `user_skills` is on.
- `--model` from the part, else from `[pi]` for the role.
- `--approve`: the owner trusted the folder when they made it an initiative.
- The owner's global instructions: pi reads `CLAUDE.md` and `AGENTS.md` in the folder and its
  parents by itself, but not `~/.claude/CLAUDE.md`. The stand-in writes that file with its `@`
  imports expanded into a runtime copy and appends it.
- For an initiative manager: `COS_HUB_SIGNALS=1`, so its signal watch runs in the hub.
- `COS_COMPACT_MESSAGE`: the sentence the bridge sends after a compaction, by role (for an
  initiative manager: load the `initiative-manager` skill and follow its part on compaction).

It writes what it received, what it ran and what it dropped to `<hub dir>/harness/<terminal>.json`,
so "why did this agent start like that" has an answer. With `COS_HARNESS_PROBE=1` it prints that
JSON and exits without starting pi: the unit tests use this, and no test starts a real session.

### What cos changes

- `core/bin/cos.py` waits for the terminal's agent to be the one the harness gives: `claude-code`
  or `pi` (Herdr reports both by itself). Today it waits for the literal `claude-code`
  (`CLAUDE`, `start_claude`). The watchdog (`core/sources/initiative_watchdog.py`) makes the same
  check and accepts both.
- `bin/manager` does not change what it looks for. Its `running_manager` finds the manager's own
  terminal, and the manager is always Claude Code: a pi terminal in the manager's home is not the
  manager, and `manager` starts Claude Code beside it. It takes the name from `core/lib/harness.py`
  so the literal lives in one place.
- The step that presses Enter on Claude Code's channel warning is skipped for pi, which shows none.
- **The session id.** Claude Code gives its MCP servers `CLAUDE_CODE_SESSION_ID`; pi gives them
  nothing. The bridge knows pi's session id at every `session_start` (also after `/new` or
  `/resume` inside pi) and writes it to `<hub dir>/sessions/<terminal>`. The hub registers
  `CLAUDE_CODE_SESSION_ID` when it has one, else that file, and refreshes the `cos.session` label
  when the file changes. `cos.py` `session_of` reads the same two places. `cos restart` then works
  as it does now: the same arguments plus `--resume=<id>`, which the stand-in turns into
  `--session-id`.

## The hub in a pi session

The hub needs no second implementation. pi-mcp-adapter starts `cos-mcp.py` as a stdio child of the
session, exactly as Claude Code does, and the child inherits the terminal's environment
(`HC_TERMINAL_ID` among it), so identity, the registry and the spool work unchanged.

- **`keep-alive`, not lazy.** The adapter's default starts a server at its first tool call and
  stops it after ten idle minutes. An agent whose hub isn't running is not registered and can't be
  reached. With `keep-alive` the hub starts with the session and stays. If it dies, the adapter
  starts it again within about thirty seconds; messages sent meanwhile wait in the spool.
- **`directTools`.** The hub's tools (`send`, `list_agents`, `raise`, `request_permission`, …) are
  real tools in the session, not behind the adapter's `mcp` proxy tool.
- **Pushed messages: the bridge.** The hub pushes with `notifications/claude/channel`, a Claude
  Code notification pi doesn't know. `core/pi/cos-bridge.ts` asks the adapter for it (the adapter's
  protocol-extension event `pi-mcp-adapter:protocol:v1`, namespace `claude`), watches that
  notification on the `cos` server, and hands each one to the session:
  `pi.sendMessage({customType: "cos-channel", content: <the same <channel …> text Claude Code
  shows>, display: true}, {triggerTurn: true, deliverAs: "followUp"})`. A push that arrives while
  the agent is working is taken up when that turn ends. The stand-in passes `--channel` to the hub
  for pi sessions too, since the bridge makes the session a listener.
- **Typed delivery** (`hc send`, the fallback for a session without a channel) works with pi as
  it is.
- **After a compaction** the bridge sends `COS_COMPACT_MESSAGE` as a follow-up (pi's
  `session_compact` event). This replaces Claude Code's `SessionStart` hook on `compact`.
- **Not carried over:** Claude Code's permission notifications
  (`notifications/claude/channel/permission…`). pi has no permission prompt for the hub to answer;
  the gate takes that place ([Permissions](#permissions-for-pi-agents)).

`core/pi/` holds only the two extensions and a `package.json` naming them. No dependencies, no
build step: pi loads TypeScript itself. Nothing is installed into anyone's pi.

## The signal watch in the hub

Today a manager or initiative manager runs `python3 core/bin/signals.py --wait` as a background
task. It polls the sources and exits when a line is due; the harness wakes the agent; the agent
handles the lines and must start the watch again. pi has no background task that wakes the agent,
and "forgot to start it again" is a known failure on Claude Code too.

With `COS_HUB_SIGNALS=1` in a session's environment, the hub does the watching:

- **No background process.** The agent does not start `signals.py --wait`. The hub's MCP
  instructions say so, and the three skills that mention arming the watch (`signals`,
  `session-start`, `initiative-manager`) each get one conditional sentence.
- **A thread in the hub** runs the same engine (`core/lib/watch.py`): poll the sources; when a
  line is due, flush and push once. Its own thread, so a slow source never delays message
  delivery. The levels and waits are unchanged: urgent at once, important within ten minutes, info
  batched hourly.
- **The push** is the hub's ordinary channel message, with sender `signals` and kind `signals`,
  holding the lines as `signals.py --wait` would print them. On Claude Code it arrives as any
  channel message; on pi the bridge turns it into a turn. The agent handles it as a wake. There is
  nothing to re-arm.
- **One watch per home.** The thread takes the same lock as `signals.py --wait`
  (`.signals/watch.lock`, non-blocking). While a classic watch holds it, the hub retries every
  minute and takes over when that watch ends. `cos restart`'s `end_old_watch` leaves a lock holder
  that is a `cos-mcp.py` alone: it ends with its session.
- **Only where it makes sense.** The role is `manager` or `initiative-manager`, the session is the
  home's own (an `agent`'s `--home` is the manager's and must never watch it), and the hub has a
  push path (`--channel`). Otherwise the hub says on stderr that it isn't watching, and the classic
  watch is used.
- **Nothing is lost.** Lines go to `.signals/log` as now. `signals.py --flush` at a briefing still
  works: the state file is locked per change.
- **A timer source.** `core/sources/timer.py` fires a line every N minutes for a home that asks
  for it. It gives pi agents the periodic wake that Claude Code's `/loop` gives.

The flag is off by default, so a fork that doesn't set it is unchanged. The stand-in sets it for a
pi initiative manager. An owner can set it for Claude sessions too (`env` in the home's
`.claude/settings.json`).

## Permissions for pi agents

Claude Code stops at a permission prompt; its rules live in settings files; the owner answers. pi
has no prompts: by default every tool call runs. This part gives pi agents rules, a way to ask for
more, and a chain of agents that answers.

### What it is and isn't

The gate checks every tool call against a policy and blocks what the policy doesn't allow. That
is the same kind of guard Claude Code's permission rules are: it stops mistakes, scope creep and
anything the agent was not meant to do, and it leaves a record. It is not a wall: an agent allowed
to run its project's tests runs code it wrote itself. The wall is an OS sandbox, which is a later,
opt-in step ([The box](#the-box-an-os-sandbox-later-and-opt-in)). Say this plainly wherever the
feature is described to an owner.

### The policy

Files, in the manager's home, fork-local (`policies/` joins `FORK_LOCAL` in `bin/manager`):

```
policies/
  defaults.json        every initiative's starting rules, by role (from core/templates/policy-defaults.json)
  shop.json            one initiative's rules, grants and what its initiative manager may hand out
  log.md               every change: when, who, what, why, until when
```

`policies/shop.json`:

```json
{
  "version": 1,
  "initiative-manager": {"allow": ["Bash(gh pr view *)"], "ask": [], "deny": []},
  "agent": {"allow": ["Bash(npm run *)", "Edit(./**)"], "ask": ["Bash(gh pr merge *)"], "deny": []},
  "im_may_grant": ["Bash(npm *)", "Bash(npx *)", "Edit(./**)"],
  "grants": [
    {"rule": "Bash(gh pr create *)", "role": "agent", "agent": "", "until": "2027-01-10T18:00",
     "by": "manager", "why": "agents open their own PRs", "request": "r-41"}
  ]
}
```

- **Rules are written in Claude Code's own syntax** (`Bash(npm run test *)`, `Edit(./src/**)`,
  `mcp__plane__*`), so an owner learns one notation and `core/lib/attention.py`'s rule matching and
  compound-command splitting are reused, not rewritten.
- **pi's tool names are translated** in one place (`core/lib/policy.py`): `bash`→`Bash`,
  `read`→`Read`, `edit`→`Edit`, `write`→`Write`, `grep`→`Grep`, `find`→`Glob`, `ls`→`LS`. An MCP
  tool is `mcp__<server>__<tool>` whether pi calls it directly (`<server>_<tool>`) or through the
  adapter's proxy tool; the server names come from the session's MCP config, longest name first.
- **`ticket-agent`** uses the `agent` rules unless the file has a `ticket-agent` section.

**The order of a check** (`policy.check`):

1. The hub's own tools (the `cos` server): always allowed. An agent that can't ask can't recover.
2. The never-list: denied, whatever else says — **except** a valid signed one-use grant from the
   owner for exactly this call (step 4), which overrides the never-list once. The never-list blocks
   everything except a verifiable owner click.
3. `deny` rules.
4. A signed one-use grant from the owner for exactly this call (see [The owner](#the-owner-in-plain-words)).
5. `ask` rules: if any part matches, the call is denied with "needs the owner each time", even
   when an `allow` rule or ordinary grant also matches.
6. Grants that haven't expired, then `allow` rules: each part needs coverage. A reviewer's
   exact-call grant can cover the call if it would otherwise be denied for lack of coverage.
7. Anything else: **denied.**

**An allow rule never covers losing work by accident.** `git stash`, `git clean`, `git reset --hard`,
`git checkout -- .` (or any checkout of a path), `git restore`, `git branch -D` and their like need
a rule that has that word itself: `Bash(git *)` or plain `Bash` doesn't cover them,
`Bash(git stash *)` does. The same holds for git with its own settings (`git -c alias.x='!…'` runs
any command). The default rules name the git verbs an agent works with and none of these.

**Nor reaching outside the agent's folder through git.** `Read(./**)` keeps an agent in its folder, but
`git diff --no-index`, `git blame --contents`, `git commit -F` and their like read any file, `--output`
writes one, and `git grep -O<program>` or `git fetch --upload-pack=<program>` runs one
(`core/lib/policy_git.py` has the list). With a file inside the folder they stay covered; outside it,
or for an option that runs a program, the rule must have that word itself.

A compound shell command is split, and every part must be allowed. A command that can't be split
safely (a subshell, backticks, `$(…)`, `eval`) is denied with "write it as plain commands".
A quoted line break or separator is refused too, except in a commit message (`git commit -m "…"`), where the
text stays one word; a message the parser can't be sure of is refused with "use a second -m".

**The never-list** lives in `core/lib/policy.py`. No agent can grant these; only the owner can, by
an Attention click for one call, or by editing the list:

- reading a secrets store or a secrets file (`.env`, the secrets-manager CLIs);
- `sudo`;
- `git push` to a protected branch, deleting one, with force, or with no branch named: `main`,
  `master`, the remote's default branch as the clone has it recorded, and the initiative's
  `protected_branches`. The same for a merge or a branch change through `gh api`;
- a call to one of the initiative's `protected_endpoints`: a shell command that names it, an MCP
  tool given its URL, any tool of an MCP server that lives there, and writing it into an MCP or
  agent config;
- one of the initiative's `protected_paths`, for every tool and role: a file tool, a shell command or an
  MCP tool that names it, and a search or a recursive command over a folder above it (`rg x ..`);
- a browser: every browser tool (chrome-devtools, playwright, …), also one behind a gateway, and
  starting one from the shell. It runs outside any sandbox and opens `file://` and local addresses;
- a production deploy, and a production server's writing MCP tools;
- a merge (`gh pr merge`), which is `ask`: the owner each time;
- writing to `policies/`, `core/pi/`, `core/harness/` or the launchers.

**An initiative's own limits** are four lists in its policy file (or in `defaults.json`, for all):

```json
"protected_branches": ["development", "staging"],
"protected_endpoints": ["localhost:7865"],
"protected_paths": ["/srv/shop/dumps"],
"hidden_paths": ["/srv/shop/keys"]
```

`python3 core/bin/policy.py protect shop --branch development --endpoint localhost:7865 --why "…"`
adds to them; nothing but the owner's own edit takes one off. An endpoint on `localhost` or
`127.0.0.1` covers every name this machine has for itself. A path is a full one (`--path`), and holds
wherever the agent starts. A folder that is in git is also in every worktree, at another path: keep
data out of git rather than protect it there.

**A hidden path** (`protect shop --hide <path>`) is a protected one that a search may pass by. Naming it is
refused. An `rg` or `grep -r` over a folder above it runs, with the exclusion added to the command by the gate
(`policy_hide.py`), and the agent is told what was left out. `rg` skips that path only, where it can; `grep`,
and `rg` through a `..`, a link or a `cd`, skip everything of that name. `find`, `ls -R` and `tree` still show
the names. Refused, with what works instead: a search that follows links (`grep -R`, `rg -L`), a copy or an
archive of the folder above, `find -exec`, `| xargs`, pi's own `grep` tool, and an MCP tool given that folder.

**Deny rules** are for the rest: `policy.py deny shop --role agent --rule 'Bash(npm publish *)' --why "…"`
adds one, `--remove` takes it out, and `policy.py deny shop` lists them. A deny rule wins over every
allow rule and grant of that role.

**`explain` answers as a session would.** Asked from outside the initiative's folder, it takes that folder
as the agent's (`--folder` for a worktree), and the hub and the servers in its `.mcp.json` as its servers.
The answer names the folder it used. It doesn't see a server that only the launcher adds.

**This only stops mistakes.** The gate reads what a command says, so an agent that may run code
(`python`, `npx`, a test suite) can push, or call a local port, without saying so. What holds is on
the other side: branch protection on the remote, a login on the gateway, or
[the box](#the-box-an-os-sandbox-later-and-opt-in). Set the lists as well as those, not instead.

### The gate

`core/pi/cos-gate.ts` listens to pi's `tool_call` event, which sees every call before it runs, MCP
calls included, and can block it. For each call it runs

```
python3 <core>/core/bin/policy.py check --json      (the call on stdin)
→ {"decision": "allow" | "deny", "rule": "…", "reason": "…", "denial": "d-7f3a"}
```

and blocks on `deny`. One implementation of the rules, in Python, with unit tests; the extension
stays small. If the script fails, times out or prints something else, the call is **blocked**.

A denied call is recorded in the hub's runtime folder (`<hub dir>/denials/<id>.json`: who, the
call, when) and the agent is told:

> Blocked by policy (shop, agent): `<the call>`. Denial d-7f3a. If the work needs it, call
> `request_permission` with this denial and why, then carry on with what you can do: the answer
> arrives as a message. Don't retry it and don't work around it.

The policy is read at every check, so a grant takes effect at the agent's next call. No restart.

### Asking: `request_permission`

A hub tool for pi agents:

```
request_permission(denial, why, scope)      scope: "once" | "task" | "always"
```

- It refers to a recorded denial, so a request is always about a call that was really blocked,
  and the reviewer sees the exact call, not the agent's description of it.
- **It never blocks.** It returns at once with the request's id and who has it. The agent carries
  on; the answer wakes it later as a hub message of kind `permission`.
- The same pending request from the same agent is merged, not sent twice.
- `once`: this exact call, one time. `task`: the rule, until this agent's session ends. `always`:
  a standing rule for the role in this initiative.

### Who answers: the chain

```
agent ──► its initiative manager ──► the manager ──► the owner
          (when it has one and it runs)  (Claude Code)    (Attention, plain words)
```

The reviewer answers with a second hub tool:

```
decide_permission(request, verdict, note, scope)
   verdict: "grant"     add the rule (the hub checks the caller may)
            "done"      "I did it for you": the reviewer ran the action itself; note holds the result
            "deny"      note says why, and what to do instead
            "escalate"  pass it up one level
```

- **Nobody grants what they don't hold.** An initiative manager's `grant` is accepted only when
  the rule falls inside its initiative's `im_may_grant` and outside the never-list. Anything else
  it may do itself if its own policy allows (`done`), or escalate. The hub checks this from the
  caller's registered role; the initiative manager's opinion of its own authority is not what
  decides.
- **The manager** may grant anything outside the never-list, widen `im_may_grant`, or simply do
  the thing itself (`done`): it is a Claude Code agent with the owner's own rules, and for a
  one-off that is often the right answer. From a shell the same is
  `python3 core/bin/policy.py grant shop --role agent --allow 'Bash(pnpm test *)' --why "…" [--until …] [--agent <id>]`,
  with `revoke`, `show`, `explain '<call>'` (which rule decides it), `expire` and `seed`.
- **A call only the owner may allow** (the never-list, an `ask` rule) skips the initiative manager
  and goes to the manager, which can refuse it, do it itself when its own rules let it, or pass it
  to the owner with a plain sentence. It cannot grant it. When the manager isn't running, the hub
  raises the owner's item itself, with `policy.py explain`'s sentence.
- **A request waits for a session, and follows it.** A reviewer that restarts comes back under a new id
  and gets its requests again. One that ended has 60 seconds to come back; then they go one level up.
- **A grant runs in a process of its own** (`policy.py grant-recorded`), as the gate does. A hub runs for
  days, and its copy of the code would refuse a policy file with a field added since. It never skips a
  field it doesn't know. From the manager's shell the same answers are
  `policy.py decide <request> --verdict … [--scope …] [--note …]`.
- **A rule closes what it covers.** `policy.py grant` ends every waiting request of that initiative whose
  call is now allowed, tells the agent to run it again, and takes the item off the owner's list. A call only
  the owner may allow is never closed this way.
- **The hub writes the policy**, through `core/lib/policy.py`: validated, atomic, logged in
  `policies/log.md`. No agent edits a policy file by hand, and the gate denies trying.
- **The answer** goes to the asker as a hub message of kind `permission`: "Granted: `<rule>`,
  until …: run it again", "Done for you: `<result>`", or "No: `<why>`. Instead: `<what>`".
- **A restart only when the session's start changes**: a new MCP server, another model, an
  extension. `policy.py grant … --restart` restarts that agent on its own conversation (`cos
  restart` for an initiative manager; a new hub tool `restart_agent` for an agent). A rule alone
  never needs one.

**Moving up by itself.** A request moves up one level when its reviewer isn't running, or hasn't
answered in `escalate_after` minutes (`manager.toml` `[pi]`, default 10). At the top, when the
manager isn't running or doesn't answer, it becomes an Attention item for the owner. A request
never waits on a session that isn't there.

### The owner, in plain words

The owner is asked only when no agent may decide: a never-list call, an `ask` rule, or nobody
below answered. What they get is an Attention item, not a command:

> **shop: an agent wants to merge its pull request**
> It finished ticket 214 (checkout rounding) and the checks are green. Merging puts the change on
> the main branch.
> [Merge this one] [Not yet]
> details ▸ `gh pr merge 311 --squash`

- A title that says who and what. Two or three sentences: what it is for, what it changes. The
  exact call sits under "details", for whoever wants it.
- `policy.py explain` writes the sentence for the common families (push, merge, delete, deploy,
  package install, an MCP tool by name). For anything else the manager writes it: turning a call
  into a plain sentence for the owner is part of its `grant-permission` skill.
- The owner's click makes a grant for **that exact call, once, with an expiry**, signed with the
  Attention panel's token. This is the same record as the "action grants" design for Claude Code's
  prompts (`docs/design/attention.md`, when that lands): `policy.check` step 4 reads it. An answer
  that isn't the owner's click makes no such grant.
- The owner can always say it in their own words to the manager instead, which then decides or
  does it.

### Starting policies: the seed

A deny-by-default policy that starts empty turns the first week into a stream of requests. So:

```
python3 core/bin/policy.py seed shop [--days 14] [--write]
```

reads what the initiative's agents already did under Claude Code:

- the Claude Code session logs for the initiative's folders: tool names, the first words of shell
  commands, MCP tool names, the top-level folders written to (never the full text of a command,
  never a file's content);
- the folder's own `.claude/settings.json` allow rules, which the owner already approved once.

It prints a proposed policy with a count beside each rule, and a separate list of what it left out
on purpose (pushes, merges, deploys, deletes, anything on the never-list) for the manager to
decide. The manager reviews it and runs it again with `--write`. Without a seed an initiative gets
`defaults.json`.

**Defaults by role** (the seed refines them):

- **agent / ticket-agent:** read and write inside its folder; git without pushing to the main
  branch and without force; the folder's own toolchain as seeded; `gh pr create|view|checks`; the
  hub; the MCP servers the initiative's local config names. Merges: `ask`.
- **initiative-manager:** read and write in its home, read in its repositories; the core scripts
  it runs (`cos`, `attention.py`, `signals.py --flush`, `ask.py`); `gh` and `hc` for reading; git
  add and commit by path in its home; its ticket board. It hands code changes to agents. Merges:
  `ask`.

### Keeping agents working: the manager's job

The manager's main responsibility in this design is that every other agent can do its work. Three
things make that a routine and not a firefight:

- A source, `core/sources/policy_requests.py`, gives the manager one line a day per initiative: how
  many requests, the calls denied most often, how long answers took.
- The `grant-permission` skill tells it what to do with that: a call asked for three times
  becomes a standing rule or a line in `im_may_grant`; a denial nobody asked about is left alone.
- `policy.py expire`, run by the same source, drops grants past their date and logs it.

### With MCP scoping

Per-initiative MCP scoping (which initiative sees which server, read-only or all) is its own
design. When it is present, `policy.check` asks it first for an `mcp__…` call: a server the
initiative may not see is denied before any rule is read. The gate is how that scoping reaches a
pi session, as the hook is how it reaches a Claude Code one.

## The box: an OS sandbox, later and opt-in

A "box" means the agent's programs can see only what they are given: the project folder, the
tools, the hub. Nothing else on the machine exists for them, so no rule has to be clever.

It is not in the first version, for one reason: every initiative's stack needs different things
inside the box (a container socket, caches, a local database, git credentials), and the owner
asked that the switch to pi work in every initiative at once. The gate works everywhere, macOS
included. The box comes after, one initiative at a time:

- `initiative.toml`: `sandbox = "bwrap"` (Linux; bubblewrap). The stand-in then starts pi inside
  it, binding the folder, the hub's runtime folder, Herdr's control socket, and what a `[sandbox]`
  table names.
- **The hub must share the session's process ids.** It tells live agents from dead ones with
  `os.kill(pid, 0)` and registers its own pid. A box with its own pid namespace makes every agent
  look dead. So: no pid namespace, until the hub runs outside the box and is reached over a Unix
  socket (the adapter supports one). That is the last step, and it also takes `attention/` out of
  the agent's reach.

## Models

pi takes any `provider/model[:thinking]`. cos knows three slots and doesn't care what is in them:

| Slot | Used by | Wants |
|---|---|---|
| `model_initiative_manager` | initiative managers | the strongest of the three: long procedures, all day, exact tool use |
| `model_agent` | agents and ticket agents | a solid coding model |
| `model_light` | small jobs cos starts itself (an Attention assistant, a summary) | cheap and fast |

What decides the bill is prompt caching: most tokens are the same long context read again. Choose
a provider route that caches the chosen model, and check the cache-read share after a day. The
context window matters next: a smaller one means more compactions for an agent that runs all day.

## What stays on Claude Code

- **The manager**, always: briefings, the owner's mail and calendar, and every decision above.
- **claude.ai connectors** (mail, calendar, drive and the like): they belong to the Claude
  account, not to a config file. A pi agent that needs one asks the manager, or its server is added
  by URL to the initiative's MCP config when the vendor has one.
- **The browser** (`--chrome`). The stand-in drops the flag. A task that needs it is opened on
  Claude Code (`open_agent … harness: "claude"`).
- **Claude Code plugins** and their skills.
- **Subagents.** pi has a package for them; it is not loaded, because its children would run
  outside the gate. The skills only suggest subagents and work without them.

## Skills

pi follows the Agent Skills format strictly. Two things follow:

- **Frontmatter must be valid YAML.** pi drops a skill whose `description` is a plain scalar
  containing `: ` (or ` #`), and says nothing. Claude Code forgives it. Two core skills have this
  today (`signals`, `records`). Quote the descriptions, and a test (`core/tests/test_skills.py`,
  stdlib only) checks every `SKILL.md`: a name that matches its folder, and a description that is
  quoted or has no `: ` and no ` #`.
- **pi does not look in `.claude/skills`.** The stand-in passes each skills folder with `--skill`.
  The owner's own skills (`~/.claude/skills`) come with `user_skills`; one with bad frontmatter is
  dropped silently, so `cos check` runs the same test over them and names the ones to fix.

Skill text that names a Claude Code mechanism (the background watch, a `SessionStart` hook) gets a
conditional sentence, not a second skill.

## What a fork that changes nothing sees

Nothing. Each part is behind its own switch:

| Part | Off unless |
|---|---|
| The stand-in, the wrapper, `core/pi/` | a role, initiative or part has `harness = "pi"` |
| The watch in the hub | `COS_HUB_SIGNALS=1` in the session's environment |
| The policy, the gate, `request_permission` | the session runs on pi (`request_permission` refuses a Claude Code caller: it has prompts) |
| `policy_requests` and `timer` sources | a home turns them on, like any source |

Fixes that help either way ship unconditionally: the quoted skill descriptions and their test, `pi`
accepted as an agent name, the session id read from more than one place.

## Files

| File | New | What |
|---|---|---|
| `core/lib/harness.py` | yes | `resolve`, `wrap`, the agent name per harness |
| `core/bin/cos-harness.py` | yes | the wrapper: three variables, `PATH`, exec |
| `core/harness/pi/bin/claude` | yes | the stand-in |
| `core/pi/cos-bridge.ts`, `core/pi/cos-gate.ts`, `core/pi/cos-trace.ts`, `core/pi/package.json` | yes | the extensions: the hub, the gate, and the debug trace (only while it is on) |
| `core/lib/policy.py`, `core/bin/policy.py` | yes | the rules, and `check grant revoke show explain expire seed` |
| `core/templates/policy-defaults.json` | yes | starting rules by role |
| `core/sources/timer.py`, `core/sources/policy_requests.py` | yes | the periodic wake; the daily request line and expiry |
| `.claude/skills/grant-permission/SKILL.md` | yes | the manager's procedure |
| `core/bin/cos-mcp.py` | | the watch thread; `request_permission`, `decide_permission`, `restart_agent`; kind `permission` and `signals`; the session id; `open_agent`'s `harness` |
| `core/lib/watch.py`, `core/bin/signals.py` | | the wait loop shared by both |
| `core/bin/cos.py` | | `harness.wrap`; the agent name; `session_of`; `end_old_watch`; `check` |
| `core/lib/initiative.py`, `core/lib/instance.py` | | `harness`, `model`, `sandbox` keys; `[harness]`, `[pi]` |
| `core/lib/attention.py` | | `harness.wrap` for Discuss and resume; the owner's item for a request |
| `core/sources/initiative_watchdog.py`, `bin/manager` | | the watchdog: `pi` beside `claude-code`. `bin/manager`: the name from `harness.py`, still Claude Code only; `policies/` fork-local |
| `.claude/skills/{signals,records,session-start,initiative-manager,open-agent}/SKILL.md` | | quoted descriptions; the conditional sentences; reviewing requests |
| `core/templates/{manager.toml,initiative.toml}`, `docs/GUIDE.md`, `core/news/`, `core/recommendations/` | | the settings, a guide section, the notes |

## Build order

Eight phases, each small enough to review in one sitting. Each leaves the tests green and changes
nothing for a fork that switches nothing on. Each is one change on the `dev` branch. "Not here"
names what a phase must leave alone, however close it sits to the code being changed: a reviewer
holds a phase to what it delivers, and notes the rest for the phase that owns it.

**P0. Skills and names.**
Quote the two skill descriptions and add `test_skills.py`. A new `core/lib/harness.py` holds the
agent names Herdr reports (`claude-code`, `pi`) and one helper. `cos.py` and the watchdog accept
either name for an initiative manager's or an agent's terminal; the manager's own terminal stays
Claude Code only, in `cos.py` and in `bin/manager`, which takes the name from the same file. Add
`policies` to the folders in `FORK_LOCAL`, changing nothing else on that line.
*Not here:* the session id, anything in how `restart` finds or resumes a conversation, settings.
*Done when:* the new tests fail before the change and pass after; nothing else changed.

**P1. The signal watch in the hub.**
Everything in [The signal watch in the hub](#the-signal-watch-in-the-hub), with the flag.
*Tests:* the thread takes the lock, releases it, and takes over from a classic watch; a due line is
pushed once and flushed only after the push was written; no push path, or a role that isn't
manager or initiative-manager, or an agent's session: no watch; a source that raises doesn't stop
the thread; a fake clock, no sleeping.
*Not here:* anything about pi.
*Done when:* those pass, and with the flag unset no code path changes.

**P2. Settings, the wrapper and the stand-in.**
[Choosing the harness](#choosing-the-harness) and [Starting a pi session](#starting-a-pi-session):
the keys and `harness.resolve`; `cos check`; `harness.wrap` and `core/bin/cos-harness.py` at the
three call sites; the stand-in, without the gate (it doesn't load it yet, and says so in its log)
and passing `-e` for a bridge file that P3 adds; `cos.py` waits for the agent name the harness
gives and skips the channel-warning step for pi; `open_agent`'s `harness`. All of it is Python and
needs no pi to test.
*Tests:* `resolve` for every level of the order; `cos check` on each bad value; the stand-in with
`COS_HARNESS_PROBE=1` for every row of its table, the refusal included; `wrap` at each of the three
call sites.
*Not here:* the bridge, the session id, restart.
*Done when:* those pass and `harness = "claude"` everywhere gives byte-identical argv to before.

**P3. The bridge and the session id.**
[The hub in a pi session](#the-hub-in-a-pi-session): `core/pi/cos-bridge.ts` and `package.json`.
The session id for a pi session: the bridge writes `<hub dir>/sessions/<terminal>`; the hub and
`session_of` read it **only for a session that has no `CLAUDE_CODE_SESSION_ID`**; `cos restart`
resumes a pi session from it. A session that has the variable behaves exactly as before: the file
is never read for it, and no restart path of a Claude Code session changes.
*Tests:* the file is read when there is no variable and ignored when there is one; a malformed
file is ignored and never stops the hub; restart of a pi session resumes the id in the file as it
is at the moment the tab is closed. One test drives a real pi in RPC mode with no model and a
stand-in hub: the hub starts with the session, a push becomes a message, the id file appears. It is
skipped when `pi` or the adapter isn't installed.
*Not here:* the gate.
*Done when:* those pass, and every restart test that exists today passes unchanged.

**P4. The policy.**
`core/lib/policy.py` and `core/bin/policy.py`: `check`, `grant`, `revoke`, `show`, `explain`,
`expire`, `seed`; the never-list; the defaults template.
*Tests:* the order of a check, one test per step; the tool-name translation, MCP names with
underscores included; compound commands and the unsplittable ones; a grant that expires; `grant`
refusing the never-list and a bad rule; the write is atomic and logged; `seed` on made-up session
logs proposes rules and lists what it left out, and stores no command text.
*Not here:* anything in the hub or in `core/pi/`. Step 4 (the one-use owner grant) is a documented
no-op placeholder: the signed grant record is defined in P6, so P4's check denies never-list calls
(no grant to read) and tests step 4 as a no-op. Nothing calls the policy yet.
*Done when:* those pass.

**P5. The gate and the request.**
`cos-gate.ts` and the denial record; `request_permission` and `decide_permission`; kind
`permission`; who reviews a request, and what each role may grant, checked by the hub from the
caller's registered role. The stand-in now loads the gate.
*Tests:* a request reaches the initiative manager, or the manager when there is none or it isn't
running; an initiative manager's grant inside and outside `im_may_grant`; an agent can't decide its
own request; `done` and `deny` reach the asker; a Claude Code caller is refused. With pi installed:
a blocked call returns the message, and the same call passes after a grant, with no restart and no
model.
*Not here:* moving up after a wait, the owner's item, `restart_agent`, the skills, the source.
*Done when:* those pass.

**P6. Moving up, the owner, and the manager's routine.**
A request moves up by itself after `escalate_after`; calls only the owner may allow; the owner's
Attention item in plain words and the one-use grant from their click; `restart_agent`; the
`grant-permission` skill and the reviewing part of the `initiative-manager` skill; the
`policy_requests` source with `expire`; a news note (the new hub tools need a restart).
*Tests:* a request moves up after the wait (fake clock); at the top it becomes an Attention item
whose text holds no raw call outside "details"; an owner-only call skips the initiative manager and
can't be granted by the manager; the owner's click allows that exact call once.
*Done when:* those pass.

**P7. What the owner and the agents read.**
The settings in both templates, commented, with made-up names. A GUIDE section: switching a role
to pi, going back, what the gate is and isn't, how a request reaches them. A recommendation only
for `COS_HUB_SIGNALS` on Claude sessions. This file's status line.
*Done when:* `cos check` on the template passes and the notes' own tests pass.

**After, and not built by an unattended run:** a day with `COS_HUB_SIGNALS=1` on one Claude
initiative manager; one agent on pi with a seeded policy; one initiative manager on pi; the box;
the hub outside the box; an end-to-end test that spends money. Each needs the owner's go and a
live setup.

## Rules for whoever builds this

- **When this file contradicts itself or the code:** "What is decided" and "Why" win over a detail
  further down. If those settle it, follow them and say what you chose. If they don't, stop.

- `docs/CONTRIBUTING.md` first. Python 3.9, stdlib only. No mock data in a code path. No function
  nothing calls.
- **The repository is public.** Made-up names only (shop, blog, acme; the owner is "the owner"):
  no real initiative, client, person, hostname, address or home path, in code, tests, messages or
  this file.
- Tests: `env -u MANAGER_HOME python3 -m unittest discover -s core/tests`. A test makes its own
  home and its own hub folder in a temp dir, as `core/tests/test_cos_mcp.py` does. Code that reads
  a place on the machine (`/proc`, the hub folder, a home) takes that place as a parameter, and its
  tests point it at a temp dir: a test never reads the machine's own. A session
  without `MANAGER_HOME` may guess the owner's real home: never start one.
- **Never run** `bin/manager`, `/install`, `core/tests/e2e.py`, `cos run`, `cos stop` or
  `cos restart`; never `attention.py install-mod`; never answer a real Attention item; never
  connect a trial session to a real home's hub.
- A test that starts pi uses `--mode rpc --offline --no-session`, a temp `--agent-dir`, a stand-in
  hub, and **sends no prompt**: no model is called and nothing is billed.
- Never read or print a credentials file (pi's `auth.json`, any `.env`).
- One phase, one branch from `dev`, commits staged by path with "Area: sentence" subjects. No
  push, no pull request and no merge into `main` without the owner.
- A user-facing change brings its news note and, when the owner must switch something on, its
  recommendation, in the same change.

## What was tried before this was written

With pi 1.9.0 and pi-mcp-adapter 7.0.1, in a scratch folder, against a stand-in for the hub (a
forty-line stdio server with one tool and one push), never the real one:

1. `pi --skill <repo>/.claude/skills` loads 11 of the 13 core skills. `signals` and `records` are
   dropped without a word: the `: ` in their descriptions. pi finds `.pi/skills` and
   `.agents/skills` in a folder, not `.claude/skills`.
2. With `"lifecycle": "keep-alive"` and `--mcp-config <file>`, the adapter started the stand-in
   within the first second of the session, gave it the terminal's environment, and closed it when
   pi exited.
3. The bridge (thirty lines) registered the `claude` namespace with the adapter, and the
   stand-in's `notifications/claude/channel` arrived as a message in the session.
4. Herdr shows a pi terminal as `agent: pi` with its own idle and working status, and `hc send`
   submits text into it.
5. Killed with SIGKILL, the stand-in was started again by the adapter about thirty seconds later.
6. With a real model (one run, a fraction of a cent): a pushed message started a turn, the agent
   called the stand-in's tool and answered; a second push one second later, while it was working,
   was taken up when that turn ended.
7. `--session-id <uuid>` created a conversation, and the same argument opened it again with its
   messages.

Not tried: the real hub under pi; the gate; a compaction (the trial session was too small to
compact); OAuth for hosted MCP servers through the adapter.

## Open questions

- **Model quality** for an initiative manager's long procedures. Only a real day answers it.
- **The reload message after an automatic compaction** that pi retries: does it arrive before the
  retried turn?
- **Hosted MCP servers that only accept known clients**: the adapter can send a client name;
  untried.
- **How many requests** an agent makes in its first week with a seeded policy. The
  `policy_requests` line is how we will know.
- **Thirty seconds without a hub** after a crash: acceptable, or should the bridge ask the adapter
  to reconnect at once?
