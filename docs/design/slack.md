# Design: each initiative sees only its own Slack workspaces

A design record: how the manager keeps each session to its initiative's Slack workspaces, and a
client's workspace read only. The guide is section 16.

## Why

The Slack MCP serves one workspace per sign-in, so an owner with several workspaces adds the same
server several times under different names (`slack-shop`, `slack-acme-client`), at user scope.
Every Claude session on the machine then sees every workspace: an agent working on one client can
read another client's channels, and post in them. Two things are wanted:

1. **An initiative sees only its own workspaces.** The manager sees all of them.
2. **A client's workspace is read only, everywhere.** Nothing an agent does posts, reacts, drafts
   or edits there, the manager's own sessions included.

And it has to hold for every session an initiative starts: its initiative manager, the agents it
opens, the Attention assistant, and the ticket agents a repository's own skills start in worktrees
through the initiative's launcher, which never pass through this repo's code.

## Decisions

**Config in the manager's own files, the mechanism here.** `manager.toml [slack]` lists each
server and its mode, `read` or `write`; an initiative's `initiative.toml` has `slack = [...]`, none
when absent. The repo ships no workspace names.

**A PreToolUse hook is the enforcement.** `core/bin/slack-guard.py`, installed in the owner's
`~/.claude/settings.json` by `cos slack install`, so it runs for every session on the machine,
however it was started. Settings a launcher passes can't cover the ticket agents a repo's skills
start; a user-level hook can.

- **Who a session is** comes from its folder (the hook's `cwd`), by the hub's own rule
  (`hub.Folders`): the initiative's `folder`, its `repos`, or a git worktree of a repository there,
  wherever it is. Its notes folder, `initiatives/<i>/`, is its too (an initiative manager's home).
  The manager's home is the manager's. The deepest folder wins, so a notes folder inside the
  manager's home is its initiative's, and a manager's home inside an initiative's folder is still
  the manager's.
- **A folder that is no one's** reads every listed server, read only: an ad-hoc session can look
  something up, never post.
- **Read is an allowlist** of exact tool names (`slack.READ_TOOLS`), not "anything but the known
  writes": a write tool Slack adds later is refused until someone lists it. Exact, not by prefix:
  `slack_get_file_upload_url` starts like a read and is the first step of posting a file.
- **A Slack server not in `[slack]`** (any server with "slack" in its name) is refused everywhere,
  so a workspace added later is closed until the owner says how it may be used.
- **Fail closed, never crash.** A config that can't be read refuses every Slack call with the reason
  (a bad mode, a broken initiative.toml, no `[slack]`); an error in the hook does the same. It never
  approves anything: a call it lets through goes on through the usual permission rules.
- **The matcher** is `^mcp__.*[Ss][Ll][Aa][Cc][Kk]`, plus `^mcp__<name>__` for a listed server
  whose name has no "slack" in it. So non-Slack tools never start the hook, and `--check` notices
  when `[slack]` gained such a server since the install.
- **Cost.** One Python start per Slack call, reading `manager.toml` and every `initiative.toml`;
  a worktree outside every folder also asks git, a few calls. About 0.1 s at worst.

**Hiding, where the framework starts the session.** Every agent part `cos run` starts (the
initiative manager among them, and `cos restart`), `open_agent`, and the Attention assistant get
`--disallowedTools=` rules: `mcp__<server>__*` for a server not in the list, and each known write
tool of a read server (`slack.WRITE_TOOLS`). Claude Code removes a tool a bare-name or bare-name-glob
deny rule matches from the session's context, so the session never sees it, and rules from the
command line combine with the settings' (a deny anywhere wins). The hook stays the enforcement:
a write tool not yet in `WRITE_TOOLS` is still listed, and refused when called.

- **`--disallowedTools`, not a generated `--settings` file.** A session takes one `--settings`; a
  second replaces the first, and the initiative manager already gets its home's settings that way
  (as may a launcher). The command-line rules are the same deny rules and add to them.
- **`mcp__<server>__*`, not `mcp__<server>`.** Both match every tool of the server; the docs promise
  removal from the context for the bare-name glob form.

**Install.** `cos slack install` puts one hook entry in the settings (replacing an older copy of the
guard, keeping everything else) and prints the diff; `--check` exits 1 when it is missing, doubled,
or not as the current config would make it. It refuses a settings file it can't parse, and a
manager without `[slack]`. Hooks in the settings apply to sessions started after the change.

## The read tools

Taken from the Slack MCP's own tool list (`mcp__<server>__…` in a session that has it):

| Read (allowed on a read server) | Writes (refused; hidden) |
|---|---|
| `slack_get_reactions` | `slack_add_list_comment`, `slack_add_list_record` |
| `slack_list_channel_members`, `slack_list_user_channels` | `slack_add_reaction` |
| `slack_read_canvas`, `slack_read_channel`, `slack_read_file` | `slack_get_file_upload_url`, `slack_complete_file_upload` |
| `slack_read_list`, `slack_read_list_comments` | `slack_create_canvas`, `slack_update_canvas` |
| `slack_read_thread`, `slack_read_user_profile` | `slack_create_conversation`, `slack_create_list` |
| `slack_search_channels`, `slack_search_emojis`, `slack_search_users` | `slack_schedule_message`, `slack_send_message`, `slack_send_message_draft` |
| `slack_search_public`, `slack_search_public_and_private` | `slack_update_list`, `slack_update_list_comment`, `slack_update_list_record` |

A server not yet signed in offers `authenticate` and `complete_authentication` instead; on a read
server those are refused too, so the owner signs in with `/mcp`.

## Limits

- The hook trusts the session's folder. An agent that changes folder can change who it is; it is a
  guard against mistakes, not against an agent set on getting round it.
- A Slack server whose name has no "slack" in it is guarded only once it is in `[slack]` and the
  hook was installed again (`--check` says so).
