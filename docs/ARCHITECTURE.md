# Chief of Staff architecture

Chief of Staff coordinates coding sessions across projects. The manager decides what to delegate, the hub enforces who can talk to whom, and Herdr hosts the terminals. The project keeps its own build, deployment and ticket workflows. A harness is the program running a session, such as Claude Code, Pi or Codex. Changing the model provider inside Pi does not change the harness.

This guide describes the framework in this checkout, based on the `vision` branch at
`201d70f`. Start with [the operator guide](GUIDE.md) for setup and
[debugging](DEBUGGING.md) to trace an incident.

An installed home can have local launchers, changed code, private skills and different versions of the mods. Check the actual mod link, CLI protocol, launch arguments and registered session before diagnosing a mismatch.

## Runtime map

```mermaid
flowchart TB
    Owner[Owner] --> UI[Herdr • Chat / Attention / terminals]
    UI -->|say via terminal| M[Portfolio manager]
    UI -->|discuss or answer| A[Attention CLI and queue]
    M <-->|delegate / escalate| I[Initiative manager]
    I <-->|brief / result| W[Worker or specialist]
    W --> P[Project checkout / worktree / services]
    M & I & W <-->|stdio MCP per connected session| H[Hub tools and routing]
    H <-->|identity / discovery / delivery| T[Herdr terminals and labels]
    H <-->|claim / retry| Q[Local message spool]
    H <-->|raise / deliver decision| A
    H <-->|milestones| D[(Private work history)]
    D -->|progress only via owner read token| UI
    S[Sources] --> E[Classic watch or optional bus]
    E -->|wake / briefing| M & I
    M & I <-->|read / update| R[Private home • records and configuration]
    T -.->|harness writes| L[Session transcripts]
    L -->|validated cursor reads| UI
```

The delegation arrows show responsibility. The hub and terminals below them carry the messages. Each connected session has its own MCP process. There is no single hub daemon coordinating every turn. A ticket loop may start a terminal independently and the hub can discover it later.

### State and ownership

| Question | Authority | How it can go stale |
|---|---|---|
| What should run? | `manager.toml`, `initiatives/<name>/initiative.toml`, parts, launchers, service health checks | A running tab predates a config change. A listening port alone cannot identify its owner. |
| Who is running? | Herdr's live terminal, role, initiative, opener, process and session labels via `core/lib/hub.py` | A tab can outlive a process. Worktree discovery infers membership for unlabelled agents. |
| What did we agree to? | Private mission, state, journal, briefs, reports and initiative records | A chat reply may never reach the next session's startup context. |
| What is in transit? | Runtime mail spool, mailbox records, waits and delivery receipts | A claimed message, a typed prompt and an acknowledged result are different events. A wait tied to a closed tab ends. |
| What changed on a job? | `.signals/work/history.sqlite` in the manager home, accessed through `progress` | Jobs depend on explicit updates. A worker finishing a turn alone tells us nothing about its result. |
| What needs a decision? | Markdown queue under `attention/`, closed items and dispatch state | A terminal prompt can disappear independently of the card. Recheck the target before acting. |
| What was said? | Harness transcript bound to a session and working folder | Rotation, resume, branching or a changed session can invalidate a cursor. Reset the view on identity change. |

Keep upstream code separate from personal records. Templates seed a home. Pulling new framework code does not rewrite an existing mission. See [Contributing](CONTRIBUTING.md) and [the guide](GUIDE.md).

## One task through the system

1. **Start.** The CLI resolves an initiative, its named parts and dependencies. A manager can start separately from services. Herdr owns the space, tabs and panes. A manager session starts with its mission, home and role.
2. **Delegate.** A manager supplies a task or brief, folder and tab to `open_agent`. The hub checks the caller's scope. The worker plan selects the harness and model. The launcher starts a terminal and associates it with the opener. An initiative manager stays within its initiative.
3. **Observe.** `read_agent` resolves the live identity and available transcript. A terminal fallback is less precise. `notify_when` can watch a worker, checks or a stack and return a callback with the next action. Persist longer obligations in the initiative record.
4. **Route.** A sender leaves a message in a local spool. A hub claims it and pushes to a channel where supported, otherwise it uses terminal input when safe. A low-priority initiative report can wait for the next briefing. Retry blocked delivery and report a vanished recipient.
5. **Decide.** An agent raises a keyed Attention item. The owner can discuss it with the relevant session, answer it or dismiss it. The CLI records the decision and dispatches it. Verify delivery and the resulting action separately.
6. **Finish.** Reuse the id returned by the first `progress` call. Record the artifact, checks, outstanding work and next owner before closing the terminal. The manager verifies the result before acknowledging it. The harness transcript stays with that harness. A new harness starts from the brief and records.

## Harness coverage

| Role or behavior | Claude Code | Pi | Native Codex |
|---|---|---|---|
| Portfolio manager | Standard | Unsupported | No standard launch path |
| Initiative manager | Default | Configurable | No standard launch path |
| Worker | Default or explicit | Configurable or explicit | Explicit `open_agent` request |
| Packaged specialist | Supported | Supported | Outside the specialist selector |
| Launch | Project launcher and Claude arguments | Same launcher through a PATH shim | Direct Codex CLI in project folder |
| Permissions | Claude settings, hooks and applicable relay | Pi tool gate calls Python policy | Native Codex approvals and environment |
| Continuity | Session ID and append-only rows | Session file and active branch | Launch marker, folder, registration and rollout ID |

**Selection.** For Claude and Pi, the first applicable choice wins in this order — explicit tool override, part, initiative, role default, Claude. Pi needs a model for the selected role. The standard resolver rejects a non-Claude portfolio manager. For fresh ordinary workers `harness.worker_plan` supplies both the `open_agent` preview and the actual launch. Native Codex goes directly to its worker adapter. Model overrides apply to one launch. Resume and specialist jobs use separate validation.

**Delivery.** Claude Code and Pi support channel notifications. Pi must announce bridge readiness first. A native Codex worker receives terminal input. An installation with its own Codex manager launcher can opt into typed signal wakes as described in [section 16](GUIDE.md). The hub advertises Pi review to a Codex manager at initialization because the client can cache its tool list. Each decision still checks the pending request and caller.

**Claude Code.** The project launcher supplies environment and flags. The hub adds MCP wiring and can receive channel notifications. Claude-specific plugins, hooks, browser access and subagents depend on the session's configuration.

**Pi.** `core/lib/harness.py` and `core/bin/cos-harness.py` put `core/harness/pi/bin/claude` ahead of the normal binary for this launch. It translates supported flags, session identity, prompt and skills, then invokes Pi with the MCP adapter, `cos-bridge.ts` and `cos-gate.ts`. Absolute Claude paths bypass this shim. The gate checks tool calls against policy. It cannot contain arbitrary code executing inside an allowed command.

**Codex.** `core/lib/codex_worker.py` finds the CLI on PATH, sets the worker role in required stdio MCP configuration and starts it directly. Matching the first message's unique marker disambiguates simultaneous launches in one folder. `codex_record.py` validates the rollout. Resume checks the saved worker, harness and folder. Claude hooks and Pi policies do not carry over. A Codex-backed model in Pi still uses the Pi bridge and gate.

## What the framework adds

| Layer | Entry points | Responsibility |
|---|---|---|
| Lifecycle | `core/bin/cos.py`, `core/lib/commands/`, `initiative.py`, `herdr.py` | Resolve parts, run, stop, restart, check health and manage spaces. |
| Agent tools | `core/bin/cos-mcp.py`, `core/lib/hubtools/` | Discover, message, open, read and close agents, schedule callbacks, request decisions and display artifacts with `show`. Role checks limit available actions. |
| Signals | `core/bin/signals.py`, `core/lib/watch.py`, `core/sources/`, `core/lib/bus/` | Default watch deduplicates source changes. The optional bus uses a separate runner, routing rules, claims, replay and digest. They share locks. Choose one engine per home. |
| Decisions and access | `attention.py`, `dispatch.py`, `hubtools/relay.py`, `policy*.py` under `core/lib/` | Queue, answer and route decisions, relay terminal prompts, check Pi permissions and record grants. |
| UI | `core/herdr/`, `core/lib/chat/`, `core/lib/views/` | JavaScript mods on gpui-kit. Chat reads transcripts through Python and types into the selected terminal. Attention, documents, navigation and layout have distinct lifecycles. |
| Behavior | `.claude/skills/`, `core/templates/`, `core/lib/specialists/`, `skillstore/` under `core/lib/` | Startup, routing, records, escalation, ticket filing and handoffs. An approved specialist class runs in any home whose interface passes its check, with scoped memory. |
| Guidance and verification | `docs/GUIDE.md`, `docs/design/`, `docs/DEBUGGING.md`, `core/tests/` | Operating procedure, design decisions, trace diagnosis, Python tests and simulated Herdr mod tests. |

Skills tell agents when and how to use tools. Code enforces role checks, valid targets and supported launch modes. A behavior documented only in a skill can vary between sessions.

## Following a slow or missing update

1. **Check the queue.** Inspect the send result. A file can be queued, claimed by a dispatcher, or submitted to a terminal. A claim alone cannot confirm delivery. Look for an independent receipt before repeating an action.
2. **Check the transcript.** Chat protocol 4 supplies the bound file path on authorized reads. The active watch starts a read immediately, batches subsequent changes at 100 ms and keeps a trailing read if the CLI is busy. Hidden views catch up on a visible tick. The team panel shows the read p95, latest successful send duration when available, and recent jobs.
3. **Check the result.** A transcript proves a turn was recorded. A job update reports what the worker did. Only a manager can acknowledge a completed result. See [the work update procedure](GUIDE.md#20-work-updates).
4. **Preserve a reproduction.** Use `feedback` for the private record. It prepares a Doctor job from scoped evidence, and Doctor proposes a fix and a test (see [Feedback and Doctor](GUIDE.md#19-feedback-and-doctor)). Keep live logs and credentials out of fixtures.

## Remaining debt and acceptance tests

| Priority | Problem | Smallest useful change and acceptance test |
|---|---|---|
| 1 | Fresh workers share a plan. Manager launch, specialist launch and resume still resolve capabilities separately. | Produce one resolved launch description per role with provider, adapter, session binding, wake method, policy and reason for selection. Test every allowed combination and reject unsupported ones before opening a tab. |
| 1 | A job id survives restarts but agents still copy it into briefs, waits and reports. | Carry a stable work ID through brief, worker, wait, result and card. Restart the recipient and replay a result twice. Expect one outcome and no duplicate owner notification. |
| 1 | The window measures CLI calls. Transcript write time, compositor frames and layout work remain unmeasured. | Time each stage, batch repeated reads and skip unchanged paints. Test a burst, a lost watch, a hidden tab and a changed session. Revalidate every write against live identity. |
| 2 | Pi's launcher emulates Claude flags and its transcript reader rebuilds a tree. | Introduce typed launch inputs and test translation against fixtures. Cache Pi branch state only after measuring it. Test branch switches, truncation and malformed rows. |
| 2 | Signals can poll successfully without waking the intended session. | Show last source check, pending count and last acknowledged wake separately. Test a blocked receiver, restart, duplicate event and fallback delivery. |
| 2 | CLI, mods, guides and installed templates evolve separately. | Extend protocol checks with a read-only capability report and generate the role table from tested cases. Compare linked mod, CLI revision and home overrides on startup. |

Use an isolated home, recorded fixtures and fake terminals for these tests. Include negative cases for cross-initiative reads, unauthorized answers, stale approvals and transcript mismatches. Keep owner-only reads separate from agent tools. Preserve the access checks when adding a cache or a long-lived reader.
