# Debugging cos

Where every log is, how to read it, and where to start when something misbehaved. For changing the
code: [CONTRIBUTING.md](CONTRIBUTING.md). How the parts fit: [GUIDE.md](GUIDE.md).

## The debug trace

One JSON line per event, for every agent and for Herdr, in `~/.local/state/cos/trace/`
(`$XDG_STATE_HOME/cos/trace`, or `$COS_TRACE_DIR`). Outside every git tree.

| File | Written by | One line per |
|---|---|---|
| `agents-<day>.jsonl` | Claude Code hooks (`core/bin/cos-trace.py hook`) in the manager's and each initiative manager's settings; for pi sessions, `core/pi/cos-trace.ts` | session start/end, prompt, tool call (`tool.pre`), its result (`tool.ok`/`tool.fail`), stop, subagent stop, compaction, notification |
| `herdr-<day>.jsonl` | the Herdr follower (`cos-trace.py follow`) | terminal created/finished/labels/status/title (`hc.*`, from `hc events`), window errors when they change (`app.errors`, from `herdr-app status`), a snapshot per connection |
| `herdr-app.log` | the window's own stdout/stderr, when `manager` opened it with the trace on | whatever the app prints (mod `console.log` may land here) |
| `trace-errors.log` | the hook itself | a hook that failed (the agent carries on) |
| `sessions/<id>.json` | the hook | a session's terminal and Herdr labels, cached |

Fields: `t` (local time), `ev`, `who` (`manager`, `im:<initiative>`, `agent:<initiative>`), `term`
(Herdr terminal), `sid` (Claude session id: its transcript is
`~/.claude/projects/<cwd with / as ->/<sid>.jsonl`, and `session.start` names it), `sub` (the
subagent or teammate that made the call), `tool`, `id` (joins `tool.pre` to its result), `in`
(the tool's input, short), `out` (sizes and flags only).

**What is never logged:** file contents, prompts, message bodies and tool output (lengths only);
the owner's own prompts (length only; a `[cos hub]` message keeps its first line). Values that
look like credentials, every `NAME=value` environment value, URL query values and passwords in
URLs are replaced by `<redacted>`/`<v>`. The window's token files are never read.

**The switch:** `[debug] trace = true` in the portfolio home's `manager.toml` (default off), with
`keep_days` (14) and `max_mb` (100, per file and day). `COS_TRACE=0` or `1` in an agent's
environment overrides it. The hooks, the follower and `cos-trace.py status` read the home they were
called for (`--home`, `MANAGER_HOME`, or the home whose `core/` link they ran through), and an
initiative manager's home reads its parent's switch, so a home kept apart from its code is traced
too. The hooks stay wired either way and cost nothing (they run async).

**What applies when:** the switch is read on every event, so turning it on or off is immediate.
Wiring the hooks (`cos migrate`, or `cos-trace.py wire`) reaches sessions started afterwards (a
running session may pick up the edited settings, but don't count on it). The follower starts
with the first traced session start; `cos-trace.py status` says whether it runs. The window log
needs the window to be opened by `manager` again.

**Workers and other sessions:** agents an initiative opens run in the initiative's own repo with
its settings, so they are traced only through user-level hooks: `cos-trace.py wire --user` adds
them to `~/.claude/settings.json`, and they skip sessions their own settings already trace.

**pi sessions:** an extension sends their session starts and ends, tool calls and results, with the
tools under Claude Code's names (`Bash`, `Read`). A call the gate refused is a `tool.fail` whose text
says "Blocked by policy". pi loads the extension only when the trace is on as the session starts, so
turning it on reaches pi agents opened afterwards. `sid` is pi's session id; `session.start` names
its file. The `--no-extensions` pi of another launcher isn't traced.

## Slow Chat updates

Open the team panel with Alt T. The read timing is the 95th percentile of up to 50 successful
read calls in this window for this thread. It includes the token lookup and CLI round trip.
The last send time ends when the terminal accepts the input and includes any wait for a draft.
These times use the window clock and stay in memory. They exclude paint and model response time.

Check whether the panel says watch or poll. Compare a quiet thread to one receiving a burst.
A slow read points to the CLI or transcript path. If reads are quick, check the interval to the
first transcript event and compare rendering of short and long histories. A slow native frame
requires a host profile. The trace follower counts repeated terminal titles, including leading
Braille spinner changes, in `hc.title.coalesced` about every 30 seconds and on exit. This reduces
trace writes. The terminal still produces the events.

## Reading it: `cos logs`

```sh
cos logs                                  # the last 30 minutes of agent events
cos logs --since 2h --agent im:shop       # one initiative manager (or a terminal: t42, a session id prefix)
cos logs --tool 'mcp__cos__.*'            # hub calls: send, start, stop, open_agent, raise …
cos logs --errors --since 1d              # failed tools, non-zero exits, window errors, notifications
cos logs --herdr --since 10m              # agents and Herdr merged
cos logs --only-herdr --ev hc.finished    # terminals that ended
cos logs --json | jq …                    # the raw records
cos logs --path                           # where, and whether it is on
```

`tool.ok` and `tool.fail` lines show how long the call took. For the full call (input, output,
the model's reasoning), open the session's transcript at the `t` you found.

## The other logs

| What | Where | Read it with |
|---|---|---|
| Signal watch: every line it raised | `<home>/.signals/log.jsonl`, state in `.signals/state.json` | `tail`, `signals.py --list` |
| Hub messages, durable | `<home>/.signals/bus/log/<month>.jsonl`, only with `[hub] messages = "both"` or `"log"` (section 14 of the GUIDE) | `chat.py traffic`, `read_messages` |
| Hub messages, mailbox mode | `initiatives/<i>/inbox/`, `outbox/`; the trace's `mcp__cos__send` calls and `[cos hub]` prompts | `cos logs --tool mcp__cos__send` |
| The hub's own errors and channel pushes | Claude Code's MCP log: `~/.cache/claude-cli-nodejs/<project>/mcp-logs-cos/` | `tail` the newest file |
| Hub spool and delivery ledger | `$XDG_RUNTIME_DIR/cos-hub/` (`seen/`) | `ls` |
| Attention items | `<home>/attention/` | `attention.py list` |
| Migrations | `<home>/.cos/migrations.log` | `cos migrate --dry-run` |
| Usage: the session ledger, and the index over the agents' logs | `<home>/.signals/bus/sessions.jsonl`; `$XDG_STATE_HOME/cos/usage/` | `cos usage --json` (each session's `basis` says which record placed it); delete the index folder to rebuild it |
| Herdr: file and mod errors | `~/.config/herdr-app/*.error`, `herdr-app status` (`errors`) | `herdr-app status`, `herdr-app check <mod>` |
| Herdr: the window as drawn | | `herdr-app shot` |
| Herdr core | `~/.local/state/herdr-core/default/core.log` | `tail` |
| A terminal's screen | | `hc read <t> --lines 80` |

## Where to start

- **An agent did something odd:** `cos logs --agent <who> --since 1h`, then its transcript.
- **A hub message didn't arrive:** the sender's `mcp__cos__send` in `cos logs --tool send`, its
  `tool.ok`/`tool.fail`; the receiver's `prompt` lines with `hub=`; the MCP log for the hub's error.
- **A tab or terminal vanished:** `cos logs --only-herdr --ev hc.finished`, and `hc ls --all`.
- **The window or a mod misbehaves:** `herdr-app status`, `cos logs --only-herdr --ev app.errors`,
  `herdr-app check core/herdr/<mod>`, `herdr-app shot`; then `herdr-app.log`.
- **A manager has no signals or hub tools ("cos: failed to connect"):** `cos hub-check --dry-run`
  says whose hub is gone or updated under it, and why (nothing registered, its pid ended, older
  code). For the manager: in that tab, `/mcp`, cos, Reconnect; `cos hub-check` raises one item for
  it and closes it once the hub is back. An initiative manager is told through the hub instead
  (once per update or outage, recorded in `<hub dir>/hub-check.json`) and restarts itself with
  `cos restart <initiative> manager`; a gone hub reaches the owner only if it is still gone five
  minutes later. Its MCP log (`~/.cache/claude-cli-nodejs/<project>/mcp-logs-cos/`) shows its last call;
  the Herdr trace's `hc.labels` for the terminal shows when its labels were cleared.
- **`cos usage` puts a session in the wrong place, or in "unattributed":** `cos usage --json`
  names the record that placed it (`basis`). No hub line for it in `.signals/bus/sessions.jsonl`:
  its hub never registered (a ticket agent, or a session from before the ledger). The index is a
  cache: removing `$XDG_STATE_HOME/cos/usage/` makes the next call read every log again.
- **Feedback waits and Doctor is silent:** `cos status` prints the `doctor:` line with the reason;
  `cos hub-check` raises it in Attention (key `doctor-silent`) and closes it once Doctor runs. No
  `background_claude`: set it under `[specialists]` in `manager.toml`. No doctor ready: `python3
  core/bin/specialist.py status doctor owner` (class approved? owner check passed?). No
  investigation in 6 hours: Doctor runs inside the manager's hub, so is the manager running with
  its hub (`cos hub-check --dry-run`)? `.signals/feedback/pace.json` shows the runs started in the
  last day and any usage-limit hold (`held_until`); `feedback_history` on a waiting ID shows its
  attempts. A run that fails on auth means the owner's Claude Code login is gone: `claude` in a
  terminal logs in again. Doctor never uses an API key (GUIDE section 19).
- **A session can't file feedback (its hub tools fail):** `python3 <home>/core/bin/cos-mcp.py
  feedback "<text>"` from its shell writes the same record; the manager, or the agent's initiative
  manager, can file it for that agent with `--on-behalf-of <id>` (GUIDE section 19).
- **Feedback didn't reach the manager (or the initiative manager):** the record is in
  `<manager home>/.signals/feedback/reports/<id>.json`; `python3 core/bin/signals.py --try
  feedback_new` in that home shows what the source would send now from its saved memory (nothing
  for a record already passed on), and `.signals/state.json` under
  `sources.feedback_new.memory.seen` lists the ids it passed on in the last hour. A record its own receiver filed raises no line there. A hub started before the source
  shipped doesn't run it until `cos restart` (GUIDE section 19).
- **A fixed source still sends the old lines:** the hub's watch reloads a home's `sources/<name>.py`
  within a minute of a change; its stderr (the MCP log) says `[signals] reloaded <name>`, or why the
  change won't load (then a `source_reload_failed` line went out, and the old copy keeps running).
  `python3 core/bin/signals.py --try <name>` shows the error. A changed core default
  (`core/sources/`) waits for the hub's restart, and so does any home source on a hub started
  before this reload shipped.
- **The trace is empty:** `cos logs --path` (on?), `cos-trace.py wire --check` (wired?),
  `trace-errors.log`.
