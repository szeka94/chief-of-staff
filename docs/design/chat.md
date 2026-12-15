# Design: Chat, a real conversation window with the Manager and the initiative managers

A design record: what the chat window is, the `show` tool, the CLI behind the window, and the
decisions behind them. The guide (section 18) says how an owner switches it on.

## Status

Built as one feature in six packages (foundation, read side, write side, window, docs,
integration). The foundation, the reading commands, `say`, `install-mod` and the window are
specified here; the integration step reconciles this file with the code. Opening a real Herdr
window waits for the owner on a display. Nothing in this build was tried in a live window.

## Why

The owner talks to the Manager and to each initiative manager in a terminal tab each. That is
fine for typing, poor for reading: a table is a wall of text, a chart is not possible, and a
decision the agent wants is a line among many. Chat is a second face of an agent's existing
session, not a new messaging system. Each thread is drawn from that session's own transcript, and
anything the owner types goes into the agent's real terminal as a real turn. An agent can also
place a chart, a table, a file or an Attention item in its thread with one tool, `show`.

| In the window | Real source |
|---|---|
| Owner turns and the agent's replies | the session transcript (`core/lib/agent_read.py` reads Claude Code and pi) |
| Tool trace | tool calls in the transcript |
| Hub rows | `send` calls and received hub messages in the transcript |
| Rich blocks | `show` tool calls in the transcript |
| Decision cards | Attention items raised by that session (the `core/lib/attention.py` queue) |
| Team rail | the hub directory |
| Inbox rail | the Attention queue (`core/bin/attention.py list --json`) |
| Traffic rail | `message` entries in the bus log (`<home>/.signals/bus/log/`), when the home has one |

## What is decided

1. **Off by default.** `manager.toml` gets `[chat] enabled = true` to switch it on. With it off,
   the hub's tool list and every existing golden snapshot are byte-for-byte unchanged (rule 1 in
   `docs/design/vision.md`).
2. **No second message system.** The transcript is the record. `show` writes nothing; the call in
   the caller's own transcript is what the window reads. A thread is the manager or one initiative
   manager of this home, never a worker.
3. **The owner's words are the owner's.** `say` types into the thread's live terminal as a user
   turn. A hub message would arrive marked as coming from an agent, so it is not used.
4. **Decisions go the existing way.** The window answers Attention items through
   `core/bin/attention.py` with the panel token. There is no second decision path.
5. **Live never shows made-up data.** With no home pointer or chat off, the window says what is
   missing in one sentence. The scripted source exists only for the demo.
6. **Plumbing only in the repo.** No client content, names or sources; the made-up owner is Ann
   and the made-up initiatives are `shop`, `blog` and `acme`.

## The switch

`core/lib/chat/settings.py`: `enabled(home)` reads `[chat] enabled` from `<home>/manager.toml`.

```toml
[chat]
enabled = true
```

A missing file or key means off. A value that is not a boolean raises an error that names
`manager.toml`. The hub, on a bad value, leaves `show` off and the chat CLI reports the error.

## The `show` tool

`core/lib/hubtools/show.py`, name `show`, listed in `catalog.ORDER` after `attention`. Every role
gets it, only when chat is on. Its one argument is `blocks`: 1 to 8 blocks per call. Unknown keys
are refused, and control characters are stripped from every string.

Its description tells an agent when to use it: to show the owner data in their chat with you; use
`raise` when the owner has to decide or must not miss it; use `send` for other agents.

The schema is a discriminated union on `type`: `anyOf` of object variants, each with `type` as a
single-value enum. The handler's validation is authoritative. It returns one short line saying what
was shown (for example "shown in the owner's chat: text, a bar chart (Orders)") and writes nothing.
A refusal names the block and the problem in plain words ("block 2 (chart): ...") and is shown to
the calling agent.

| `type` | Fields | Limits |
|---|---|---|
| `md` | `text` | 1 to 8000 characters |
| `chart` | `kind` (`bars` or `line`), `title`, `unit` (optional), `data`: list of `{label, value}` | title up to 120, unit up to 12, label up to 40, value a finite number, 1 to 60 points |
| `table` | `title` (optional), `columns`: list of `{key, label, num?, pill?}`, `rows`: list of objects keyed by column key | title up to 120, 1 to 8 columns, 1 to 50 rows, cells strings or finite numbers up to 200 characters |
| `file` | `path`, `note` (optional) | an absolute path to an existing regular file, checked like Attention's `file` field; note up to 200 |
| `attention` | `id` | an Attention item the caller may see |

One example call for each block:

```json
{"blocks": [{"type": "md", "text": "Orders are up this week. Detail below."}]}
```

```json
{"blocks": [{"type": "chart", "kind": "bars", "title": "Orders", "unit": "orders",
             "data": [{"label": "Mon", "value": 12}, {"label": "Tue", "value": 18}]}]}
```

`kind: "line"` takes the same `data` list.

```json
{"blocks": [{"type": "table", "title": "Stock",
             "columns": [{"key": "item", "label": "Item"},
                         {"key": "left", "label": "Left", "num": true},
                         {"key": "state", "label": "State", "pill": true}],
             "rows": [{"item": "Sourdough", "left": 4, "state": "low"}]}]}
```

`num` right-aligns a column; `pill` draws its cells as small labels.

```json
{"blocks": [{"type": "file", "path": "/home/ann/shop/report.md", "note": "This week's report"}]}
```

```json
{"blocks": [{"type": "attention", "id": "<an Attention item id>"}]}
```

Blocks inside `raise` are not built: use `show` with an `attention` block, or `raise` alone.

## The CLI

`core/bin/chat.py` resolves the home like the other entries (`--home` before the command, else the
usual lookup), then runs the commands found by listing `core/lib/chat/commands/[a-z]*.py`. Each
module has `NAME`, `HELP`, `arguments(parser)` and `run(args, home)`, so a new command is one new
file. Every command prints one JSON object on stdout with `--json`, and plain text without it. An
error is exit code 1 and `{"error": "<plain words>"}`.

**The owner proof.** `--panel-token <token>` is checked with `attention.panel_ok`. It is the same
token the Attention panel uses, made by `install-mod`; an agent that cannot read it cannot be the
owner (see `docs/design/attention.md`, "The token, and its limits"). The window reads it the way
the Attention mod does. Commands marked *token* refuse, or return less, without it.

### `version`

`python3 core/bin/chat.py version --json` gives `{"version": 1, "enabled": true}` (`enabled` is
`false` with chat off).

### `threads`

`threads --json`:

```json
{"enabled": true,
 "threads": [{"id": "manager", "title": "Manager", "role": "manager", "initiative": "",
              "agent": "t1x2", "running": true, "status": "working", "space": "...", "tab": "...",
              "app": "claude-code", "session": "<uuid or ''>", "open": 0}],
 "team": [{"id": "t3a1", "role": "agent", "initiative": "shop", "tab": "...", "status": "idle"}]}
```

One thread for the manager and one per known initiative, running or not. A thread's `id` is
`manager` or the initiative's name. `status` is Herdr's (`working`, `blocked`, `idle`, `done`,
`unknown`, or `""` when not running). `open` counts the open Attention items raised in that
thread's scope. `team` is every agent in the hub directory.

### `read`

`read <thread> --json [--after <cursor>] [--limit N] [--panel-token T]`:

```json
{"thread": "manager", "session": "<uuid or ''>", "state": "running",
 "detail": "full", "cursor": "<opaque>", "reset": false,
 "events": [], "attention": []}
```

- `state` is `running`, `stopped` (no live agent) or `no-transcript` (live, but no readable record).
- `detail` is `full` with a valid token, else `clean`. In `clean`, tool arguments and hub message
  bodies are withheld exactly as `agent_read.render` withholds them.
- `cursor` is opaque. A first read returns the newest `--limit` events (default 200). When the
  session changed or the file shrank, `reset` is true and the events start over. Claude Code
  records are read from the offset; a pi record may be read whole.
- `events` are oldest first, each with `id` (stable within the session), `at` (ISO time or `""`)
  and a `type`:

| `type` | Other fields |
|---|---|
| `owner` | `text` |
| `assistant` | `text` (Markdown) |
| `step` | `call`, `tool`, `summary` (up to 200 characters; `""` in clean detail) |
| `step_result` | `call`, `status` (`ok`, `error` or `denied`), `why` |
| `hub_in` | `from`, `kind`, `title`, `body` (full detail only; not emitted in clean) |
| `hub_out` | `to`, `kind`, `title` (from a `send` call) |
| `blocks` | `call`, `blocks` (checked again with the rules above; an invalid call is a `step` only) |
| `notice` | `text` (a compaction, a session change) |

  The hub's own tools are told by name: `send` and `show` on the `cos` server become `hub_out` and
  `blocks`, not `step`.
- `attention` holds the open items raised by this thread's agent or session, each `{id, kind,
  initiative, title, about, decide, recommendation, options, questions, relay}`, sent whole on
  every read.

A thread id resolves only to the manager or an initiative manager of this home's directory. A
session or working folder that does not match the live agent's is refused, as `agent_read` does.

### `traffic` (token)

`traffic --json [--after <seq>] [--limit N] --panel-token T`:

```json
{"available": true, "reason": "", "cursor": 1234,
 "messages": [{"seq": 1, "at": "...", "from": "...", "to": "...", "kind": "...", "title": "..."}]}
```

`available` is `false` with a plain `reason` when the home has no bus log or the token is missing.

### `say` (token)

`say <thread> --text <text> --panel-token T --json` gives `{"sent": true}`, or exit 1 with
`{"sent": false, "reason": "..."}`. It types the text into that thread's live terminal as a real
user turn. It:

- refuses without a valid token, when chat is off, when the thread is not running, on empty text,
  or on text over 8000 characters;
- strips control characters, keeping newlines and tabs;
- on a Herdr refusal (a dialog is open, or the owner has an unfinished draft in that terminal)
  does not retry or queue: it reports the reason, and the window tells the owner;
- never sends keys and never answers a terminal dialog;
- takes its target from this home's hub directory, never from the caller beyond the thread id.

### `install-mod`

`install-mod [--check]` links `<herdr home>/mods/chat` to `<home>/core/herdr/chat`, with
`attention.py`'s rules: it never replaces a link or folder that is not ours, and it makes sure the
home pointer and the panel token exist. Only when asked: nothing installs the mod by itself except
the demo window.

## What the window shows

The mod is `core/herdr/chat/` (the earlier scripted preview, grown into the real one): one view,
two sources. `live` is the CLI above. `demo` is the scripted source the demo's tour opens, labelled
"demo: nothing was sent".

The live view has the thread list (Manager and the initiative managers, each with status and open
count), the timeline, the tool trace built from `step` and `step_result`, `hub_in` and `hub_out` as
compact rows, the blocks, Attention cards with the item's buttons (answered through `attention.py`
with the token), the composer (which calls `say`), the team rail, the inbox rail and the traffic
rail (hidden with its reason when unavailable). It refreshes when the transcript's folder changes,
with a timer as fallback, and keeps its cursor between reads.

| State | What the owner reads |
|---|---|
| Chat off, or no home pointer | One plain sentence saying what is missing. Nothing else, and never scripted data |
| Thread not running | "not running: start it from its space" |
| Thread `blocked` | "waiting on a prompt in its terminal", with an **Open terminal** button that selects its tab and does nothing else |
| `say` refused | The reason, and the draft stays in the composer |
| No readable record | The thread is shown without events, with that said |
| Traffic unavailable | The traffic rail is hidden, with its reason |
| Detail `clean` (no token) | Tool arguments and hub message bodies are not shown |

## What is not built

- Starting a stopped initiative manager from the window.
- Browsing earlier sessions.
- Voice.
- Token-by-token streaming: the window shows what the transcript holds.
- Blocks inside `raise`.
- Threads for worker agents.

## Verifying it

Each package leaves checks a reviewer can run in a minute. `$T` is the test command: from the
repo root, with the agent environment cleared,
`env $(env | cut -d= -f1 | grep -E '^(CLAUDE|HERDR_|HC_|MANAGER_HOME|COS_)' | sed 's/^/-u /') python3 -m pytest -q -p no:cacheprovider`.
The full suite is `core/tests`.

- **Foundation:** `$T core/tests/test_chat_blocks.py core/tests/test_chat_show.py core/tests/test_contract.py`.
  Every block type is accepted, every limit is refused with a message naming the block, the tool is
  absent with chat off and present with it on. `git diff --stat <base> -- core/tests/golden/hub-tools.json`
  prints nothing. `python3 core/bin/chat.py --home <tmp home> version --json` prints the JSON above.
- **Read side:** the reader runs over a Claude Code fixture and a pi fixture and the events match
  expected JSON; `--after` returns only the new events; a changed session gives `reset`; without a
  token the output has no tool arguments or hub bodies; `threads` against a stand-in Herdr lists
  the manager and each initiative, running or not; `traffic` reads a fixture bus log and is
  unavailable without one. A thread id never resolves to an agent or session of another
  initiative or outside this home.
- **Write side:** `say` with a valid token sends exactly one `send` to the right terminal with the
  cleaned text. Each refusal (no token, wrong token, chat off, not running, empty, too long, Herdr
  refusal) sends nothing and names its reason; it also sends nothing when the thread resolves to no
  terminal or to more than one. `install-mod` links, is idempotent and leaves a foreign link or
  folder alone.
- **Window:** `herdr-app check core/herdr/chat` passes. Node tests, run through pytest, render every
  event type and every block type from fixture JSON, click the composer and assert its one call,
  click an Attention option and assert the `attention.py` call, and show the off, not-running,
  blocked and refused states. The scripted source still passes the preview tests and the demo
  window tests pass.
- **Docs:** every command and JSON field here exists in the spec, and nothing private is named.
- **Integration:** the whole suite; the quality check (`python3 tools/quality/check.py`);
  `herdr-app check` on `chat`, `tour` and `attention`; and one end-to-end test that builds a
  fixture home, runs the real `chat.py read` and renders its output through the mod's live source
  under the Node stand-ins.

A test that cannot fail is not a check: for at least one test per package, break the code it
covers, see the test fail, and restore it.
