# Design: Chat with agents in Herdr

A design record: what the chat window is, the `show` tool, the CLI behind the window, and the
decisions behind them. The guide (section 18) says how an owner switches it on.

## Status

Built, off by default. The switch, the `show` tool, the chat CLI (`version`, `threads`, `dock`, `read`,
`traffic`, `say`, `slash`, `voice`, `install-mod`) and the window are in the code, and this file says what they do.
The window is tested under Node stand-ins for Herdr, including one end-to-end test that runs the
real CLI over real session records (see "Verifying it"). In a real Herdr it has been opened only in
the demo's own window, with chat switched on in the demo home: the thread list, a thread read from
its session record, the off sentence and the scripted source were seen there. Sending from the
composer and answering a card have not been tried in a real window: those wait for the owner. Voice
has been used in a real window with a microphone and a real key; its tests use stand-in recorders and
a mocked API.

## Why

The owner talks to the Manager and to each initiative manager in a terminal tab each. That is
fine for typing, poor for reading: a table is a wall of text, a chart is not possible, and a
decision the agent wants is a line among many. Chat is a second face of an agent's existing
session, not a new messaging system. Each thread is drawn from that session's own transcript, and
anything the owner types goes into the agent's real terminal as a real turn. An agent can also
place a chart, a table, a file or an Attention item in its thread with one tool, `show`.

| In the window | Real source |
|---|---|
| Owner turns and the agent's replies | the session transcript (`core/lib/agent_read.py` reads Claude Code, pi and Codex) |
| Tool trace | tool calls in the transcript |
| Hub rows | `send` calls and received hub messages in the transcript |
| Rich blocks | `show` tool calls in the transcript |
| Decision cards | Attention items raised by that session (the `core/lib/attention.py` queue) |
| Team rail | the hub directory |
| Inbox rail | the Attention queue (`core/bin/attention.py list --json`) |
| Traffic rail | `message` entries in the bus log (`<home>/.signals/bus/log/`), when the home has one |

A Codex thread uses the same timeline as the other harnesses. The adapter checks the
session and folder on every read. A `cx3` cursor records the byte offset and, when needed,
the event within a row. A request can run several tools. Its activity indicator disappears
when the request ends. Each completed tool contributes one expandable step with its name,
duration when available and outcome. Arguments, output, patches and reasoning stay out of
the trace. A worker keeps its terminal tab and can be followed through `read_agent`.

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

Voice in the composer has switches of its own, all off by default (`settings.voice(home)`):

```toml
[chat]
voice = true                  # the microphone and read-aloud; needs chat on too
voice_send = false            # true: what was heard is sent at once, not left in the box
voice_key_path = "/"          # the secrets manager's folder holding COS_VOICE_OPENAI_API_KEY
voice_key_fallback = ""       # another key to try, "/folder/NAME", when that one is missing
```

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
{"blocks": [{"type": "file", "path": "/srv/shop/report.md", "note": "This week's report"}]}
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

**The owner proof.** The window shows the CLI that the owner is at it with one of two secrets
from Herdr's home, each 32 random bytes in a mode-600 file that `install-mod` makes
(`core/lib/chat/owner.py`):

- The panel's token (`cos-panel-token`, the Attention panel's), as `--panel-token`: `say`, and the
  window's answers through `attention.py`. It is on a command line only for the moment of an
  owner's click.
- The read token (`cos-chat-read-token`): `read` with the conversation, and `traffic`. The window
  uses it on every read while it is open (every few seconds when the manager is working), so it
  never goes on a command line, where anything listing processes as the owner's Unix user would
  see it all day. The window runs the CLI through one fixed `sh` line that opens the token's file
  as the CLI's stdin (`sh -c 'exec "$@" < "$0"' <token file> python3 chat.py … --read-token-stdin`),
  and the CLI takes the first line of stdin. A token given as an argument is refused. It unlocks
  reading and nothing else: no `say`, no answer.

Both are compared with files in one Herdr home: the one `install-mod` linked the window into, which
it records in the manager's home (`.signals/chat-herdr-home`, per machine and never committed).
Never with a folder the caller's environment names: a caller whose place has another Herdr home
(another `HERDR_APP_HOME`, or `HOME`) is refused, so a token file made up in another folder never
counts. An agent that cannot read the files cannot be the owner (see `docs/design/attention.md`,
"The token, and its limits", for what that does and doesn't prove). The pi gate denies agents both
files by name. Claude Code agents are denied them only by deny rules the owner writes in their own
settings, by hand, before switching chat on (`docs/GUIDE.md`, section 18): nothing here sets or
checks those rules. Commands marked *token* refuse, or return less, without theirs.

### `version`

`python3 core/bin/chat.py version --json` gives `{"version": 6, "enabled": true, "voice": {"enabled":
false, "send": false}}` (`enabled` is `false` with chat off; a `[chat] enabled` that is not a boolean
is an error). The window shows a microphone only when `voice.enabled` is true, so an older CLI
without `voice` means no microphone, not an error. The window checks
`version` against its own and stops with one sentence when they differ. Version 2 added `slash`;
version 3 the voice helper's calls (`serve`, `wait`). Version 4 adds the bound transcript path
to authorized reads and a work snapshot to traffic. Upgrade the CLI and the mod together. With voice on, `voice` also has `python`, the
CLI's own interpreter: the window runs the voice calls with it, without a launcher in between.

With chat off, `threads` answers `{"enabled": false, "threads": [], "team": []}` without asking
Herdr, `traffic` is unavailable with that reason, and `read`, `say` and `install-mod --check` say
it is off and exit 1.

### `threads`

`threads --json`:

```json
{"enabled": true,
 "threads": [{"id": "manager", "title": "Manager", "role": "manager", "initiative": "",
              "agent": "t1x2", "running": true, "status": "working", "space": "...", "tab": "...",
              "tab_id": "...", "app": "claude-code", "session": "<uuid or ''>", "open": 0}],
 "team": [{"id": "t3a1", "role": "agent", "initiative": "shop", "tab": "...", "status": "idle"}]}
```

One thread for the manager and one per known initiative, running or not, the manager first and
the initiatives in name order. A thread's `id` is `manager` or the initiative's name; its `title`
is "Manager" or that name. `status` is Herdr's (`working`, `blocked`, `idle`, `done`, `unknown`, or
`""` when not running). `space` and `tab` are names: where the agent runs, or, when it is not
running, where it would (the manager's space and tab, or the initiative's space and its manager
part's tab). `tab_id` is Herdr's id of the live agent's tab, `""` when it is not running: the
window's **Open terminal** selects it. `session` is the live session's id; a pi session counts only
when the hub's bridge agrees on it. `open` counts the open Attention items in that thread's scope
(`attention.scope_of`), so it includes items the initiative's workers raised. `team` is every agent
in the hub directory.

After those threads, the list includes live worker and ad hoc conversations with a trusted session
binding. Each has `kind: "session"`, the current `space_id`, and a key of the form
`agent:<terminal-address>:<harness>:<session-id>`. Pass that key as returned by `threads`. The Team
row includes `thread` when Chat can open it or `chat_unavailable` with the reason. The key must
still match the live terminal for each read and send. Two terminals in one working folder have
independent keys. An old key returns `stopped` with an empty timeline after the terminal exits or
the binding changes. A worker thread shows Attention items raised by that terminal in that
session.

### `read`

`read <thread> --json [--after <cursor>] [--limit N] [--read-token-stdin]`:

```json
{"thread": "manager", "session": "<uuid or ''>", "state": "running",
 "detail": "full", "cursor": "<opaque>", "reset": false, "folder": "<the record's folder or ''>",
 "events": [], "attention": []}
```

- `state` is `running`, `stopped` (no live agent) or `no-transcript` (live, but no readable record).
- `detail` is `full` with the window's read token on stdin. Without it, or with a wrong one, it
  is `none`: the read gives the thread's `state` (`running` for a live agent, whose record isn't
  looked at) and nothing of its conversation: no `session`, `cursor` or `folder`, no events and no
  Attention items. The conversation is the owner's, and an agent may read another's only as far as the hub's
  `read_agent` lets it (never a worker, nor an initiative manager outside its initiative), so the
  CLI is no wider door.
- `cursor` is opaque: pass back what the last read returned. A first read returns the newest
  `--limit` events (default 200, at most 1000). When the session changed or the file no longer
  continues the cursor, `reset` is true and the events start over; a new session also adds a
  notice, unless it opens with its own `/clear`. The thread follows its agent's `cos.session`
  label, which the hub moves on `/clear` and `/resume` (GUIDE, "The cos hub"). Claude Code records are read from a byte offset (a first read looks back at most 32 MiB,
  a later one reads at most 8 MiB); a pi record is read whole.
- `folder` is the folder of the session record, `""` when there is none. The window watches it.
  `transcript` is the full path of a successfully read record. It is omitted on state-only reads.
  A watch can then ignore writes to other transcripts in the same folder.
- `events` are oldest first, each with `id` (stable within the session), `at` (ISO time or `""`)
  and a `type`:

| `type` | Other fields |
|---|---|
| `owner` | `text` |
| `assistant` | `text` (Markdown) |
| `step` | `call`, `tool`, `summary` (up to 200 characters) |
| `step_result` | `call`, `status` (`ok`, `error` or `denied`), `why` (for every call, `send` and `show` too) |
| `hub_in` | `from`, `kind`, `title`, `body` |
| `hub_out` | `call`, `to`, `kind`, `title`, `body` (from a `send` call: what was sent) |
| `blocks` | `call`, `blocks` (checked again with the rules above; an invalid call is a `step` only) |
| `notice` | `text` (a compaction, a session change), `kind`; a slash command has `kind` `command` and `command` (`/clear`, `/model`, a skill's name) |

  A slash command run in the terminal is recorded as a row of `<command-name>` tags, not the
  owner's words: it is a quiet notice ("Conversation cleared", "Ran /model"), and the window
  settles the message it sent with that command, the oldest one whose first word it is, even one
  the new session `/clear` started had marked receipt unconfirmed.

  An event's `id` is the record entry's id and its place in the entry, so it stays the same
  across reads. Text is cut at 20000 characters, a hub message's body at 8000.

  The hub's own tools are told by name: `send` and `show` on the `cos` server (Claude Code calls
  them `mcp__cos__send` and `mcp__cos__show`, pi `cos_send` and `cos_show`) become `hub_out` and
  `blocks`, not `step`. A `send` or `show` the hub refused is followed by its `step_result` with
  status `error`, which the window shows ("not sent"). A recorded `show` call is checked again as
  the tool checks it, with the thread's role: a file that is gone since, an item the thread may not
  see, or any block that doesn't check out turns it back into a step. Text in blocks loses control
  characters, lone surrogates and bidirectional overrides, as everything else read does.
- `attention` holds the open items this thread raised, each `{id, kind, initiative, title, about,
  decide, recommendation, file, created, updated, options, questions, relay, panel_only}`, sent whole
  on every read, oldest raised first (by `created`, else `updated`). The window draws each card at its
  raise time among the rows, with its date and time; one raised before the first row read goes
  first, and one with no time last.
  `panel_only` (the name is older than the behaviour) is true for an item whose answer allows or
  runs a call: a permission prompt (relayed from Claude Code, or a pi permission request) and an
  item that runs a command when approved. The window reads such an item with `attention.py show`
  and draws the exact call on its card (the item's body, or the command and what approving allows)
  before it offers any answer. A click reads the item again and answers only if the call is still
  the one drawn, else it draws the new call. The answer goes with the panel's token, and a command
  goes with the revision drawn, so it is the owner's click exactly as in the Attention panel: a
  relayed prompt's answer becomes the verdict its hub gives the prompt. Questions and written
  answers are answered on the card too (pills, a box, Submit or Send), with the panel's payload. An
  item belongs to a thread when it was raised in the thread's role (the manager; or an initiative
  manager of that initiative), or in its live session; so items an earlier session raised still
  show, also when the thread is stopped.

A thread id resolves only to the manager or an initiative manager of this home's directory, read
from this home's place. A session or working folder that does not match the live agent's is
refused, as `agent_read` does. With chat off, `read` is an error.

### `traffic` (token)

`traffic --json [--after <seq>] [--limit N] --read-token-stdin`:

```json
{"available": true, "reason": "", "cursor": 1234,
 "messages": [{"seq": 1, "at": "...", "from": "...", "to": "...", "kind": "...", "title": "..."}]}
```

Messages come oldest first, without their bodies. `from` is the sender's agent id, `at` the time
in UTC. `available` is `false` with a plain `reason` when chat is off, the token is missing or
wrong, or the home has no bus log. The response also carries `work` (the latest progress
row per job, up to 40) and `work_error` (empty on success). Work and traffic share the read
token but are fetched independently. An authorized window can show work without a bus log.
The panel displays up to ten rows. Each row has a job id and an event sequence so the window
can mark changes since the panel was last closed, including two updates in the same second.

### `say` (token)

`say <thread> --text=<text> --panel-token=T --json` gives `{"sent": true}`, or exit 1 with
`{"sent": false, "reason": "..."}`. It types the text into that thread's live terminal as a real
user turn. Give the text as `--text=<text>`: as a separate word, a text starting with `-` would be
read as an option. It:

- refuses without a valid token, when chat is off, outside a manager's home, when the thread is not
  running, on empty text, or on text over 8000 characters;
- refuses when more than one terminal answers as the thread (it names them), and when the thread's
  terminal is waiting on a prompt (Herdr's `blocked`), so the text can never land in a dialog;
- strips control characters, keeping newlines and tabs, and trims the text; a text that starts
  with `-` goes in after one space, so `hc` can't read it as an option;
- goes in whether the agent is idle or at work: Claude Code takes text typed mid-turn in, so a
  busy agent never fails a send;
- waits while someone has unsent text in that terminal: `hc send` holds the text until they send
  or clear it, at most a minute after their last key, then types it in after it. `say` gives hc
  75 s for that (`SEND_TIMEOUT`, past hc's 60 s hold; every other Herdr call gets 30 s) and the
  window gives `say` 90 s, so the hold never turns into a failure;
- on a Herdr refusal does not retry or queue: it reports the reason, and the window tells the
  owner. Each cause has its own: a dialog that opened before the text went in ("answer it there,
  then send again"), someone still typing there past the hold ("send or clear it there, then send
  again"), or hc's own words for anything else;
- never sends keys and never answers a terminal dialog;
- takes its target from this home's hub directory, never from the caller beyond the thread id.

For a worker or ad hoc chat, `say` checks the foreground harness, its current binding and the
working folder again on the final `hc get`, before passing the message to `hc send`. Herdr can
guard delivery on idle or working status. It has no atomic check of the conversation ID at the
moment the text is pasted. A conversation switch after the final check, including while Herdr
holds the message for a draft, can still race with delivery.

### `slash`

`slash <thread> --json` gives `{"thread", "app", "source", "commands": [{"name", "about", "kind"}]}`:
what that thread's agent can run with a slash command, for the composer's list. `kind` is
`command` (the harness's own) or `skill`. A thread that isn't running has `"source": "none"` and no
commands. No token: of the session record it reads only the skill list, never the conversation.

- **Skills.** Claude Code writes the skills it gave a session into the record as `skill_listing`
  rows: the first one whole, later ones adding (a skill made mid-session), and a whole one again
  after a compaction. The last whole list and what was added after it are the skills
  (`"source": "session"`). That list already counts every plugin that is on, from the owner's,
  the project's or the launcher's settings, and the skills of the account, so nothing here works
  out which plugins are enabled. A record without one (a session that hasn't had a turn yet) and a
  pi session give the skills in the folders the harness reads (`"source": "folders"`): the agent's
  folder's `.claude/skills`, the home's for an initiative manager (it is started with
  `--add-dir <home>`), and the owner's `~/.claude/skills` (for pi only with `[pi] user_skills`,
  as the stand-in passes them). The description is the skill's own, on one line, cut at 200
  characters. Claude Code runs a skill as `/<name>` (a plugin's as `/<plugin>:<name>`), pi as
  `/skill:<name>`. The agent's own skills come first, then the plugins', each by name.
- **Commands.** A fixed list for each harness, of the commands that do their work without a dialog
  in the terminal, since the window never answers one: `/clear`, `/compact`, `/model`, `/context`,
  `/cost`, `/btw` and `/add-dir` for Claude Code; `/new`, `/compact`, `/model`, `/thinking`, `/name`,
  `/session` and `/reload` for pi. Any other command still runs when typed: the list only offers.
- It costs one pass over the record that parses only the lines holding `"skill_listing"` (about
  30 ms on a 40 MB record), so it keeps no cache: the window asks each time its list opens.

### `voice`

A Herdr mod can't use a microphone or a speaker, so the CLI does both (`core/lib/chat/voice/`). The
work is done by a helper, one process per home, that `chat.py voice` reaches over a Unix socket in
the owner's runtime folder (mode 0700; the helper also checks the caller is the same user). A call
that finds no helper starts one.

- `voice serve --json` starts the helper, which fetches the key into its memory. The window calls it
  when it connects with voice on, so a press records without waiting for the secrets manager.
- `voice start --json` starts the first recorder that opens a microphone (`pw-record`, `parecord`,
  `arecord`, then `ffmpeg`; one that ends without a sound is skipped, with its reason kept for the
  error) and answers the state at once. The recorder pipes 24 kHz mono PCM into the helper's memory;
  nothing is written to disk. While it records, the sound goes to OpenAI's realtime transcription
  (`gpt-4o-transcribe`, the language detected), which cuts it at pauses and sends each part's words
  back while the owner is still talking. A recording stops itself at 180 s.
- `voice stop --json` ends the recording: the rest is committed and its words come in, usually
  under a second later. When the realtime session could not be had or broke, the whole recording is
  sent to the transcription endpoint instead. Under 0.3 s is refused before anything is sent.
- `voice wait --after=N --json` answers the state once its version passes N, or after 6 s:
  `{version, run, phase, text, error, seconds, latency_ms, max_seconds, send}`, `phase` being
  `idle`, `recording`, `transcribing`, `done` or `error`. The window follows a recording with it.
- `voice cancel --json` ends the recording and drops its sound and words.
- `voice speak --text=T --json` reads a reply aloud (`gpt-4o-mini-tts`, played with `paplay`,
  `pw-play`, `aplay`, `mpv` or `ffplay`) when its speakable text is at most 600 characters, and
  returns when it ends; `voice hush --json` stops it, and so does `voice start`.

All but `cancel` and `hush` refuse unless `[chat] enabled` and `voice` are both on, and with voice
off they end the helper and the key with it. The helper also ends after an hour unused, and a
settings change applies at the next key fetch. The key is read from the owner's secrets manager only
(`secret.get`), into the helper's memory and from there into a request's header: never an argument,
a file or a log. Errors are plain words: no recorder, no microphone (with the recorder's reason), no
key (naming the key to create), no login session (the manager has been told), OpenAI refusing the
key, out of credit, down, or unreachable. A refused key's message from OpenAI is never shown: it
quotes part of the key. The sound is dropped once its text is in, the text two minutes after that,
and nothing heard or said is logged.

What it costs: the sound leaves the machine as it is recorded, not at the end, so discarding a
recording drops its text but not what OpenAI already received. Each part between pauses is
transcribed on its own, with less context than the whole recording would have, so a language
other than English can come out a little worse where the owner pauses.

The window (`core/herdr/chat/voice.js`) records only when the owner clicks the microphone or presses
Ctrl+I, and shows "Recording" the moment they do, before the helper answers. The words so far show
beside the clock. Ctrl+I or the check ends it: the box is back with the words in it after what was
typed, the last ones streaming in, for a glance and Enter, or they are sent with `voice_send`. Esc
or the x discards it. The note under the box says how long was heard and how long after the stop all
the words were in, or the error; words that came before an error stay in the box. Read-aloud is the
speaker button beside the microphone, off until the owner turns it on and kept by the window: it
reads a new reply of the thread shown once it has not changed for 4 seconds and has no tool call
still out, never what was there before. The window reads `version` again every 30 seconds, so
switching voice on or off, or `voice_send`, applies without reloading it.

### `install-mod`

`install-mod [--check] [--json]` links `<herdr home>/mods/chat` to `<home>/core/herdr/chat`, with
`attention.py`'s rules: it never replaces a link or folder that is not a chat mod (a link to
another checkout's chat mod is replaced), it sets the link's time so Herdr reloads the mod, and it
makes the panel token and the read token. It records this Herdr home as the window's in the
manager's home (see "The owner proof"). That record is written once. `install-mod` needs no token,
so run for another Herdr home it refuses before it links or writes anything, there or here: else a
caller could point the record at a folder holding token files of its own. Moving the window is the
owner's: delete `<home>/.signals/chat-herdr-home`, then run `install-mod` again. A record that
can't be read or doesn't name one folder stops it the same way. (The first `install-mod` in a home
is the one that counts, so run it yourself after switching chat on; a later one from elsewhere
tells you which folder is recorded.) It writes the `cos-home` pointer only when there is none.
The Attention panel reads that pointer too, so when it names another home, or the Attention panel
runs from another home, `install-mod` refuses and changes nothing. It runs only in a manager's
home, and only when asked: nothing installs the mod by itself except the demo window.

It answers `{"link", "target", "changed"}`. With `--check` it changes nothing and answers
`{"link", "target", "installed", "ours", "pointer_problem", "owner_problem", "enabled", "ok"}`,
exiting 1 unless everything is right, chat being on included. `owner_problem` says, in plain
words, why the window's secrets wouldn't count (no Herdr home recorded, another one recorded, or
the read token missing), `""` when they would.

## What the window shows

The mod is `core/herdr/chat/` (the earlier scripted preview, grown into the real one): one view,
two sources. `live.js` is the CLI above. `demo.js` is the scripted source the demo's tour opens
(props `{"source": "demo"}`), labelled "Preview · demo replies, not connected"; what it pretends
to send says "Demo: nothing was sent."

The home is the one Herdr's `cos-home` file names; with none, the live source says so and stops.
## Where it shows: in the space's view, or docked by hand

With chat on, the manager and initiative manager chats appear in their space views. Starts build
those views. Worker and ad hoc conversations open in their own tabs through **Team**. Click the
agent's row to open its chat, or use its live terminal address from `hc ls --json`:

```sh
python3 core/bin/chat.py dock --terminal t7 --focus
```

Run it from the manager home, or pass that home with `--home` before `dock`. From a shell with
`HC_TERMINAL_ID` set, pass `--terminal "$HC_TERMINAL_ID"`. The address is looked up in this home's
Herdr place. You can also use `dock <thread-id> --focus` with the exact ID returned by `threads`.
The chat's **Open terminal** selects the live tab and focuses that terminal's pane. Worker chats
have their own file viewer split. The space dashboard's **Chat | Terminal** switch still belongs to
its manager or initiative manager. Returning to a chat focuses its composer. In Attention, Ctrl+Tab
and Ctrl+Shift+Tab select a dashboard chat before switching to its underlying tab so the terminal
stays out of the transition.

A sent message appears at once in the conversation while the CLI hands it to the terminal. The
status under the message shows if a terminal draft holds it or the agent has yet to take it in.
A refused send preserves the original message and any draft you have started in the meantime.

For workers and ad hoc agents, Chat requires a live Claude Code, Codex or Pi terminal with a
`cos.session` binding. The Pi bridge must agree, and any Claude Code SessionStart record for the
terminal must agree. Codex workers launched or resumed by COS get their binding from the launch
registration and need a verified rollout before sending. Chat has no native Codex conversation ID beyond that binding, so a change made
inside Codex that leaves the label stale is invisible to Chat. Start or resume the worker through
COS to refresh it before using Chat again. A standalone session without a trusted binding is
unavailable in Team, even if a transcript exists in the same folder. There is no bind-by-path or
bind-by-transcript command. If the binding exists but the transcript cannot be validated, the
chat shows that it cannot read the conversation. To remove an old worker chat, close its tab or
use `dock <thread-id> --undock`.

For a manager thread docked by hand (`chat.py dock <thread> [--focus]`, `core/lib/chat/dock.py`), a thread's space has
a tab named `chat` whose only pane is the mod, with props `{"thread": "<id>"}` (Herdr's `tab.new
{mod, props}`), right after the agent's own tab; the agent's terminal stays in that tab. Docking
again finds the tab by its name. `cos stop` of some parts keeps the chat tab while the initiative
manager stays; stopping the initiative manager sweeps it with the space's other leftovers.

Docked, the view shows its own thread only: no thread list. **Open terminal** in its header runs
`tab.select` on the thread's `tab_id`. Picking another thread (an inbox item) selects that
thread's own chat tab, or its agent's tab when it has none, and leaves this one as it is. Without
a `thread` prop the view lists every thread, as before.

**In a view** (docs/design/views.md): a space with a view shows its chat as the slot's chat face, a
layout block with props `{"thread": "<id>", "face": true}`. It draws no header of its own: the row
over it (core/herdr/space-view) has the agent's name, its status, [Chat | Terminal] and the team
button, which opens the chat's panel through the shared `space-view.team`. A file it shows (View, an
image) goes in the view's viewer, beside the slot (`chat.py view --overlay`), instead of splitting a
pane. `chat.py dock <thread> --undock` takes away what an earlier release docked: the chat tab, and a
chat pane zoomed over the agent's terminal. `Herdr.panes(tab)` reads a tab's panes, mod panes too,
from the core's layout document (`herdr-app ls` lists only terminals).

Why not a pane in the agent's tab: Attention opens discussion panes beside an agent's terminal and
moves terminals between tabs. A chat pane zoomed over the terminal would hide those, and a restart
closes and reopens the agent's tab. The slot holds the chat beside Herdr's drawing of the tab, so it
stays out of both, and the agent's tab keeps one pane, its terminal.

There is no palette entry and no `mod.open` window: `mod.json` declares neither. The demo tour's
**Chat (demo)** button still opens the scripted one as a window through `openOverlay`, with its
props.

The live view has the thread list (Manager and the initiative managers, each with status and open
count), the timeline, the tool trace built from `step` and `step_result`, `hub_in` and `hub_out` as
message cards, the blocks, Attention cards with the item's buttons, the composer (which calls `say`
once and never retries, and offers the agent's commands and skills on "/"), the team rail, the inbox rail (clicking an item opens its thread) and the
traffic rail (hidden with its reason when unavailable).

- **Cards.** An option is answered through `attention.py show`, then `attention.py answer <id>
  --data {"choice": ...} --panel-token=T`, as the Attention panel does. A permission prompt
  (relayed from Claude Code, or a pi permission request) and an item that runs a command when
  approved get no buttons, here or where an agent placed the item with `show`: a card doesn't show
  the call it would approve, and its title and text are the agent's own words. The window checks
  `attention.py show` again before any answer and refuses those. An item that asks questions and
  one that needs a written answer are answered in the Attention panel too; so is any answer when
  the panel's token is missing.
- **A card's box keeps the keyboard.** Keys that reach the pane with no box taking them go to the
  composer, except while a card's box has focus: its keys are its own, Enter sends the card, Esc
  goes back to the composer, and an answered card hands the keyboard back. Send with the box empty
  says so on the card and sends nothing. An error with neither options nor questions has no box:
  **Done** answers it with no note (the CLI records "Done.") and **Dismiss** drops it.
- **Hub rows.** A message in and a message out are the same card, in the other end's initiative
  colour, with a direction marker (↓ received, ↑ sent), who it is from or to by name, and its kind.
  It shows the title and the body's first four lines (at most 320 characters); a longer one opens
  to its whole body on a click of the card or **Show all**, and folds again on another. A report or a
  session's "finished" is folded to its title until opened. A received card has its sender's
  initial filled in, a sent one its recipient's in outline. A `send` the hub refused is drawn as
  "not sent: the hub refused it" (or "denied"); the blocks of a refused `show` leave the reply for a
  failed step in its trace.
- **Commands and skills.** When the box holds only "/" and a name being typed, a list opens over it:
  the thread's commands and skills from `slash`, with what each does. The window asks `slash`
  again each time the box starts with "/", showing the last answer meanwhile (and nothing for a
  thread that isn't running). Typing filters it: names that start with what was typed, then names
  that hold it, so `/pdf` finds a plugin's `/acme-tools:pdf`. Up and Down move the highlight (it
  wraps), Tab or Enter completes the name with a space after it, Enter on a complete name sends
  it, Esc closes the list until the text changes, and a click completes. Eight rows show at once,
  with how many more there are. Those four keys are bound only inside the box while the list is
  open (context `ChatPicker > Input`, over the box's own bindings), so the box keeps them
  otherwise. Sent, a command is typed into the agent's terminal like any message (`say`), and the
  record turns it into the quiet command notice; a name the list doesn't know is sent as typed.
  The demo offers its own commands the same way. Tried in a scratch window (a home with its own
  `[machine]` key, so its own Herdr, core and hub) on a throwaway Claude Code session: the list
  opened on "/" from the session's folders before its first turn and from its record after,
  Down moved the highlight past the box's own binding, Esc closed it, Tab and Enter completed with
  the cursor after the name, and Enter sent a trial skill, which ran and showed as "Ran /<name>".
- **Copying text.** In docked Chat, drag across part of a rendered reply and press Ctrl+C
  (Cmd+C on macOS). A selection inside a code block keeps its line breaks and indentation.
  The floating preview keeps header-only dragging and offers whole-message copy. In either view,
  **Copy** puts the whole reply on the clipboard as Markdown. Click a web link and choose
  **Open link** or **Copy link**. **Copy link** includes the URL's query and fragment.
- **Files.** A file block offers **Copy path** and **Open folder** (its folder, never the file), so a
  click never runs a file an agent named.
- **Refresh.** The window watches the read's `folder` and the Attention queue's folder. The first
  relevant change starts a read immediately. During bursts another read can start every 100 ms.
  While a read is in flight, additional requests set a single flag for a follow-up read.
  Switching threads cancels the old watch and invalidates pending timers. A change while hidden
  marks the thread for the next visible tick. Unchanged reads skip the redraw. While it is
  visible it reads the shown thread every 5 seconds when its folder isn't watched, and every 30
  seconds it reads the shown thread and the thread list again, the inbox when its folder isn't
  watched, and the traffic while the side panel is open. It keeps each thread's cursor between
  reads.
- **Receipts.** Reserve a match before starting `say` so an early transcript event cannot create a
  duplicate. Terminal acceptance shows a pending row. Matching the owner text and image count
  marks it recorded. A restart or timeout without a match leaves receipt unconfirmed. Verify
  the action in the terminal before using Resend.

| State | What the owner reads |
|---|---|
| Chat off, or no home pointer | One plain sentence saying what is missing. Nothing else, and never scripted data |
| Thread not running | "not running: start it from its space" |
| Thread `blocked` | "waiting on a prompt in its terminal", with an **Open terminal** button that runs `tab.select` on its `tab_id` and does nothing else |
| Docked | its thread only, and **Open terminal** in the header whenever the thread runs |
| `say` still going after 5 s | "Held: there is unsent text in <thread>'s terminal (someone typing there)…": hc is holding it, not failing; it goes in within a minute |
| `say` refused | The reason, and the draft stays in the composer |
| No readable record | "Running, but its conversation can't be read: no transcript was found." |
| Traffic unavailable | The traffic rail is hidden, with its reason |
| Detail `none` (no read token) | "The conversation is hidden: the window's read token is missing. Run core/bin/chat.py install-mod in your manager home." |

## What is not built

- Starting a stopped initiative manager from the window.
- Browsing earlier sessions.
- Hold-to-talk: the microphone is pressed once to start and once to end.
- Token-by-token streaming: the window shows what the transcript holds.
- Blocks inside `raise`.
- Threads for worker agents.
- A check that the owner's Claude Code settings deny agents the two token files, for the Herdr home
  in use. Writing those rules is manual, and `install-mod --check` does not look at them.

## Verifying it

Each package leaves checks a reviewer can run in a minute, from the repo root. `T` is the test
command, with the agent environment cleared (zsh or bash):

```sh
T() { env $(env | cut -d= -f1 | grep -E '^(CLAUDE|HERDR_|HC_|MANAGER_HOME|COS_)' | sed 's/^/-u /') python3 -m pytest -q -p no:cacheprovider "$@"; }
```

The window's tests need `node`; without it they are skipped. `herdr-app check` loads a mod once
without opening a window. Nothing here starts an agent or touches a live Herdr window.

- **Foundation** (switch, blocks, `show`, the CLI's entry):
  `T core/tests/test_chat_blocks.py core/tests/test_chat_show.py core/tests/test_contract.py`.
  Every block type is accepted, every limit is refused with a message naming the block (an integer
  too large for a float included), lone surrogates and bidi overrides are stripped, the tool is
  absent with chat off and present with it on (`core/tests/golden/chat.json`), and every command
  file is listed by `chat.py --help`. `git diff --stat <base> -- core/tests/golden/hub-tools.json`
  prints nothing. `python3 core/bin/chat.py --home <a home with [chat] enabled = true> version --json`
  prints `{"version": 6, "enabled": true, "voice": {"enabled": false, "send": false}}`.
- **Read side** (`threads`, `read`, `traffic`): `T core/tests/test_chat_read.py
  core/tests/test_chat_threads.py`. The reader runs over a Claude Code record and a pi record in
  `core/tests/chat_read/` and the events match the expected JSON there (the Claude Code record
  includes a `send` the hub refused, a `show` whose text holds a lone surrogate, and a `show` with a
  value too large for a float, which reads as a step); `--after` returns only the new events; a
  changed session gives `reset`; without the read token, or with a wrong one or the panel's, a read
  gives the state only (no events, no items, no marker); a read token in a folder `HERDR_APP_HOME`
  names never counts, nor does any without `install-mod`'s record; `threads` against a stand-in
  Herdr lists the manager and each initiative, running or not; `traffic` reads a fixture bus log and
  is unavailable without one or without the read token (a made-up one in another folder included),
  and an entry whose time no clock can hold is shown without a time. A
  thread id never resolves to a worker, another initiative's agent, or an agent outside this home's
  place, and a record of another session or folder is refused.
- **Write side** (`say`, `install-mod`): `T core/tests/test_chat_say.py core/tests/test_chat_install.py`.
  `say` with a valid token sends exactly one `send` to the right terminal with the cleaned text.
  Each refusal (no token, wrong token, chat off, not running, empty, too long, more than one
  terminal, blocked, Herdr refusal) sends nothing and names its reason, and so does a panel token,
  made up or real, offered from a place whose Herdr home isn't the recorded one, or with no record.
  `install-mod` links, makes both tokens (mode 600, different), records the Herdr home, is
  idempotent and leaves a foreign link or folder alone; `--check` names an `owner_problem`. Run for
  another Herdr home than the recorded one it refuses, and the record, both tokens, the link and
  the other folder are as they were; after the owner deletes the record it installs there.
- **Voice** (`voice`): `T core/tests/test_chat_voice.py core/tests/test_chat_voice_realtime.py`.
  Stand-in recorders and players on a PATH of their own, OpenAI mocked (a stand-in realtime session
  and transcription), a stand-in secrets manager: start then stop gives the text with the key only
  in a request's header; the words come while recording; the whole recording is transcribed when
  the realtime session fails; the next recorder is tried when one has no microphone; no recorder,
  no microphone, no key, no login session, too short and each API failure say so in plain words;
  cancel drops the words; a reply is read aloud and `hush` or a new recording stops it; a recording
  stops itself at its limit; the helper answers only its own user, and ends with voice off. The
  realtime client and its WebSocket run against a stand-in server on a socket pair, speaking OpenAI's events.
  No call leaves the machine.
- **Window**: `herdr-app check core/herdr/chat`, `herdr-app check core/demo/herdr/tour`, then
  `T core/tests/test_chat_mod.py core/tests/test_demo_window.py`. The window runs under Node
  (`core/tests/chat_mod/harness.mjs`) against CLI answers in `core/tests/chat_mod/fixtures/`: it
  draws every event type and every block type, the composer makes one `say` call, an Attention
  option makes the `attention.py` calls, and the off, unlinked, other-release, not-running, blocked,
  refused and hidden (no read token) states each show their sentence. Reads and traffic get the
  read token's file as their stdin; neither token is on their command line. A relayed prompt and a pi request get no buttons, as a card or
  placed with `show`, and a click on a card that turns out to be one is refused after
  `attention.py show`. A refused `send` is drawn "not sent" and a refused `show` draws no blocks.
  The scripted source and the tour's button still work. With `voice` on, the helper is started
  when the window connects, a press shows "Recording" before the helper answers, the words so far
  show beside the clock, Ctrl+I or the check ends it and the words land in the box after the draft
  (or are sent with `voice_send`), Esc discards it, errors show in the note, voice calls run on the
  CLI's own interpreter, and read-aloud reads only a reply that came after it was turned on; with
  it off there is no microphone and no `voice` call.
- **Docs**: `python3 core/bin/chat.py --help` lists every command this file describes (`version`,
  `threads`, `read`, `traffic`, `say`, `slash`, `voice`, `install-mod`).
- **Integration**: `T core/tests/test_chat_e2e.py` builds a fixture home (chat on, a manager on
  Claude Code and shop's initiative manager on pi, with the records above, two Attention items and a
  bus log) and a stand-in `hc` and `herdr-app` that only answer from a file and log every call. The
  window's live source then runs the real `chat.py` and `attention.py` in it: it draws what `chat.py
  read` returns (the record's lone surrogate stripped, so the read prints; the refused `send` marked
  "not sent"), watches the record's folder, reads the other thread's own record, answers a card
  through `attention.py` with the token, never answers a relayed Claude Code prompt (no button, no
  `attention.py answer`, no verdict file), and its composer's message reaches the one terminal as
  `hc send t2 <cleaned text>`. Then the whole suite (`T core/tests`) and `herdr-app check
  core/herdr/attention`.
- **Quality check**: `python3 tools/quality/check.py --base <base>`, where `<base>` is the commit
  the change started from. It does **not** pass for this change. Its strict type pass runs over the
  new files in `core/lib/` and also prints the type errors of the older modules they import
  (`attention.py`, `policy.py`, `watch.py`, `herdr.py` and others). No finding names a file this
  change added or edited, and the same older modules give the same findings when the same strict
  pass runs over them alone at `<base>`. Lint, format, size and shape print nothing.

A test that cannot fail is not a check: for at least one test per package, break the code it
covers, see the test fail, and restore it.


In a docked chat, start typing from the conversation to move to the composer.
The first printable key goes in at the saved cursor or selection. Copy and
other shortcuts still go to the focused control.
