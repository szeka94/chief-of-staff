---
name: onboard-specialist
description: Onboard a specialist class into cos and customize its interface for an initiative or the owner. Use when creating a new specialist class, updating a class, onboarding a specialist to a home, or handling a suspended interface. Only for the manager; never for an initiative manager.
---

# Onboard a specialist

A specialist is a packaged kind of agent: **class + home interface -> instance**. The manager
owns class onboarding and every owner approval. Never bypass the onboarding record or run a
specialist whose interface check has not passed.

## 1. Create or update the class (`store/specialists/<name>/`)

Templates live in `core/templates/` (`specialist.toml`, `specialist-policy.json`,
`specialist-interface.toml`, `specialist-inputs.toml`) and worked examples in
`core/examples/specialists/` (`card` for `mode = "session"`, `stamp` for `mode = "skills"`).

A class folder holds:
- `specialist.toml`: `name` (matches folder name), `schema = 1`, `summary`, `mode` (`"session"` or
  `"skills"`), `skills`, and `[interface]` (`required`, `optional`, `check`, `check_timeout`, and
  `setup`: the class's own skill that writes a home's interface, when it needs one).
  Session classes also set `lifetime` (`"on-demand"` or `"standing"`), `mission`, `policy`,
  `path`, `owner_fields`, `outward`, `[inputs.*]`, `[mcp.*]`, and `[secrets]`, and `folder` when
  the class works through a tool of its own (a repo it uses and never develops): every session of
  the class, jobs and Set up alike, starts there, so the tool's own `CLAUDE.md`, skills and agents
  load. Its `.mcp.json` does not: declare a server the tool needs as an `[mcp.*]` slot.
- `mission.md` (session mode): system prompt for the instance. cos adds the interface, memory and
  job paths, and the rule for a step that needs the home's app running (ask the initiative manager
  with `send` and wait), so the mission need not repeat them.
- `skills/<skill>/SKILL.md`: class skills. Never put them under `.claude/skills/`.
- `policy.json` (session mode): `version = 1`, `allow`, `ask`, `deny`, `may_grant`. Write MCP
  rules against slot names (`mcp__<slot>__...`); cos rewrites them to bound servers at launch.
- `interface/README.md`: what a home must provide, written for the initiative manager.
- `check.py`: run with `cwd` = the class folder, `COS_INTERFACE` = the interface folder,
  `COS_SPECIALIST` = the class name, `COS_SPECIALIST_HOME` = `owner` or the initiative name.
  Exits 0 when the interface passes.
- `interface/sample/`: sample interface used by `dry-run`.
- `skills/<setup>/SKILL.md` (when a home must supply files), named by `[interface] setup`: the
  skill a setup tab follows to learn a home and write its interface. Write it for a session that
  starts where the class's jobs start (its `folder`, or the home's folder), with the class's
  mission and skills, and the home's folder, the interface path and the check command in its first
  message:
  what to look for in the home, what to ask the owner (one question at a time, with a default),
  which files to write (plain markdown where it can be), then run the check. It can write only the
  interface. The class's `card` example has one (`set-up-card`).

### Draft-then-approve for outward messages

Every outward message pattern in `outward` (for example `outward = ["mcp__*__send_*"]`) must be
covered by an `ask` or `deny` rule in `policy.json`; the manifest refuses to validate otherwise.
On pi, an `ask` rule stops the call with "needs the owner each time" and raises an Attention
item; the owner's click grants that exact call once. So the specialist drafts the message, asks,
and sends only the exact draft the owner approved.

Only propose moving a rule from `ask` to `allow` in `policy.json` after the owner has seen
enough approved drafts (check `policies/log.md` for the count). Changing `policy.json` changes
`class_sha` and requires the owner's approval again.

## 2. Dry run and approve the class into cos

```bash
python3 core/bin/specialist.py dry-run <name>
```

This checks the class against `interface/sample/` and prints the exact `decide` line to use.
The owner's approval lets **every** initiative use the class, so say so in the item. Raise an
`approve` Attention item with `options: ["Approve", "Not yet"]`, `decide` set to that
exact prompt (`Onboard <name> into cos (class <sha>)?`), and the class policy (`allow`, `ask`,
`deny`, `may_grant`), MCP slots (`[mcp.*]`), and declared secrets (`[secrets]`) in the item.

Only after the owner clicks `Approve`:

```bash
python3 core/bin/specialist.py approve <name> --attention <item-id>
```

## 3. A home's interface (initiative or owner)

Once the class is approved, every home can use it, as soon as it has what the class asks for and
the check passes there. A class that requires no files and no MCP bindings needs nothing more: the
first launch or `check` in a home writes its record.

**For an initiative `<i>` that needs an interface, when the class ships a setup skill:** the owner
clicks Set up in the window's list, or you (or its initiative manager) call
`open_agent(initiative=<i>, specialist=<name>, setup=true)`. Nothing else is needed: the setup
writes the interface and runs the check.

**For an initiative `<i>` that needs an interface, by hand:**
1. Write a brief in `initiatives/<i>/briefs/` asking the initiative manager to build
   `initiatives/<i>/specialists/<name>/interface/` per `store/specialists/<name>/interface/README.md`
   (required/optional files, `interface.toml` with `[mcp]` slot bindings and optional `[narrow]`
   `deny`, `ask`, or `only` — never `allow`), and run `check` when ready.
2. Record the brief's path, relative to the manager home, so status lines point to it:

```bash
python3 core/bin/specialist.py onboard <name> <i> --task initiatives/<i>/briefs/<topic>.md
```

3. Send the task to the initiative manager with `send`.

**For the owner (`owner/specialists/<name>/`):** prepare `owner/specialists/<name>/interface/`
(using `core/templates/specialist-interface.toml` as a guide) and run `check` yourself:

```bash
python3 core/bin/specialist.py check <name> owner
```

A passing check makes the class available there. **Only when the interface binds an MCP slot**
does `check` print a `decide` prompt (`Connect <name> to initiative <i>'s MCP servers (<slot> ->
<server>, …) (class <sha>, interface <sha>)?`, or `the owner's`). Raise an `approve` Attention
item with `options: ["Approve", "Not yet"]`, that exact `decide` line, the bound servers, any
`[narrow]` rules, and the check output. Only after the owner clicks `Approve`:

```bash
python3 core/bin/specialist.py approve <name> <i|owner> --attention <item-id>
```

## 4. Changes, suspensions, and standing specialists

- **Class changes:** editing any file covered by `class_sha` makes every instance unavailable
  until you re-run `dry-run`, get the owner's `Approve`, and each home re-runs `check`.
- **Interface changes:** re-running `specialist.py check <name> <i|owner>` updates the record and
  restores availability without a second owner approval, unless it changes an MCP binding.
- **Status and suspension:** `specialist.py list`, `specialist.py status <name> [i|owner]`, and
  `specialist.py suspend <name> <i|owner>`. The `specialist_health` source emits
  `specialist_suspended` and `specialist_back`.
- **Running jobs:** use `open_agent` with `specialist` and `initiative` (omit `initiative` for
  `owner/specialists/`): with `task` and no `job`, cos makes the job and the specialist asks for its
  inputs; with `job`, it runs one you prepared. `specialist.py open <i|owner> <name>` does the same
  from a shell or the window. `close_agent` archives the transcript and launch `manifest.json`
  under `transcripts/<job>/` for the manager only.
- **Standing specialists:** an approved `lifetime = "standing"` class appears as a part in
  `cos status`, `cos run`, `cos stop`, and `cos restart`, and can be a route leaf
  (`specialist.<i>.<name>`) in `signals/tree.py` inside its own initiative's branch only.
