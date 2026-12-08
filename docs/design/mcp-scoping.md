# Design: scoped MCP servers

A design record. It covers how the manager keeps an MCP server that is signed in to one account
to the initiatives it belongs to, and keeps a client's account read only. The guide is section 16.

## Why

Some MCP servers serve one account per sign-in. The Slack MCP is the common case: one workspace
each. An owner with several accounts adds the same server several times under different names
(`slack-shop`, `slack-acme`), usually at user scope. Every Claude session on the machine then sees
every account, so an agent working on one client can read another client's data and write to it.
Two things are wanted:

1. **An initiative sees only its own accounts.** The manager sees all of them.
2. **A client's account can be read only, everywhere.** Nothing an agent does writes there, the
   manager's own sessions included.

It has to hold for every session an initiative starts: its initiative manager, the agents it
opens, the Attention assistant, and the ticket agents a repository's own skills start in worktrees
through the initiative's launcher. Those ticket agents never pass through this repo's code.

Most owners have none of this, so it is **strictly opt-in**. Nothing changes until a server is
listed, and nothing pushes an owner to list one: no recommendation and no news note. The guide, the
commented templates and this record are where an owner finds it.

## Decisions

**Any MCP server, by the name in its tool names.** Claude Code names a tool `mcp__<server>__<tool>`.
A server added with `claude mcp add` (user or project scope) is `<server>`, and a claude.ai
connector is `claude_ai_<Name>`, spaces as `_`. The config uses that same name, so the owner copies
it from a tool name and nothing in core knows about Slack except its preset. A call is matched to
the longest listed name it starts with (`mcp__<name>__`), so a name holding `__` still works.

**Names.** `manager.toml [scoped_mcp]` and `initiative.toml scoped_mcp = [...]`: the same word in
both files, so one finds the other. "Scoped" says what listing does: only a listed server is
scoped, and an unlisted one is left alone. `mcp` was the first choice, but `initiative.toml`
already has `mcp` for the servers an agent part loads (`[mcp.<name>]`), and the same word for "load
this" and "may use this" would be misread. `accounts` was the other choice, but it reads as
something wider than MCP. The code is `core/lib/mcp_scope.py` and `core/bin/mcp-guard.py`, and the
command is `cos mcp install`.

**Access, one line per server.** `manager.toml` is the flat TOML `flat_toml` reads (strings and
one-line string arrays, no inline tables), so each value is one of:

| Value | Meaning |
|---|---|
| `"all"` | every tool |
| `"read:<preset>"` | read only: the preset's read tools (`read:slack`) |
| `["get_contact", …]` | read only: exactly these tools, by their bare names |

The words are `"all"` and `"read"`, not `"write"` and `"read"`, because "write" sounds like
write-only, and "all" is what it does.

**Read only is an allowlist of exact names, never a guess.** "Anything but the known writes" would
let in a write tool the server adds later. A guess from the name (`get_`, `read_`, `list_`) would
let in `slack_get_file_upload_url`, which is the first step of posting a file. So a read server
names its read tools. A **preset** in core (`mcp_scope.PRESETS`) keeps the common case to one line.
It also knows the server's write tools, to hide them (below). Slack is the only preset. Another
server gets an explicit list.

**A line that can't be used fails closed for that server only.** Examples: `"read"` with no tools,
an unknown preset, an empty list, a tool written `mcp__…`. Every call to that server is refused,
everywhere, with the reason, and `cos check` prints it. The other scoped servers keep working.

**Who gets what.**

- **The manager's home** gets every scoped server, at its access.
- **An initiative** gets the servers in its `scoped_mcp` list, none without one. A name there that
  `[scoped_mcp]` doesn't list is a `cos check` problem. The hook ignores it: that server isn't
  scoped, so every session has it anyway.
- **A folder that is no one's** gets none of the scoped servers, the same rule as an initiative
  with no list. Examples: `~`, a scratch folder, an unrelated clone. A first version let such a
  folder read every Slack workspace. That doesn't generalise, because an `"all"` server has no
  read list. It also made a client's account the one thing readable from anywhere.
- **Any server not in `[scoped_mcp]`** is untouched, everywhere. With no `[scoped_mcp]`, the hook
  allows every call before it reads any initiative.

**Who a session is** comes from its folder (the hook's `cwd`), by the hub's own rule
(`hub.Folders`). That is the initiative's `folder`, its `repos`, or a git worktree of a repository
there, wherever the worktree is. Its notes folder, `initiatives/<i>/`, is its too: that is the
initiative manager's home. The manager's home is the manager's. The deepest folder wins, so a
notes folder inside the manager's home belongs to its initiative.

**A PreToolUse hook is the enforcement.** `core/bin/mcp-guard.py` is installed in the owner's
`~/.claude/settings.json` by `cos mcp install`, so it runs for every session on the machine,
however that session was started. Settings that a launcher passes can't cover the ticket agents a
repo's skills start; a user-level hook can.

- **Fail closed, never crash.** Some failures refuse every call that reaches the hook, with the
  reason: a `manager.toml` that can't be read (or is gone), an `initiative.toml` that can't be read
  (only the scoped servers' calls then), unreadable hook input, or an error in the hook. The hook
  never approves anything. A call it lets through goes on through the usual permission rules.
- **The matcher is derived from the config**, `^mcp__(<server>|<server>…)__`, so Claude Code never
  starts the hook for an unscoped server's tool, or for any other tool. `cos mcp install --check`
  compares the installed entry with the one the current config makes, so a server added to or
  removed from `[scoped_mcp]` shows as "not as it should be now" until the install runs again. A
  hook left behind after `[scoped_mcp]` was emptied shows too. Names are escaped for a JavaScript
  regex by hand (`re.escape` escapes `-`, which a JS `u`-mode regex refuses).
- **Cost.** One Python start per scoped call. It reads `manager.toml` and every `initiative.toml`,
  and for a worktree outside every folder it also asks git a few times. That is about 0.1 s at
  worst.

**Hiding, where the framework starts the session.** Some sessions get `--disallowedTools=` rules:
every agent part `cos run` starts (the initiative manager among them, and `cos restart`),
`open_agent`, and the Attention assistant. The rules are `mcp__<server>__*` for a scoped server not
in the list, and, for a read server with a preset, each of the preset's write tools. Claude Code
removes from the session's context any tool that a bare-name or bare-name-glob deny rule matches,
so the session never sees it. Rules from the command line combine with the settings' rules (a deny
anywhere wins). A read server with an explicit list hides nothing, because its other tools are not
known by name. The hook stays the enforcement there, and for a write tool a preset doesn't know.

- **`--disallowedTools`, not a generated `--settings` file.** A session takes one `--settings`, and
  a second one replaces the first. The initiative manager already gets its home's settings that
  way, as may a launcher.
- **`mcp__<server>__*`, not `mcp__<server>`.** Both match every tool of the server, but the docs
  promise removal from the context only for the bare-name-glob form.

**Install.** `cos mcp install` puts one hook entry in the settings and prints the diff. It replaces
an older copy of the guard and keeps everything else. `--check` exits 1 when the hook is missing,
doubled, or not what the current config would make. It refuses a settings file it can't parse. With
nothing scoped it installs nothing, and `--check` passes as long as no hook is left. Hooks in the
settings apply to sessions started after the change.

**What agents are told.** Each refusal carries its instruction: don't try another way, ask the
owner, or draft the write for the owner. Agents don't need to know about scoping before they are
refused, so there is no news note.

## The Slack preset

Taken from the Slack MCP's own tool list (`mcp__<server>__…` in a session that has it):

| Read (allowed on `read:slack`) | Writes (refused; hidden) |
|---|---|
| `slack_get_reactions` | `slack_add_list_comment`, `slack_add_list_record` |
| `slack_list_channel_members`, `slack_list_user_channels` | `slack_add_reaction` |
| `slack_read_canvas`, `slack_read_channel`, `slack_read_file` | `slack_get_file_upload_url`, `slack_complete_file_upload` |
| `slack_read_list`, `slack_read_list_comments` | `slack_create_canvas`, `slack_update_canvas` |
| `slack_read_thread`, `slack_read_user_profile` | `slack_create_conversation`, `slack_create_list` |
| `slack_search_channels`, `slack_search_emojis`, `slack_search_users` | `slack_schedule_message`, `slack_send_message`, `slack_send_message_draft` |
| `slack_search_public`, `slack_search_public_and_private` | `slack_update_list`, `slack_update_list_comment`, `slack_update_list_record` |

A server not yet signed in offers `authenticate` and `complete_authentication` instead. On a read
server those are refused too, so the owner signs in with `/mcp`.

## Limits

- The hook trusts the session's folder. An agent that changes folder can change who it is. This
  guards against mistakes, not against an agent set on getting round it.
- A server scoped after the install is guarded only once the install runs again; `--check` says so.
