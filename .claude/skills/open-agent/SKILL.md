---
name: open-agent
description: Open an agent in one initiative's Herdr space to do work there - build, investigate, draft, research - with a brief it reads first, and follow it until it reports back. Use when the owner asks to start, open, build or look into something in an initiative, or when routing decides a task needs a session of its own. Never for work inside the manager's own tab.
---

# Open an agent in an initiative

The agent works where the initiative lives and loads what's there (a codebase's own `CLAUDE.md`,
memory, skills and tools). Your part: the brief, the tab, and one line to the owner.

## 1. Read the charter

`initiatives/<i>/charter.md`: its own folder (if any), how an agent starts there (the `launcher`
in its `initiative.toml`), its envs and hard limits. Those go into the brief.

## 2. Write the brief: `initiatives/<i>/briefs/<topic>.md`

From `core/templates/brief.md`. `<topic>` is short and lowercase (`checkout`, `pricing-page`); it is
also the tab's name. Write it for the owner too: plain words, outcomes first. When the agent is to
look into something (an issue, a failure, a question), "How it ships" says: research first, then a
report from `core/templates/report.md` in the initiative's `reports/`, and the Answer section sent
back to you. When the work changes a process (how something ships, releases or deploys), "How it
ships" lists every skill and doc that describes it: all of them change in the same pull request,
not only the one the task named.

## 3. Open the tab

**With the hub** (the `cos` MCP tools in this session), use its tools; the commands below are the
same steps by hand, for a session without it. `open_agent` (initiative, tab = the topic, task =
"Read <brief path> and follow it.", folder when it isn't the initiative's) opens a Herdr worker tab.
Use the initiative default unless a harness was requested. Set `harness` to `"claude"`, `"pi"`
or `"codex"` for one worker. Claude Code and pi use the initiative launcher. Native Codex uses
the project folder, its environment and the signed-in CLI. Check the charter for anything that
needs the project launcher. Keep the requested harness when you pass the work on. If it fails,
report why and wait for direction before switching.
For a fresh ordinary worker, `preview: true` shows how it will run without starting it.
Use `model` for one explicit model choice, and `effort` (e.g. `"medium"`) for a Codex worker's
reasoning effort. Omit these options on resume and for specialists.
Use the returned id with `list_agents`, `send`, `read_agent` and `close_agent`. To resume a
closed worker, pass its session id in `resume` and the same harness. Omit task and folder.
Use `start` for the initiative itself, including its manager.
No `initiative.toml` (`open_agent` refuses): open the agent by hand with the commands below, and
propose making one.

When the home's specialist store is in use, open packaged work with `open_agent` instead of the
manual commands. Check `status` for the initiative's interfaces. Give `specialist` (the class
name) and `initiative`, and either:
- `task` alone: cos makes the job folder with your task as its brief, and the specialist asks you
  for the inputs the class declares that the task doesn't give; or
- `job` (the folder name) for one you prepared: `brief.md` and `inputs.toml` (`[inputs]`, using
  the class manifest) in its specialist's `jobs/YYYY-MM-DD-<slug>/`. Relative file and folder
  inputs start at the job folder.
To write a home's interface instead, give `specialist`, `initiative` and `setup: true` only: it opens
the class's setup tab (`<class>-setup`). Only the manager may omit `initiative`, for a job under
`owner/specialists/` in the manager's space. The job name is the default tab, and the brief is the default first message. Do not use
`resume`, `folder` or `harness` for a new job.
Fix missing inputs yourself; if the interface or approval is missing, follow the refusal or
ask the manager. Never work around it with a manual launch. pi gets the selected skills only;
Claude Code adds them to its usual skills.

Where the agent starts:
- **an initiative with its own folder:** that folder. The brief is at `.manager/briefs/<topic>.md`.
- **one without:** its notes folder, `<this repo>/initiatives/<i>/`. The brief is at
  `briefs/<topic>.md`.
- **never this repo's root**: anything started there is a second manager.
- **never an initiative folder with an initiative manager** (a `mission.md` and `manager.toml` in
  `initiatives/<i>/`): anything started there is that initiative manager. Its workers start in the
  initiative's own folder.

**Starting an initiative starts its initiative manager as the first tab.** When the initiative has
one and its space doesn't exist yet, make the space with it first. When its `initiative.toml` has
a `manager` part, `start` (or `cos run <i> manager`) does all of it. Otherwise by hand, through
the initiative's launcher when it starts one: `folder` the initiative's own folder, `argv` the one
`core/bin/new-initiative-manager.py` prints (`claude --add-dir <initiatives/<i>/> --settings …`
and the hub's two arguments), `task` "Load the initiative-manager skill and follow its Starting
part."; then pass the hub's startup warning: `python3 core/lib/hub.py confirm <its terminal>`.
Other tabs come after it. Work for an initiative with an initiative manager goes to it
with the hub's `send` (kind `task` or `ticket`), not to an agent of your own. In mailbox and both
modes, this writes an `inbox/` file and wakes it. In log mode, work for an initiative manager that
is down waits in its queue; check `status` and start it if the work can't wait. Never type into an
initiative manager's tab yourself.

If the hub's `send` offers `file`, use the brief from step 2 for that hand-off: `kind: "task"`,
`file: "initiatives/<i>/briefs/<topic>.md"` (relative to the manager home), a short title and a
one-line summary in `body`. Ask the recipient to report back with `kind: "report"`, its report
in `file`, and the same brief path in `re`. `status` lists the task until that report is sent.
In `both` the mailbox is still written; in `log` it is not. Without `file` in the tool, send the
task as before.

Its space is named after the initiative. Look for it, then make a tab in it, or a new space:

```bash
herdr-app ls        # JSON: spaces (id, name), their tabs and terminals
herdr-app do tab.new   '{"space": "<space id>", "name": "<topic>", "folder": "<where>", "argv": ["claude"], "task": "Read <brief path> and follow it."}'
herdr-app do space.new '{"name": "<initiative>", "folder": "<where>", "tab": "<topic>", "argv": ["claude"], "task": "Read <brief path> and follow it."}'
```

- `argv` is how an agent starts there (the charter): `["claude"]`, or its launcher and its
  arguments, e.g. `["claude-shop", "--local"]`. When a launcher has envs (local, staging,
  production), always name one; default to local.
- `task` is its first message: one plain line, no newlines.
- Build the JSON with `python3 -c 'import json; print(json.dumps({...}))'` when a value holds
  quotes or spaces you aren't sure about.
- The window isn't open (`herdr-app status` fails)? Run `manager` once; it opens it.

## 4. Confirm, journal, tell

- `hc ls --json`: a `claude-code` or `pi` terminal whose `cwd` is where you started it, and whose `where` is
  `<initiative> / <topic>`. Note its address (`t7`).
- **Read its screen** after a few seconds (`hc read <t>`), and check its status in `hc ls`. Say it's
  working only when it is. `blocked` means it waits on a person: Claude Code's "do you trust this
  folder?" (the first time an agent runs in a folder), or a permission to edit or run something.
  Both are the owner's call: tell them in one line which tab asks, and for what. (The window has no
  Agents list: if it is still blocked after a minute, its hub raises it in Attention by itself.)
- Journal `HH:MM [<i>] opened <topic> (t7): <one line>`.
- Tell the owner in one line: which initiative, which tab, what it does, what it will come back
  with.

## Following it

- For delegated work, ask a worker with hub tools to call `progress` when it starts and reuse the
  returned job id for material milestones. Include the id in its report to you. Waiting or blocked
  work needs a `next_step` naming who acts and what wakes it. A done summary names the artifact
  and checks. Keep the job id with the callback note and handoff.
- Read `progress` by job id. After verifying a done result, record `acknowledged` with that id,
  a summary and, for the portfolio manager, the initiative. Relay changed risks, failures and asks.
  Skip a repeated summary the owner already saw. Queued, claimed and typed messages can still lack
  a receipt. Check the result before retrying an action.

- Read it with the hub's `read_agent` (without the hub: `hc read <t>`).
- **Don't wait for it by hand.** To hear when it stops working, call the hub's `notify_when` with
  `when: "agent_idle"`, its id as `target`, and in `note` what you will do then ("read its report
  and close it"); for its pull request's checks, `when: "checks_done"` with `owner/repo#12`. Then
  end your turn: one message from `hub` (kind `callback`) wakes you when it holds. Never `sleep`,
  loop in a shell, or `hc wait` to wait. Without the hub, `hc wait <t>` in the background is the
  fallback.
- Answer it or nudge it: the hub's `send` to its id. Only without the hub: `hc send <t> "<one line>"`
  (types the line and presses Enter).
- When it raises something for the owner (the hub's `raise`), their answer doesn't go to it: it
  comes to its initiative manager, or to you for an initiative without one, naming it. Relay it
  (the `attention-answer` skill).
- When its report or pull request has landed: link it from the TODO when you keep one (an
  initiative manager keeps none: its journal and `state.md`), tell the owner, and close
  the tab (`herdr-app do tab.close '{"id": "<tab id>", "confirmed": true}'`). No stale tabs.
