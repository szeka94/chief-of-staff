# Design: the demo home, scripted agents and the tour

A design statement for the Demo track of the Vision build. Whoever builds a phase of this track
reads `docs/design/vision.md` and that phase's section here first, and looks names and shapes up
instead of guessing. Where this file disagrees with `docs/design/vision.md`, `vision.md` wins.

## Status

D1–D4 built (the demo home, scripted stand-in, headless tour and demo window). The D5 guide
covers the beats in this checkout (`010`–`050`, `990`); D5 is waiting on TP and a way to ship the
news note without notifying unchanged homes. TB, TH, TS and TP are not built in this checkout.
The headless tour and stand-in window tests run unattended in the build box. Opening a real
Herdr window (`./bin/demo`, `./bin/demo tour --auto`) waits for the owner on a display.

## Why

Anyone trying or changing chief-of-staff should see the manager, initiative managers, workers,
specialists, updates, the signals bus and Attention work together end to end without touching a
live manager, logging into outside services or spending money on model calls.

In the demo, Ann runs "Ann's Bakehouse" across three made-up initiatives: `shop` (an online store
with an initiative manager, ad hoc workers and specialists), `blog` (recipes and posts, with an
initiative manager that goes down and winds down), and `acme` (a wholesale client with no
initiative manager, handled directly by the manager).

The demo is a real chief-of-staff home with its own `[machine]` key, Herdr core session, Herdr
home and hub runtime folder. Its agents are deterministic stand-ins that speak MCP over stdio to
the real `core/bin/cos-mcp.py`. One tour, stored as beat files, runs in two drivers: headless in
memory (the build's end-to-end gate) and live in a second Herdr window.

## What is decided

1. **One entry point now: `bin/demo`.** `bin/demo` execs `core/bin/demo.py`, which delegates to
   `core/lib/demo/cli.py`. D1 delivers `init`, `status`, `rm`; D3 adds `--headless`; D4 adds `up`
   (also what bare `bin/demo` runs), `tour [--auto]`, `cue <beat|next>`, `reset`, `down`. `--dir`
   is accepted either before or after the subcommand. No `cos demo` subcommand is registered in
   this track (`core/bin/cos.py` and `core/lib/commands/` are untouched); a later package command
   calls `demo.cli`.
2. **Explicit demo folder, outside the user home.** Order: `--dir <path>`, then `$COS_DEMO_DIR`,
   then `${TMPDIR:-/tmp}/cos-demo-<uid>` (falling back to `/tmp/cos-demo-<uid>` when `$TMPDIR`
   lies inside `$HOME`). `$MANAGER_HOME` never picks the demo folder; when present in the caller's
   shell, preflight treats its resolved path (and parent, for an initiative home) as a live home
   that `--dir` must not touch.
3. **One unique place per demo folder, linked to ROOT.** `demo init` derives a deterministic short
   key `demo-<first 6 hex chars of sha256(resolved dir)>` (11 chars, `<= 16`, `[a-z0-9-]`) and
   writes it to `.cos-demo` and `home/manager.toml` `[machine] key`. Two demo folders never share
   `HC_SESSION`, `HERDR_APP_HOME` or `COS_HUB_DIR`. `<demo>/home` links `core` and `docs` to
   `ROOT` instead of copying code, and D4 writes F5's pointer in `<demo>/.herdr/` so the Attention
   panel finds `<demo>/home` rather than `ROOT`. Initiative managers inside `<demo>/home` belong
   to the demo's place and have no `[machine]` table of their own.
4. **Prove ownership before writing, stopping or deleting.** `init` and `up` accept only a path
   that does not exist yet (with an existing parent), an empty folder, or a folder whose
   `.cos-demo` marker matches its resolved path and derived key. Before any write or Herdr call,
   preflight refuses `/`, `$HOME`, any path inside `$HOME`, `ROOT`, `$MANAGER_HOME`, the resolved
   home behind `~/.config/herdr-app/mods/attention`, any folder holding `manager.toml` without a
   valid `.cos-demo`, any folder beneath a `CLAUDE.md` or `.claude/CLAUDE.md` ancestor, and any
   place whose `HC_SESSION` is empty/`default` or whose Herdr home equals the primary Herdr home.
   Never fall back to opening demo spaces inside the owner's primary Herdr window.
5. **Scrubbed environment; `XDG_RUNTIME_DIR` preserved.** Every demo operation strips `HC_*`,
   `HERDR_*`, `CLAUDE*`, `MANAGER_HOME`, `COS_HUB_DIR`, `TMUX*` and `SSH_*`, then sets the values
   from `core/lib/place.py` (`HC_SESSION`, `HERDR_APP_HOME`, `COS_HUB_DIR`) plus
   `MANAGER_HOME=<demo>/home`, `COS_DEMO_DIR=<demo>` and `HOME=<demo>/os-home` for child shells.
   `XDG_RUNTIME_DIR` is kept unchanged so Wayland, D-Bus and audio sockets keep working in demo
   tabs; `HC_SESSION` and `COS_HUB_DIR` separate sockets and spools inside it.
6. **Manifest of outside paths; no scan of real `$HOME`.** `manifest.json` records every path the
   demo creates outside `<demo>` (the place's `COS_HUB_DIR`, Herdr's core state/socket paths for
   the demo `HC_SESSION`, and `place.herdr_home` if outside `<demo>`), storing `(dev, ino)` once
   made. `down` and `rm` refuse unless the resolved session equals `.cos-demo`'s session, close
   tabs by id from the demo's own `herdr-app ls`, close the demo window (`window.close`), stop the
   demo core (`hc server stop`), and remove only verified manifest entries plus `<demo>`. On an
   absent safe `--dir`, `rm` exits 0 without hunting elsewhere. Isolation is proved against a
   second live-looking home inside the test temp dir (`990-nothing-leaked`), never by walking the
   caller's real `$HOME`.
7. **Stand-in reports `app=claude-code`, satisfies the channels check and wires session ids.**
   `core/demo/bin/claude` (`<demo>/bin/claude`, first on demo `PATH`) emits OSC 7501
   `app=claude-code:state=<idle|working|blocked|done|error>`, prints banner `scripted stand-in · no
   model · <role>`, and whenever `--dangerously-load-development-channels` is in `argv` immediately
   prints `Loading development channels` (ignoring empty Enter lines on stdin) so
   `herdr.pass_channels_warning` returns `"passed"` at once instead of stalling 30 s. Every session
   uses a 36-char UUID `session_id`: `"bridge": "claude"` sets `CLAUDE_CODE_SESSION_ID=<session_id>`
   and omits `COS_HARNESS`; `"bridge": "pi"` omits `CLAUDE_CODE_SESSION_ID`, sets `COS_HARNESS=pi`,
   writes `<session_id>\n` to `<hub_dir>/sessions/<terminal>` before hub startup, and sends
   `claude/channel/ready` after `initialize`, exercising pi permissions without `pi` or `node`.
8. **One wire: real MCP over stdio or in-memory streams.** `core/demo/bin/claude` parses launcher
   flags with `core/lib/launch_args.py`, looks up `(space, tab, folder)` via `herdr-app ls` for
   `HC_TERMINAL_ID` under the demo Herdr env, starts only `--mcp-config`'s `cos` server after
   checking it runs `cos-mcp.py` inside `<demo>`, and speaks JSON-RPC only (`initialize`,
   `notifications/initialized`, `claude/channel/ready` on `pi`, `tools/list`, `tools/call`, channel
   pushes). It never imports `hub` to send mail, labels terminals itself or reads the spool.
9. **One tour as data, two drivers, zero `sleep` in headless.** Beats in
   `core/demo/tour/beats/NNN-<slug>.json` run in file-name order. Driver 1 runs in-process with
   `MemoryHerdr`, `StepClock` (`now` isolated from `Cos`/`Hub` UI-poll clocks), real `Server`
   objects on in-memory streams (configured via `Hub` attributes, never mutating `os.environ`) and
   `PlayRunner` clients. Driver 2 is a subprocess smoke test (`core/demo/bin/claude` + real
   `cos-mcp.py` + JSON-backed `hc`/`herdr-app` shims). Both put a PATH guard first on `PATH` (exit
   97 + marker on real `hc`, `herdr-app`, `claude` or `pi`). Single-beat tests replay prefix beats
   in a fresh temp demo rather than faking state.
10. **All waits in seconds; local seed tables only.** Every demo wait (`initiative_silent_after`,
    bus delivery delays, `pass_after`, source intervals, wind-down timeout) comes from demo
    settings, never constants in `core/lib/`. TB's lookup and model nodes read local seed JSON
    (`feed/books.json`, `feed/decisions.json`); nothing in `core/lib/` imports `core/demo/`. No
    `--pretend-slept` flag is added to `cos-bus.py`: headless runs advance `StepClock`; window runs
    sleep real seconds for `<= 15` s waits and backdate recorded timestamps while cycling the
    foreground `bus` tab for larger jumps.
11. **Window scope fixed; no `--live` tier or user-menu install.** D4 exports
    `HERDR_APP_NO_UPDATE=1`, `HERDR_TELEMETRY=0`, `DO_NOT_TRACK=1` and `HERDR_APP_NO_SOUND=1`,
    seeds `<demo>/.herdr/layouts/main.json` so `attention.py install-layout --switch` works before
    first draw, installs `core/demo/herdr/tour/` into `<demo>/.herdr/mods/tour` (guarding
    `setWindowTitle` with `typeof`), runs the bus in a foreground `bus` tab of `👑 manager`, and
    renders `core/launchers/linux/chief-of-staff-demo.desktop` inside `<demo>/` only (never into
    `~/.local/share/applications` or `~/.local/bin`). In `--auto` mode, `herdr-app shot` runs
    before panel actions to force a draw, and owner clicks use `<demo>/.herdr/cos-panel-token`.
    The `--live` pi-model tier is not built in this track.

## Words

- **Demo folder (`<demo>`)**: the removable envelope directory (for example `/tmp/cos-demo-1000`).
- **Demo home (`<demo>/home`)**: the manager install inside `<demo>`, holding `manager.toml`,
  `mission.md`, `initiatives/` and `policies/`.
- **Place key**: `[machine] key` (`demo-<6hex>`), from which `core/lib/place.py` derives
  `HC_SESSION`, `HERDR_APP_HOME` and `COS_HUB_DIR`.
- **Manifest (`<demo>/manifest.json`)**: the verified list of paths created outside `<demo>`.
- **Window lease (`<demo>/window.json`)**: the record of the `HC_SESSION` and `HERDR_APP_HOME`
  started by `demo up`.
- **Stand-in**: `core/demo/bin/claude` (subprocess) or `StandinSession` (in-memory), speaking MCP
  as an agent without a model.
- **Play (`core/demo/plays/<role>.json`)**: ordered `when -> do` rules for one logical role
  (`manager`, `im.shop`, `im.blog`, `agent.shop.review`, `agent.shop.gate`, …).
- **Session cursor (`<demo>/sessions/<id>.json`)**: a stand-in's persisted playback state across
  close and `--resume`.
- **Cue**: one input step delivered to an agent, the clock, a feed file or a command by a beat.
- **Beat (`core/demo/tour/beats/NNN-<slug>.json`)**: one step of the tour: `cue`, `after` checks
  and `see` (what a person sees).
- **PATH guard**: executable shims for `hc`, `herdr-app`, `claude` and `pi` that write a leak
  marker and exit 97 if any code bypasses the injected driver.

## What a fork that changes nothing sees

Nothing. Every file added by this track sits behind `bin/demo` / `core/bin/demo.py` or inside
`core/demo/`. Moving `arguments()` from `core/harness/pi/bin/claude` into `core/lib/launch_args.py`
in D2 keeps every accepted flag, dropped-flag warning and error message byte-identical;
`core/tests/test_pi_harness.py` passes unchanged. Feature switches (`[signals] engine = "bus"`,
`[hub] messages = "log"`, `[cos] stop = "wind-down"`) are enabled only inside `<demo>/home/`. Any
bug fix uncovered by TB, TH, TS or TP is made in the owning module with its own unit test and must
leave `core/tests/golden/` untouched unless the phase explicitly allows a contract change.

## Data and files

### Repository layout under `core/demo/`

Every `.py`, `.toml`, `.json` and `.js` file under `core/demo/` is valid, parseable syntax as
checked into git (`gate.py` parses every tracked `.py`, `.toml`, `.json` and `.js` outside
`core/templates/`). Seed files use quoted string tokens (`__DEMO_DIR__`, `__DEMO_HOME__`,
`__DEMO_KEY__`, `__ROOT_DIR__`) so `tomllib` and `json` parse the seed files before substitution.
Python scripts under `core/demo/seed/` use `sys.stdout.write` rather than `print` to satisfy Ruff
`T201`.

```
core/demo/
  README.md                         what lives under core/demo/ and how seed tokens work
  bin/claude                        executable Python stand-in (added in D2)
  herdr/                            Herdr home seed for the window (added in D4)
    settings.json                   updates, telemetry and sound off
    programs.json                   badge colour/label for claude-code stand-ins
    layouts/main.json               minimal main layout with spaces + agents sidebar column
    tour/{mod.json,main.js}         demo-only tour status/step mod
  plays/                            one JSON file per logical agent role (sample.json in D2)
  seed/                             copied into <demo>/ and token-substituted by seed.py
    home/
      mission.md, state.md, journal.md, TODO.md, IDEAS.md, manager.toml
      .claude/settings.json
      policies/{defaults,shop,blog,acme}.json
      initiatives/shop/{charter.md,state.md,mission.md,journal.md,manager.toml,initiative.toml}
      initiatives/shop/{.claude/settings.json,sources/PLAYBOOK.md}
      initiatives/blog/{charter.md,state.md,mission.md,journal.md,manager.toml,initiative.toml}
      initiatives/blog/{.claude/settings.json,sources/PLAYBOOK.md}
      initiatives/acme/{charter.md,state.md,initiative.toml}
    work/{shop,blog,acme}/README.md
  tour/
    beats/NNN-<slug>.json           one JSON file per beat, played in sorted file-name order
```

### Runtime envelope `<demo>/`

```
/tmp/cos-demo-1000/
  .cos-demo                         marker proving demo ownership
  manifest.json                     journal of paths created outside <demo>/
  window.json                       active Herdr core/window lease (D4)
  tour.json                         last completed beat in window mode (D4)
  chief-of-staff-demo.desktop       rendered desktop launcher, never installed to ~ (D4)
  os-home/                          clean HOME for child shells (.bashrc, .zshrc, .gitconfig)
  bin/claude -> <ROOT>/core/demo/bin/claude   (from D3)
  cues/<role>/<cue_id>.json         atomic cue drops for subprocess stand-ins
  log/<role>.jsonl                  JSONL observations (tool replies, pushes, gate checks)
  sessions/<session_id>.json        stand-in playback cursors for close + --resume
  feed/                             scripted event stream, lookup tables, release git repos (TB+)
  .herdr/                           demo Herdr home: cos pointer, token, mods/, layouts/ (D4)
  home/                             demo manager home (core -> <ROOT>/core, docs -> <ROOT>/docs)
  work/{shop,blog,acme}/            initiative working folders (work/shop is a local git repo)
```

- **`.cos-demo` marker:**
  ```json
  {"version": 1, "dir": "/tmp/cos-demo-1000", "key": "demo-a3f81c"}
  ```
- **`manifest.json`:** `state` starts `"reserved"` before creating an outside path and becomes
  `"made"` with `dev` and `ino` once created; `rm` deletes an outside entry only when its kind
  matches the demo place (`hub`, `hc_state`, `hc_sock`, `herdr_home`) and `(dev, ino)` matches.
  ```json
  {
    "version": 1,
    "dir": "/tmp/cos-demo-1000",
    "key": "demo-a3f81c",
    "outside": [
      {"kind": "hub", "path": "/tmp/xdg/cos-hub-demo-a3f81c", "state": "made", "dev": 42, "ino": 9182}
    ]
  }
  ```
- **`cues/<role>/<cue_id>.json` (D2+):** written atomically via temp file + `os.replace` at
  `<demo>/cues/<role>/<4-digit-seq>-<name>.json`:
  ```json
  {"version": 1, "id": "0001-ping-shop", "role": "manager", "name": "ping-shop", "beat": "020-message", "created": 1700000002.0}
  ```
  `PlayRunner.step_cues()` reads `*.json` in sorted file-name order, skips ids in `cursor.done_cues`,
  refuses on startup if `cursor.in_flight` is non-null, sets `in_flight = id`, runs matching `when:
  {"input": "cue", "name": name}` rules, moves `id` to `done_cues` (`in_flight = null`), unlinks the
  file, and logs `{"ts": ..., "session": ..., "role": ..., "type": "cue_done", "cue": id, "name":
  name}` to `<demo>/log/<role>.jsonl` (which `window.py` polls up to 10 s before `after` checks).
- **`window.json` and `tour.json` (D4):**
  ```json
  {"version": 1, "key": "demo-a3f81c", "hc_session": "cos-demo-a3f81c", "herdr_home": "/tmp/cos-demo-1000/.herdr"}
  ```
  ```json
  {"version": 1, "last_beat": "020-message"}
  ```

### Seed settings (`home/manager.toml`, `initiative.toml`, `policies/`)

`home/manager.toml` in D1 (parsed by `flat_toml`, every wait in seconds where supported):

```toml
[instance]
kind = "manager"
initiative = ""
parent = ""
repo = ""
initiative_silent_after = 12

[machine]
key = "__DEMO_KEY__"
herdr_home = "__DEMO_DIR__/.herdr"

[harness]
initiative_manager = "claude"
agent = "claude"

[pi]
model_initiative_manager = ""
model_agent = ""
model_light = ""
adapter = ""
user_skills = false
escalate_after = 1

[attention]
dispatcher = "passthrough"
relay = ["Bash(gh pr merge *)"]

[secrets]
provider = "none"
host = ""
project_dir = ""
env = ""
access = "owner-session"
login = ""
```

*(If `core/lib/place.py` from F3 reads only `key` under `[machine]`, omit `herdr_home` from
`manager.toml`, take `place.herdr_home` directly from `place`, and track it in `manifest.json`
when it sits outside `<demo>`.)*

In **D1**, `shop`, `blog` and `acme` `initiative.toml` files declare a read-only command part so
`cos.py check` passes before `core/demo/bin/claude` exists:

```toml
folder = "__DEMO_DIR__/work/shop"

[parts]
notes = "cat README.md"

[profiles]
default = ["notes"]
```

In **D3**, `core/demo/seed/` adds `<demo>/bin` to `env.PATH` and `launcher = "claude"` so `cos.py
check`, `cos run` and `open_agent` all resolve `<demo>/bin/claude` without needing real Claude Code:

```toml
folder = "__DEMO_DIR__/work/shop"
launcher = "claude"
env = { COS_DEMO_DIR = "__DEMO_DIR__", PATH = "__DEMO_DIR__/bin:/usr/local/bin:/usr/bin:/bin" }

[parts]
notes = "cat README.md"
manager = { task = "Load the initiative-manager skill and follow its Starting part." }

[profiles]
default = ["manager"]
```

(`blog` also has only `notes` and `manager`; `acme` has `launcher = "claude"`, `env` and `notes`,
with no `manager` part and no `initiatives/acme/manager.toml`. Workers such as `review`, `gate` and
`dev` are never declared under `[parts]`, because `cos.py` only attaches `hub.claude_args` to
`parts.manager` while `open_agent` and `close_agent` refuse tab names present in `ini.parts`; all
workers are opened via `open_agent`.)

`home/policies/shop.json`:

```json
{
  "version": 1,
  "initiative-manager": {"allow": ["Read(./**)"], "ask": [], "deny": []},
  "agent": {"allow": ["Read(./**)"], "ask": ["Bash(gh pr merge *)"], "deny": []},
  "im_may_grant": ["Bash(printf shop)"],
  "grants": []
}
```

### Play files, role & bridge wiring, session cursors and observation logs (D2)

Role identity is derived from validated launch arguments plus `TerminalPlace(terminal, space, tab,
folder)` metadata — never from prompt text:

- **How `TerminalPlace` reaches `parse_launch`:** in subprocess / real window mode
  (`core/demo/bin/claude`, and D3's smoke test via `herdr_shims.py`), `bin/claude` reads
  `HC_TERMINAL_ID` and queries `herdr-app ls` once under the demo place's scrubbed Herdr env to
  locate the `(space, tab, folder)` holding that terminal. In headless mode (`tour.py` +
  `MemoryHerdr`), `MemoryHerdr.do("space.new" | "tab.new", args)` passes `TerminalPlace` directly
  to `on_open` (which also unpacks leading `env K=V …` entries from `args["argv"]` into `tab_env`
  and appends `args["task"]` when present).
- **Precedence in `parse_launch`:** merge any `--settings <file>` `"env"` object over `env`
  (`effective_env`) and parse `cos-mcp.py` flags from `--mcp-config`'s `cos` entry (`--home`,
  `--channel`, `--agent`, `--opened-by`, `--initiative`, and any `--specialist` flag S6 adds),
  verifying `--home` resolves inside `<demo>/home`:
  1. `specialist.<home_ref>.<class>` (TS): when `effective_env` sets `COS_SPECIALIST` (from S4/S6's
     `<assembly>/settings.json`) or `cos-mcp.py` passes `--specialist`, `home_ref` is
     `COS_SPECIALIST_HOME`, else `--initiative`, else the initiative resolved from `place_info`,
     else `"owner"` in `👑 manager`; or, for an S8 standing specialist tab without `COS_SPECIALIST`,
     when `place_info.tab` matches an onboarded standing specialist under `initiatives/<ini>/specialists/`
     (or `owner/specialists/` in `👑 manager`).
  2. `agent.<initiative>.<tab>`: when `--agent` is set, `initiative` comes from `--initiative`, else
     `effective_env.get("COS_INITIATIVE")`, else `place_info.space` matched against `<demo>/home`
     initiatives, else `hub.Folders` on `[place_info.folder]`; `tab` comes from `place_info.tab`
     (refusing with `ValueError` if either is empty, cleanly separating `agent.shop.review` from
     `agent.shop.gate` in `work/shop`).
  3. `im.<initiative>`: `--agent` absent and `instance.load(mcp_home).kind == "initiative"`.
  4. `manager`: `--agent` absent and `instance.load(mcp_home).kind == "manager"`.
  Play lookup loads `<root>/core/demo/plays/<role>.json`, falling back in D2 to `sample.json` only
  when its `"role"` field equals `role`.
- **Session IDs, bridge modes and channels warning:** `session_id` is a 36-char lowercase UUID
  (`--resume`/`--session-id`, else `uuid.uuid4()`).
  - Subprocess (`core/demo/bin/claude` -> `cos-mcp.py` child `mcp_env`): `"bridge": "claude"` sets
    `CLAUDE_CODE_SESSION_ID=<session_id>`, omits `COS_HARNESS`, and writes a minimal conversation
    line at `<os_home>/.claude/projects/<cwd-key>/<session_id>.jsonl` so `cos.session` is
    registered and `agent_read.record_path` resolves on close + `--resume`. `"bridge": "pi"`
    explicitly omits `CLAUDE_CODE_SESSION_ID`, sets `COS_HARNESS="pi"`, and atomically writes
    `<session_id>\n` to `<hub_dir>/sessions/<terminal>` before spawning `cos-mcp.py` so
    `request_permission` matches the recorded denial; `McpClient.connect` sends
    `claude/channel/ready` after `initialize` when `bridge == "pi"`.
  - Headless (`tour.py`): never reads or mutates `os.environ` (`gate_purity`). After constructing
    `h = hubtools.Hub.session(...)` and before `h.register()` / `hubtools.Server(h, out=...)`,
    `tour.py` sets `h.claude_session = plan.session_id` and `h.bridge_session = False` for
    `"claude"` (writing the `.claude/projects/…/<session_id>.jsonl`
    stub under `<demo>/os-home`, i.e. `demo_dir / "os-home"`, never `ctx.user_home`), or writes
    `<hub_dir>/sessions/<plan.terminal>` and sets `h.claude_session = None` and
    `h.bridge_session = True` for `"pi"`. For `"pi"` it also marks the terminal's agent `pi` in
    `MemoryHerdr` and sends `claude/channel/ready` with the session, as the real bridge does.
  - Channels warning: whenever `--dangerously-load-development-channels` is in `argv`, `standin`
    immediately prints `Loading development channels` (`herdr.CHANNELS_WARNING`) right after its
    banner (`MemoryHerdr.on_open` writes it into `screens[terminal]` synchronously before `do()`
    returns, and `standin` ignores blank Enter lines on stdin), while `tour.py` passes an isolated
    local poll clock to `Hub`/`Cos` (`clock`/`sleep`) separate from `StepClock` (`now`). Thus D4
    never stalls 30 s and headless `open_agent` advances `StepClock` by `0.0` s.

`core/demo/plays/sample.json` (the two-rule sample in D2):

```json
{
  "version": 1,
  "role": "im.shop",
  "bridge": "claude",
  "rules": [
    {"id": "boot", "when": {"input": "first"}, "do": [{"say": "Ready for shop."}]},
    {
      "id": "on-ping",
      "when": {"input": "push", "kind": "fyi", "text": "^Ping"},
      "do": [
        {"call": {"name": "status", "arguments": {}}},
        {"expect": {"contains": "shop", "is_error": false}}
      ]
    }
  ]
}
```

- **`when` fields:** `input` (`"first" | "push" | "cue" | "typed" | "timer"`), optional exact
  `name` (for `cue`/`timer`), exact `sender`, `kind` or `label` (for `push`), and `text` (regex
  matched against the message or prompt text).
- **`do` steps (each a single-key object):**
  - `{"say": "<line>"}`: write one line to terminal output.
  - `{"think": 1.5}`: emit OSC 7501 `working`, advance/wait `n` seconds via injected `sleep`, emit `idle`.
  - `{"call": {"name": "<tool>", "arguments": {...}, "capture": {"req": "(r-[0-9a-f]+)"}}}`: invoke
    MCP `tools/call`; optional `capture` binds single-group regex matches on the reply text into
    cursor `vars`. Any later step argument value `{"$ref": "req"}` resolves from `vars["req"]`.
  - `{"notify": {"method": "notifications/claude/channel/permission_request", "params": {...}}}`:
    send a client JSON-RPC notification over the MCP stream.
  - `{"gate_check": {"tool": "bash", "input": {"command": "printf shop"}, "capture_denial": "den"}}`:
    call `policy.check` (and `policy.record_denial` on deny) with this session's identity, logging a
    `gate` observation and binding `den` when denied.
  - `{"write": {"path": "work/blog/flyer.txt", "text": "..."}}`: atomic write strictly inside
    `<demo>/` (symlinks escaping `<demo>/` refused).
  - `{"run": {"argv": ["cos-bus", "fixtures"], "capture": {...}}}`: run only allow-listed demo
    commands (`cos`, `cos-bus`, `specialist`) through the injected runner inside `<demo>/`.
  - `{"expect": {"contains": "...", "is_error": false}}`: fail the step if the last `call` or `gate`
    result disagrees.
  - `{"ignore": true}`: explicit no-op (used by timeout/auto-pass beats).

- **Session cursor `<demo>/sessions/<session_id>.json`:**
  ```json
  {"version": 1, "session": "a0000000-0000-4000-8000-000000000001", "role": "im.shop", "first_done": true, "done_cues": ["0001-ping-shop"], "vars": {"req": "r-81ab02"}, "in_flight": null}
  ```
- **Observation log `<demo>/log/<role>.jsonl`:** one JSON object per line, always carrying `ts`,
  `session`, `role` and `type` (`"init" | "result" | "push" | "gate" | "cue_done" | "status" | "error"`):
  ```json
  {"ts": 1.0, "session": "a0000000-0000-4000-8000-000000000001", "role": "im.shop", "type": "init", "instructions": "..."}
  {"ts": 2.0, "session": "a0000000-0000-4000-8000-000000000001", "role": "im.shop", "type": "push", "method": "notifications/claude/channel", "params": {"content": "Ping shop", "meta": {"sender": "t1", "kind": "fyi"}}}
  {"ts": 2.0, "session": "a0000000-0000-4000-8000-000000000001", "role": "im.shop", "type": "result", "tool": "status", "is_error": false, "text": "shop  1/2 running"}
  ```

### Beat files (`core/demo/tour/beats/NNN-<slug>.json`)

```json
{
  "version": 1,
  "id": "020-message",
  "phase": "D3",
  "title": "A message reaches an initiative manager",
  "cue": [
    {"op": "agent_cue", "agent": "manager", "name": "ping-shop"}
  ],
  "after": [
    {"check": "push", "agent": "im.shop", "kind": "fyi", "contains": "Checkout note"}
  ],
  "see": "In the shop space, shop's initiative manager receives the manager's message at once."
}
```

- **Registered `cue` `op` values:** `agent_cue` (`agent`, `name`), `owner_answer` (`title_contains`
  or `item_ref`, `choice`, optional `note` — answered with `<demo>/.herdr/cos-panel-token`),
  `advance_clock` (`seconds`), `release_feed` (`count` or `keys`), `set_json` (`path` under
  `feed/`, `data` — for `health.json` or `loop_state.json`), `remove_file` / `restore_file`
  (`path` under `<demo>/home/` — for specialist suspension), `cos_cmd` (`args`), `bus_cmd` (`args`).
- **Registered `after` `check` values:** `result` (`agent`, `tool`, `contains`, `is_error`), `push`
  (`agent`, `kind`, `contains`, optional `count`), `gate` (`agent`, `decision`), `tabs` (`space`,
  `names`), `attention_item` (`state`: `"open" | "answered"`, `contains`), `cos_status`
  (`contains`), `log_entry` (`entry_type`, `contains`, optional `count`), `file_exists` (`path`,
  `exists`), `file_contains` (`path`, `contains`), `init_instructions` (`agent`, `contains`,
  `not_contains`), `unchanged_home` (compares second-home fingerprint), `guard_clean` (zero PATH
  guard markers).
- **Driver semantics for `advance_clock` and `demo reset`:**
  - `advance_clock` (`seconds`): headless `tour.py` advances `StepClock` by `seconds` (zero sleep)
    and steps bus + hub passes. Window `window.py` calls `deps.sleep(seconds)` for `seconds <= 15`
    (2–9 s delivery, `pass_after`, wind-down waits); for `seconds > 15` (such as TB's
    `210-bus-missed-schedule` multi-day jump or minute-scale escalations), it closes any open `bus`
    tab in `👑 manager` by tab `id`, waits for `.signals/bus/service.lock` to clear, shifts numeric
    `last_run`/`next_run` in `<demo>/home/.signals/bus/sources/*.json` and `when`/`reviewer_since`
    in `<COS_HUB_DIR>/requests/r-*.json` backward by `-seconds`, and reopens the foreground `bus`
    tab (`cos-bus.py run --home <demo>/home`), waking `bus.schedule.missed` at real wall time
    without sleeping hours or skewing future `due` timestamps against live `cos-mcp.py` connectors.
  - `demo reset`: validates `.cos-demo` and `check_stop_allowed` (`HC_SESSION == cos-<key>`).
    **Window closed** (`window.json` absent or `herdr-app status` non-zero): stops any lingering
    demo `hc` core, empties `COS_HUB_DIR` subdirectories, runs `seed.reset_state` (wiping `cues/`,
    `log/`, `sessions/`, `tour.json`, `home/.signals/`, `home/attention/` and restoring `home/`,
    `work/`, `feed/` from `core/demo/seed/` while keeping `.cos-demo`, `manifest.json`, `os-home/`,
    `.herdr/`), and leaves the window closed. **Window open** (`herdr-app status` exits 0): keeps
    the demo `herdr-app` window, `hc` core and `<demo>/.herdr/` alive, closes every open agent and
    `bus` tab across all spaces **by tab `id`** (leaving only `👑 manager`'s `tour` tab open), waits
    for `cos=1` terminals and `service.lock` to clear, empties `COS_HUB_DIR` subdirectories, runs
    `seed.reset_state`, and re-opens `manager` (plus `bus` when `[signals] engine = "bus"`), `cos
    run shop` and `cos run blog` fresh at the top of their plays.

### Seed extensions for TB, TH, TS, TP and D4

- **D4 (`core/demo/herdr/` and `core/launchers/`):**
  - `settings.json`: `{"updates": false, "telemetry": false, "sound": false}`.
  - `programs.json`: `{"programs": [{"match": "claude-code", "label": "stand-in"}]}`.
  - `layouts/main.json`: minimal valid Herdr layout containing `spaces` and `agents` blocks in one
    column so `attention.py install-layout --switch` inserts `attention-section` deterministically.
  - `tour/{mod.json,main.js}`: reads `<demo>/tour.json`, shows current beat and `see` text, and
    guards `if (typeof api.setWindowTitle === "function") api.setWindowTitle("chief-of-staff demo")`.
  - `core/launchers/linux/chief-of-staff-demo.desktop`: template with `Name=Manager (demo)` and
    `Exec={{root}}/bin/demo up --dir {{demo}}`, rendered only into `<demo>/chief-of-staff-demo.desktop`.
- **TB (`signals` bus seed):** sets `[signals] engine = "bus"` and seconds-scale waits in
  `home/manager.toml` (using the exact key names defined in `docs/design/signals-bus.md`: urgent 0 s
  delivery / 3 s `pass_after`, important 2 s / 6 s, info 4 s / 9 s). Adds `feed/events.jsonl`
  (gated by `feed/cursor.json` so `release_feed` releases exact lines), `feed/books.json`
  (`{"stmt-2030-03": true}`), `feed/decisions.json` (local table for the demo's optional `Model`
  node), `feed/health.json` (`{"fail": true}`), source programs + `.toml` specs under
  `home/sources/` (`feed_events`, `orders`, `inbox_mail`, `weekly_review` with `on_missed = "once"`,
  `skip_review` with `on_missed = "skip"`, `shop_health`), `home/signals/tree.py` exporting `ROOT`
  with every node (`Rule`, `Pick`, `Lookup`, `Model`) and leaf (`Route` with owner chain + FYI,
  `Keep`, `Raise`, `Drop`), and `home/signals/fixtures/*.json`.
- **TH (messages and lifecycle seed):** sets `[hub] messages = "log"` and
  `[cos] stop = "wind-down"` (with an 8 s wind-down timeout) in `home/manager.toml`; adds
  `home/briefs/shop-pricing.md`, `home/reports/shop-pricing.md`, and `[loops.worker_loop]` in
  `initiatives/shop/initiative.toml` backed by `feed/loop_state.json`.
- **TS (specialists seed):** adds `home/store/specialists/flyer/` (`on-demand`, inputs `title` and
  `text`, required interface `brand.json` and `logo.txt`, optional `voice.md`, stdlib `check.py`
  rendering `sample-flyer.txt`) and `home/store/specialists/support/` (`standing`, for `shop`'s
  route leaf `specialist.shop.support`); seeds passing interfaces for `shop` and `owner/specialists/flyer/`
  (without optional `voice.md`) and an incomplete interface for `blog` (`logo.txt` absent).
- **TP (updates and owner profile seed):** adds `home/owner.toml` (`name = "Ann"`,
  `language = "English"`, `company = "Ann's Bakehouse"`, `tools = ["mail", "board"]`, `timezone = ""`)
  and a builder in `seed.py` that constructs local bare/work git repositories under
  `<demo>/feed/releases/` at `init`/tour setup: `v1.7.0` (installed in `.cos/version.toml`),
  `v1.8.0` (`kind: feature`, one idempotent `auto` migration `1.8.0-shop-note.toml`), `v1.8.1`
  (`kind: security`), and `v1.9.0` (in a separate rollback repo whose migration exits 1).

## Modules

Package `core/lib/demo/` follows strict downward layering: `model` → `store` → `logic` → `service`.
No module in `core/lib/` reads the machine clock, `os.environ`, `Path.home()` or `Path.cwd()`; entry
points pass them in. All boolean parameters are keyword-only; every function takes at most 4
positional and 6 total parameters, holds at most 50 lines and stays at complexity `<= 10`.

| Module (layer) | One job | Public surface | Passed in | May import |
|---|---|---|---|---|
| `core/lib/launch_args.py` (standalone) | Parse Claude Code launcher argv into `(flag, values)` pairs; shared by pi and demo stand-ins | `VALUES`, `LISTS`, `FLAGS`, `OPTIONAL`, `WARN`, `arguments(argv: Sequence[str]) -> Iterator[tuple[str, list[str]]]` | `argv` | stdlib only |
| `core/lib/demo/__init__.py` (`model`) | Package marker | docstring only | — | nothing |
| `core/lib/demo/model.py` (`model`) | Dataclasses, constants, key derivation (`demo-<6hex>`), and JSON schema checks | `Marker`, `OutsideEntry`, `Manifest`, `MachineContext`, `TerminalPlace`, `CueFile`, `PlaySpec`, `PlayRule`, `Cursor`, `Beat`, `WindowLease`, `derive_key(demo_dir: Path) -> str`, `parse_marker(raw: dict[str, object]) -> Marker`, `parse_play(raw: dict[str, object]) -> PlaySpec`, `parse_beat(raw: dict[str, object], stem: str) -> Beat`, `parse_cue(raw: dict[str, object]) -> CueFile` | pure data / `Path` | stdlib only |
| `core/lib/demo/manifest.py` (`store`) | Atomic JSON state reads/writes and outside-path ownership journal | `write_json(path: Path, data: Mapping[str, object]) -> None`, `read_marker(demo_dir: Path) -> Marker \| None`, `load_manifest(demo_dir: Path) -> Manifest`, `reserve_outside(demo_dir: Path, kind: str, target: Path) -> None`, `record_made(demo_dir: Path, kind: str, target: Path) -> None`, `remove_outside(manifest: Manifest, allowed: Mapping[str, Path]) -> list[Path]` | `demo_dir`, `allowed` paths | stdlib, `demo.model` |
| `core/lib/demo/seed.py` (`store`) | Render `core/demo/seed/` into `<demo>/`, wire symlinks to `ROOT`, and build local release git repos in TP | `SeedPaths`, `materialize(paths: SeedPaths, key: str) -> None`, `reset_state(paths: SeedPaths, key: str) -> None`, `build_release_repos(paths: SeedPaths, run_git: Callable[..., int]) -> None` | `SeedPaths(root, demo_dir)`, `key`, `run_git` | stdlib, `demo.model`, `demo.manifest` |
| `core/lib/demo/preflight.py` (`logic`) | Resolve `--dir`, scrub ambient env, compute the demo place env, and enforce all refusals | `ResolvedDemo`, `resolve_dir(explicit: str \| None, ctx: MachineContext) -> Path`, `check_target(demo_dir: Path, ctx: MachineContext, *, must_exist: bool = False) -> ResolvedDemo`, `scrubbed_env(resolved: ResolvedDemo, ctx: MachineContext) -> dict[str, str]`, `check_stop_allowed(resolved: ResolvedDemo, lease: WindowLease \| None) -> None` | `MachineContext(env, user_home, cwd, uid, root)` | stdlib, `demo.model`, `demo.manifest`, `place`, `paths`, `instance`, `attention` |
| `core/lib/demo/mcp_client.py` (`logic`) | JSON-RPC 2.0 MCP client over line streams, push dispatch and `.jsonl` observation writer | `McpClient(reader, writer, log_path: Path, clock: Callable[[], float])`: `connect(session: str, role: str, *, bridge: str = "claude") -> dict[str, object]`, `list_tools() -> list[dict[str, object]]`, `call_tool(name: str, arguments: Mapping[str, object]) -> ToolReply`, `notify(method: str, params: Mapping[str, object]) -> None`, `drain_pushes() -> list[dict[str, object]]` | line streams, `log_path`, `clock` | stdlib, `demo.model`, `demo.manifest` |
| `core/lib/demo/play.py` (`logic`) | Match `when` triggers, execute `do` steps, and persist `sessions/<id>.json` cursors | `PlayDeps`, `PlayRunner(spec: PlaySpec, cursor: Cursor, client: McpClient, deps: PlayDeps)`: `load_or_create_cursor(demo_dir: Path, session: str, spec: PlaySpec, *, resume: bool = False) -> Cursor`, `write_cue(demo_dir: Path, cue: CueFile) -> Path`, `step_first(text: str) -> bool`, `step_pushes() -> int`, `step_cues() -> int` | `PlayDeps(demo_dir, home, hub_dir, terminal, clock, sleep, runner)` | stdlib, `demo.model`, `demo.manifest`, `demo.mcp_client`, `policy`, `attention`, `hub` |
| `core/lib/demo/herdr_mem.py` (`logic`) | Deterministic clock and in-memory `Herdr` passing `TerminalPlace` to `on_open` synchronously | `StepClock`, `MemoryHerdr(on_open=None, on_close=None)`: same methods as `herdr.Herdr` (`available`, `snapshot`, `do`, `read`, `send`, `keys`, `label`, `labels_of`, `labeled`) | optional tab lifecycle callbacks | stdlib, `demo.model`, `herdr` |
| `core/lib/demo/beats.py` (`logic`) | Load beat files in order, evaluate `after` checks, and render the docs beat table | `CheckContext`, `load_beats(beats_dir: Path) -> list[Beat]`, `verify_after(beat: Beat, ctx: CheckContext) -> list[str]`, `render_beats_table(beats: Sequence[Beat]) -> str` | `beats_dir`, `CheckContext` | stdlib, `demo.model`, `demo.manifest` |
| `core/lib/demo/standin.py` (`service`) | Validate Claude argv + `--mcp-config`, derive role via `TerminalPlace`, wire session/bridge/channels banner, run session | `StandinEnv`, `parse_launch(argv: Sequence[str], env: Mapping[str, str], demo_dir: Path, root: Path, *, place_info: TerminalPlace \| None = None) -> LaunchPlan`, `run_session(plan: LaunchPlan, streams: tuple[IO[str], IO[str]], deps: StandinEnv) -> int` | `argv`, `env`, `place_info`, `streams`, `StandinEnv(clock, sleep, screen, runner, os_home)` | stdlib, `launch_args`, `demo.model`, `demo.manifest`, `demo.preflight`, `demo.mcp_client`, `demo.play`, `instance`, `initiative`, `place`, `hub`, `herdr` |
| `core/lib/demo/tour.py` (`service`) | Headless in-process tour driver, second-home fingerprint, and PATH guard | `TourReport`, `install_path_guard(guard_dir: Path, *, skip: Sequence[str] = ()) -> str`, `guard_leaks(guard_dir: Path) -> list[str]`, `fingerprint_tree(folder: Path) -> dict[str, str]`, `run_headless(demo_dir: Path, ctx: MachineContext, out: IO[str], *, upto_beat: str = "") -> TourReport` | `demo_dir`, `MachineContext`, `out` | stdlib, `demo.*` (`model`..`standin`), `hubtools`, `hub`, `attention`, `paths` |
| `core/lib/demo/window.py` (`service`) | Second-window lifecycle (`up`, `down`, `reset`, `cue`, `tour [--auto]`) via injected process runner | `WindowDeps`, `up(resolved: ResolvedDemo, deps: WindowDeps) -> int`, `down(resolved: ResolvedDemo, deps: WindowDeps) -> int`, `reset(resolved: ResolvedDemo, deps: WindowDeps) -> int`, `cue_one(resolved: ResolvedDemo, beat_id: str, deps: WindowDeps, *, auto: bool = False) -> int`, `run_window_tour(resolved: ResolvedDemo, deps: WindowDeps, *, auto: bool = False) -> int` | `ResolvedDemo`, `WindowDeps(ctx, run_proc, clock, sleep, stdin, out)` | stdlib, `demo.model`, `demo.manifest`, `demo.seed`, `demo.preflight`, `demo.beats`, `place`, `herdr`, `attention` |
| `core/lib/demo/cli.py` (`service`) | Build `argparse` parser (`--dir` before or after subcommand) and dispatch commands | `CliDeps`, `build_parser() -> argparse.ArgumentParser`, `run_cli(argv: Sequence[str], deps: CliDeps) -> int` | `argv`, `CliDeps(ctx, run_proc, clock, sleep, stdin, out)` | stdlib, `demo.model`, `demo.manifest`, `demo.seed`, `demo.preflight`, `demo.tour`, `demo.window`, `paths` |
| `core/bin/demo.py` (entry) | Thin CLI entry point (`<= 35` lines): gather machine view and call `demo.cli.run_cli` | `main(argv: Sequence[str] \| None = None) -> int` | `argv` | stdlib, `demo.cli`, `demo.model`, `paths` |
| `bin/demo` (entry) | Thin bash wrapper (`<= 25` lines): follow symlinks to `ROOT_DIR`, `exec python3 "$ROOT_DIR/core/bin/demo.py" "$@"` | shell entry | CLI args | `python3` |
| `core/demo/bin/claude` (entry) | Scripted `claude` executable (`<= 85` lines): resolve `TerminalPlace` via `herdr-app ls` for `HC_TERMINAL_ID`, spawn validated `cos-mcp.py` with bridge-specific env over stdio pipes, and call `demo.standin.run_session` | `main(argv: Sequence[str] \| None = None) -> int` | process `argv` and `os.environ` | stdlib, `demo.standin`, `demo.preflight`, `demo.model`, `paths` |

## Tests

Every test runs offline inside `box.sh` with a temp `HOME`, temp `XDG_RUNTIME_DIR` and no real
Herdr or model. Each new module's own test file passes alone (`box.sh test -p 'test_<mod>.py'`) and
covers `>= 80%` of its library module (`>= 60%` for `core/demo/bin/claude`) in-process.

### Component unit tests

- `core/tests/test_launch_args.py`: every option class (`VALUES`, `LISTS`, `FLAGS`, `OPTIONAL`),
  `=` attached vs split forms, positional prompts after `--mcp-config=…`, `--`, missing value and
  unknown flag `ValueError` messages.
- `core/tests/test_demo_model.py`: `derive_key` length (`<= 16`) and character set, valid and
  malformed `.cos-demo`, play (`when`/`do`/`$ref`) and beat (`cue`/`after`) schema validation.
- `core/tests/test_demo_manifest.py`: atomic writes, `reserve_outside` vs `record_made` `(dev, ino)`
  checks, refusal to delete a `reserved`-only or replaced-inode path, clean removal of owned paths.
- `core/tests/test_demo_seed.py`: token substitution, symlink targets (`core`, `docs`, skills),
  `shop`/`blog` IM homes vs `acme` (no IM), `reset_state`, and TP's local git release repo builder.
- `core/tests/test_demo_preflight.py`: `--dir` > `COS_DEMO_DIR` > `${TMPDIR}/cos-demo-<uid>`;
  `$MANAGER_HOME` never selects `--dir`; every refusal (`/`, `$HOME`, inside `$HOME`, `ROOT`, live
  `$MANAGER_HOME`, live mod link target, unmarked folder with `manager.toml`, non-empty unmarked
  folder, folder under `CLAUDE.md`, `HC_SESSION` empty/`default`, primary Herdr home); env
  scrubbing keeping `XDG_RUNTIME_DIR`.
- `core/tests/test_demo_cli.py`: `init`, `status`, `rm` (including `--dir` before and after the
  subcommand, `rm` on missing dir = exit 0), `--headless`, and `core/bin/demo.py` `main()` called
  in-process.
- `core/tests/test_demo_mcp_client.py`: JSON-RPC handshake, `tools/list`, `tools/call` ok and
  `isError`, client notifications, interleaved server channel pushes, `.jsonl` observation records.
- `core/tests/test_demo_play.py`: `when` matching (`first`, `push`, `cue`, `typed`, `timer`), regex
  capture + `{"$ref": ...}`, `gate_check`, scoped `write` refusing symlink escape, allow-listed
  `run`, `expect` failure, cursor persistence, `--resume` skipping completed `first` and cues,
  refusal of crashed `in_flight` cue.
- `core/tests/test_demo_standin.py`: `parse_launch` rejecting missing/foreign `--mcp-config` or
  homes outside `<demo>`, role derivation across `manager` / `im.<i>` / `agent.<i>.<tab>` (two
  workers in `work/shop` distinguished via `TerminalPlace`) / `specialist.<home>.<class>`, OSC
  7501 + `Loading development channels` banner output, `"bridge": "claude"` (`CLAUDE_CODE_SESSION_ID`
  set, `COS_HARNESS` omitted) vs `"bridge": "pi"` (`CLAUDE_CODE_SESSION_ID` omitted,
  `COS_HARNESS=pi`, 36-char UUID written to `<hub_dir>/sessions/<terminal>`, `claude/channel/ready`
  sent), and `--resume` printing `resumed <id>`.
- `core/tests/test_demo_bin_claude.py`: `core/demo/bin/claude` `main()` called in-process with an
  injected child pipe pair, `herdr-app ls` `TerminalPlace` lookup, and error cases (unknown flag,
  missing `COS_DEMO_DIR`, bad config).
- `core/tests/test_demo_herdr_mem.py`: `StepClock` and `MemoryHerdr` parity with `herdr.Herdr`,
  synchronous `on_open(TerminalPlace, ...)` populating screen before `pass_channels_warning` reads
  it, and `on_close` hooks.
- `core/tests/test_demo_beats.py`: ordering, duplicate/malformed beat rejection, every `after`
  check evaluator, and `render_beats_table` markdown generation.
- `core/tests/test_demo_window.py`: `up`, `down`, `reset` (both window-open and window-closed
  sequences), `cue` (including `cues/<role>/<id>.json` drop and `advance_clock` short real sleep vs
  large timestamp backdate + `bus` tab cycle), `tour` and `tour --auto` against a recording
  `run_proc`: asserts exact scrubbed env on every `hc` and `herdr-app` call, F5 pointer +
  `layouts/main.json` + `install-mod` + `install-layout --switch`, `herdr-app shot` before `--auto`
  panel actions, tab closing by id (never by name), refusal when session/lease is not the demo's,
  and manifest tracking of `COS_HUB_DIR` and `herdr-core` state.
- `core/tests/test_demo_docs.py`: asserts `docs/DEMO.md`'s beats table equals
  `beats.render_beats_table(load_beats(...))`, `bin/demo` appears in `README.md`, `docs/DEMO.md`
  and `docs/GUIDE.md`, and the news note validates under `news.py`.

### Neighbour and process smoke tests

- `seed` + `preflight` + `cos.py check` (in `test_demo_cli.py`): initialized demo home passes
  `Cos.check` in-process and leaves zero files after `rm`.
- `standin` + `mcp_client` + `play` + real `hubtools.Server` (in `test_demo_standin.py`): two
  stand-ins connected to two in-memory `Server` instances exchange `send` -> channel push -> reply
  and survive close + `--resume`.
- `core/tests/test_demo_smoke.py`: spawns `core/demo/bin/claude` as a real subprocess, which spawns
  a real `core/bin/cos-mcp.py` child over stdio, with minimal JSON-backed `hc` and `herdr-app`
  shims in a temp bin dir (`core/tests/support/herdr_shims.py`) and the PATH guard for `claude` and
  `pi`. Proves executable permissions, argv translation, stdio framing, terminal label registration
  and observation logging.

### End-to-end tour beats (`core/tests/test_demo_tour.py`)

`test_demo_tour.py` discovers every `core/demo/tour/beats/*.json`, generates one `test_beat_<stem>`
method per file (replaying prefix beats in a fresh temp demo), and runs `test_full_tour` across the
whole list with a PATH guard and a second live-looking home alongside the demo.

| Beat range | Phase | Beats |
|---|---|---|
| `010`–`050` | D3 | `010-status`, `020-message`, `030-raise-answer-relay`, `040-open-close-agent`, `050-pi-permission` |
| `110`–`220` | TB | `110-bus-route-push`, `120-bus-dedupe`, `130-bus-handled`, `140-bus-delegated`, `150-bus-passed-attention-answer`, `160-bus-auto-pass`, `170-bus-unsure-branch`, `180-bus-unsure-root-replay`, `190-bus-lookup-drop-urgent`, `200-bus-fyi-listener`, `210-bus-missed-schedule`, `220-bus-source-health` |
| `310`–`380` | TH | `310-signals-wait-messages-now`, `320-durable-queue-down`, `330-worker-reaches-manager`, `340-handoff-brief`, `350-close-resume-by-id`, `360-exact-action-grant`, `370-wind-down`, `380-loop-waiting` |
| `410`–`460` | TS | `410-specialist-refused-interface`, `420-specialist-onboard`, `430-specialist-inputs-run-close`, `440-specialist-suspended-back`, `450-specialist-standing-leaf`, `460-specialist-owner-personal` |
| `510`–`530` | TP | `510-owner-profile-slice`, `520-update-migrate-stamp`, `530-update-rollback` |
| `990` | D3 | `990-nothing-leaked` (always last: verifies second home untouched and PATH guard clean) |

## Build order

### D1 · The demo home and its seed

- **Needs:** `f5`, `dz-x`
- **Paths:** `core/demo/seed`, `core/demo/README.md`, `core/lib/demo`, `core/bin/demo.py`,
  `bin/demo`, `core/tests/test_demo_*.py`
- **Proof:** `d="$(mktemp -d)/d" && python3 core/bin/demo.py init --dir "$d" && MANAGER_HOME="$d/home" python3 core/bin/cos.py check && python3 core/bin/demo.py rm --dir "$d" && ! test -e "$d"`
- **Deliver:**
  - `core/demo/README.md` and `core/demo/seed/`: Ann ("Ann's Bakehouse"), initiatives `shop`,
    `blog` (with initiative manager `manager.toml`, `mission.md`, `journal.md`, `.claude/settings.json`,
    `sources/PLAYBOOK.md`) and `acme` (no initiative manager), charters, `state.md`, D1
    `initiative.toml` (`notes = "cat README.md"`, `default = ["notes"]`), `policies/{defaults,shop,blog,acme}.json`,
    and `manager.toml` with `[instance] initiative_silent_after = 12`, `[pi] escalate_after = 1`
    and `[machine] key = "__DEMO_KEY__"`.
  - `core/lib/demo/{__init__,model,manifest,seed,preflight,cli}.py`, `core/bin/demo.py` and
    executable `bin/demo`: subcommands `init`, `status`, `rm` with `--dir` (accepted both before
    and after the subcommand), default `${TMPDIR:-/tmp}/cos-demo-<uid>`, all preflight refusals
    before any write, `.cos-demo` marker, `manifest.json` tracking outside paths, `os-home/`, and
    `work/shop` initialized as a local git repo (`user.email = ann@example.invalid`).
- **Tests to write:** `core/tests/test_demo_model.py`, `core/tests/test_demo_manifest.py`,
  `core/tests/test_demo_seed.py`, `core/tests/test_demo_preflight.py`,
  `core/tests/test_demo_cli.py`.
- **Unchanged:** every existing file in the repository, including `core/tests/golden/`.
- **Not in this phase:** Herdr calls, stand-in agents, plays, the tour, `up`/`down`/`reset`/`cue`,
  or seed files belonging to later tracks (bus, briefs, specialists, releases, `owner.toml`).

### D2 · The scripted stand-in agent

- **Needs:** `d1`
- **Paths:** `core/lib/launch_args.py`, `core/harness/pi/bin/claude`, `core/demo/bin`,
  `core/demo/plays`, `core/lib/demo`, `core/tests/test_demo_*.py`, `core/tests/test_launch_args*.py`
- **Deliver:**
  - `core/lib/launch_args.py`: move `VALUES`, `LISTS`, `FLAGS`, `OPTIONAL`, `WARN` and
    `arguments()` out of `core/harness/pi/bin/claude` (splitting a small helper so complexity is
    `<= 10` and `mypy --strict` passes while preserving exact return values and error messages);
    update `core/harness/pi/bin/claude` to import from `launch_args`.
  - `core/lib/demo/{mcp_client,play,standin}.py`, executable `core/demo/bin/claude` (`chmod +x`),
    and two-rule `core/demo/plays/sample.json`: parse Claude flags, resolve `TerminalPlace` from
    `herdr-app ls` by `HC_TERMINAL_ID` (or explicit `place_info`), validate `--mcp-config`'s `cos`
    entry, wire `bridge="claude"` (`CLAUDE_CODE_SESSION_ID=<uuid>`, no `COS_HARNESS`) vs
    `bridge="pi"` (no `CLAUDE_CODE_SESSION_ID`, `COS_HARNESS=pi`, `<hub_dir>/sessions/<terminal>`,
    `claude/channel/ready`), start the real `cos-mcp.py` over stdio (or attach to an in-memory
    `Server`), emit OSC 7501 (`app=claude-code`), banner `scripted stand-in · no model · <role>`
    and `Loading development channels` when channels are enabled, run `when -> do` rules and
    `cues/<role>/<id>.json`, log every tool result, push and gate check to `<demo>/log/<role>.jsonl`,
    and persist cursors in `<demo>/sessions/<id>.json` for `--resume`.
- **Tests to write:** `core/tests/test_launch_args.py`, `core/tests/test_demo_mcp_client.py`,
  `core/tests/test_demo_play.py`, `core/tests/test_demo_standin.py`,
  `core/tests/test_demo_bin_claude.py`.
- **Unchanged:** `core/tests/test_pi_harness.py` and all other existing tests; `core/demo/seed/`;
  `core/bin/demo.py`; `core/tests/golden/`.
- **Not in this phase:** play content beyond `sample.json`; wiring `<demo>/bin/claude` into the
  seed; the tour.

### D3 · The tour, headless

- **Needs:** `d2`
- **Paths:** `core/demo/tour`, `core/demo/plays`, `core/demo/seed`, `core/lib/demo`,
  `core/bin/demo.py`, `core/tests/support`, `core/tests/test_demo_*.py`
- **Proof:** `python3 core/bin/demo.py --headless --dir "$(mktemp -d)/d"`
- **Deliver:**
  - Update `core/demo/seed/` and `seed.py` to link `<demo>/bin/claude` and configure `launcher =
    "claude"` plus `env` (`COS_DEMO_DIR`, `PATH` starting with `<demo>/bin`) and `[parts]`
    (`notes`, `manager`) on `shop` and `blog` (workers are never listed in `[parts]`; they are
    opened via `open_agent`; `acme` keeps only `notes`), while keeping `cos.py check` green.
  - `core/lib/demo/{herdr_mem,beats,tour}.py` (configuring `Hub.claude_session` / `bridge_session`
    directly on `Hub` instances without touching `os.environ`, and isolating UI-poll clocks from
    `StepClock`), `core/demo/plays/{manager,im.shop,im.blog,agent.shop.review,agent.shop.gate}.json`,
    and `core/demo/tour/beats/{010-status,020-message,030-raise-answer-relay,040-open-close-agent,050-pi-permission,990-nothing-leaked}.json`.
  - `core/tests/support/{__init__,herdr_shims}.py`: shared test shims (`hc` and `herdr-app` backed
    by a JSON state file) for the process-level smoke test.
  - `bin/demo --headless [--dir <path>]` in `demo/cli.py`: runs `tour.run_headless`, prints `PASS`
    or `FAIL` per beat, exits non-zero if any beat fails.
- **Tests to write:** `core/tests/test_demo_herdr_mem.py`, `core/tests/test_demo_beats.py`,
  `core/tests/test_demo_tour.py` (dynamic per-beat tests + `test_full_tour`),
  `core/tests/test_demo_smoke.py` (subprocess `core/demo/bin/claude` + real `cos-mcp.py` + shims +
  PATH guard).
- **Unchanged:** `core/tests/test_cos.py` and all other existing tests; `core/tests/golden/`.
- **Not in this phase:** beats for unbuilt features (bus, log queues, wind-down, specialists,
  updates, owner profile); the real Herdr window (`up`/`down`).

### D4 · The demo window

- **Needs:** `d3`
- **Paths:** `bin/demo`, `core/bin/demo.py`, `core/lib/demo`, `core/demo/herdr`, `core/launchers`,
  `core/tests/test_demo_*.py`
- **Deliver:**
  - `core/demo/herdr/{settings.json,programs.json,layouts/main.json}` and
    `core/demo/herdr/tour/{mod.json,main.js}`.
  - `core/launchers/linux/chief-of-staff-demo.desktop` (and a short note in
    `core/launchers/README.md`), rendered only into `<demo>/chief-of-staff-demo.desktop`.
  - `core/lib/demo/window.py` and `cli.py` subcommands `up` (default when `bin/demo` runs with no
    command and without `--headless`), `tour [--auto]`, `cue <beat|next>`, `reset`, `status`,
    `down`, `rm`: start core (`hc server status`) and detached `herdr-app` with scrubbed demo place
    env (`HERDR_APP_NO_UPDATE=1`, `HERDR_TELEMETRY=0`, `DO_NOT_TRACK=1`, `HERDR_APP_NO_SOUND=1`),
    write F5's pointer, run `attention.py install-mod` and `install-layout --switch` against
    `<demo>/.herdr`, record `window.json` and `manifest.json` entries, open `👑 manager` (with a
    `tour` tab, and a foreground `bus` tab when `[signals] engine = "bus"`) plus initiative spaces
    via `cos run`, handle `advance_clock` (real sleep `<= 15` s; timestamp backdate + `bus` tab
    cycle `> 15` s) and `reset` (both window-open and window-closed), force a draw via
    `herdr-app shot` before `--auto` panel actions, and in `down` / `rm` refuse unless the resolved
    session and lease belong to the demo and close tabs by id.
- **Tests to write:** `core/tests/test_demo_window.py` (and extended CLI dispatch cases in
  `core/tests/test_demo_cli.py`). No real `hc` or `herdr-app` is ever started by a test.
- **Unchanged:** all existing tests; `core/launchers/linux/chief-of-staff.desktop`;
  `core/tests/golden/`.
- **Not in this phase:** `--live` / `--model` real pi sessions; starting a real Herdr process in
  tests; installing desktop entries into `~/.local/share/applications`.

### TB · The tour: the bus

- **Needs:** `d3`, `b9`
- **Paths:** `core/demo`, `core/lib/demo`, `core/lib/bus`, `core/bin/cos-bus.py`,
  `core/tests/test_demo_*.py`, `core/tests/test_bus_*.py`
- **Deliver:**
  - Seed (`[signals] engine = "bus"` with seconds waits, `feed/{events.jsonl,books.json,decisions.json,health.json}`,
    `home/sources/*.{py,toml}`, `home/signals/tree.py` with every node and leaf type,
    `home/signals/fixtures/*.json`), play rules, and beats `110` through `220` covering: event →
    tree → route → queue → push; dedupe; handled; delegated; passed twice → Attention → owner
    answers; auto-pass on time; unsure in a branch and at the root (manager adds a rule, runs
    fixtures and replay); lookup, drop and digest, with an urgent twin never dropped; FYI listener;
    missed schedule (`once` vs `skip`); source down and up.
  - Wire `bus.service.Service.tick` (with `StepClock`) into `demo/tour.py` and `bus_cmd` /
    `release_feed` / `set_json` cues into `demo/beats.py` and `demo/play.py`.
  - Fix any bug the tour finds in `core/lib/bus/` or `core/bin/cos-bus.py`, each with its own unit
    test in `core/tests/test_bus_*.py`.
- **Tests to write / extend:** `core/tests/test_demo_beats.py`, `core/tests/test_demo_seed.py`
  (plus `core/tests/test_demo_tour.py` picking up `110`–`220` automatically), and regression tests
  in `core/tests/test_bus_*.py` for any bus fix.
- **Unchanged:** frozen pre-Vision tests; `core/tests/golden/`.
- **Not in this phase:** beats of messages/lifecycle, specialists or packaging/profile.

### TH · The tour: messages and lifecycle

- **Needs:** `tb`, `h8`, `l1`, `l2`, `l3`
- **Paths:** `core/demo`, `core/lib/demo`, `core/lib/hubtools`, `core/lib/message_queue.py`,
  `core/lib/message_log.py`, `core/lib/winddown.py`, `core/lib/action_grants.py`,
  `core/lib/loops.py`, `core/tests/test_demo_*.py`, `core/tests/test_hub_*.py`,
  `core/tests/test_message_*.py`, `core/tests/test_winddown*.py`,
  `core/tests/test_action_grants*.py`, `core/tests/test_loops*.py`
- **Deliver:**
  - Seed (`[hub] messages = "log"`, `[cos] stop = "wind-down"` with 8 s timeout,
    `home/briefs/shop-pricing.md`, `home/reports/shop-pricing.md`, `[loops.worker_loop]` in `shop`),
    play rules, and beats `310` through `380` covering: signals wait while messages arrive at once
    without moving the signals cursor; durable queue while `blog` is down (urgent signal passes up,
    messages arrive before signals on start, `read_messages` advances the bookmark); worker reaches
    the manager with `im.shop` copied; hand-off as a brief and completion by a `report` with `re`
    (no `inbox/` file); `close_agent` returning the session id + `open_agent(resume=<id>)` resuming
    at the saved cursor without re-sending the brief; exact-action approval (owner click allows
    exact command once, second prompt asks again, a different command never passes); wind-down
    (`ready_to_stop` stops cleanly, timeout stops nothing, `--now` stops immediately); loop waiting
    and recovery.
  - Fix any bug the tour uncovers in the listed hub/lifecycle modules, each with a unit test in the
    matching `test_*.py` file.
- **Tests to write / extend:** `core/tests/test_demo_beats.py` (plus `310`–`380` in the tour) and
  regression tests in the owning `test_hub_*.py` / `test_message_*.py` / `test_winddown*.py` /
  `test_action_grants*.py` / `test_loops*.py` modules.
- **Unchanged:** frozen pre-Vision tests; `core/tests/golden/`.
- **Not in this phase:** beats of specialists or updates/profile.

### TS · The tour: specialists

- **Needs:** `th`, `s9`, `i1`
- **Paths:** `core/demo`, `core/lib/demo`, `core/lib/specialists`, `core/lib/skillstore`,
  `core/tests/test_demo_*.py`, `core/tests/test_specialists_*.py`, `core/tests/test_skillstore_*.py`
- **Deliver:**
  - Seed (`home/store/specialists/{flyer,support}/`, passing interfaces for `shop` and `owner`,
    incomplete interface for `blog` missing `logo.txt`, standing `support` route leaf in `shop`'s
    branch of `signals/tree.py`), play rules (`specialist` allow-listed CLI steps and specialist
    role plays), and beats `410` through `460` covering: launch refused for `blog` naming missing
    `logo.txt`; two-step onboarding into cos and to `blog` with the owner's yes; launch refused on
    missing `title` input, then running and filing its deliverable, job record and transcript +
    assembly manifest on close; suspension when `shop`'s `brand.json` is removed and recovery when
    restored; standing `support` specialist receiving `shop` support events as a route leaf;
    opening `flyer` for Ann personally under `owner/specialists/flyer/`.
  - Fix any bug the tour uncovers in `core/lib/specialists/` or `core/lib/skillstore/`, each with a
    unit test in `test_specialists_*.py` or `test_skillstore_*.py`.
- **Tests to write / extend:** `core/tests/test_demo_seed.py`, `core/tests/test_demo_beats.py`
  (plus `410`–`460` in the tour), and regression tests for any specialist/skillstore fix.
- **Unchanged:** frozen pre-Vision tests; `core/tests/golden/`.
- **Not in this phase:** beats of updates and the owner profile.

### TP · The tour: updates and the profile

- **Needs:** `ts`, `p11`, `i2`
- **Paths:** `core/demo`, `core/lib/demo`, `core/lib/release`, `core/lib/owner`, `core/lib/wiring`,
  `core/tests/test_demo_*.py`, `core/tests/test_release_*.py`, `core/tests/test_owner_*.py`,
  `core/tests/test_wiring_*.py`
- **Deliver:**
  - Seed (`home/owner.toml`, `.cos/` wiring and `version.toml` at `1.7.0`, and `seed.build_release_repos`
    creating local temp git repos under `<demo>/feed/releases/` with `v1.7.0`, `v1.8.0` carrying
    notes + idempotent auto migration `1.8.0-shop-note.toml`, `v1.8.1` security release, and a
    failing-migration candidate in a separate repo), play rules, and beats `510` through `530`
    covering: owner profile slice in `initialize` instructions (`Ann`, `English`, `Europe/London`
    for workers; `Ann's Bakehouse` and `tools` only for managers); `cos_update` signal (`important`
    for `1.8.0`, `urgent` for `1.8.1`) → manager explains notes → owner's yes → `cos update` runs
    migration (running `cos migrate` twice changes nothing) → `.cos/version.toml` stamp moves;
    update whose migration fails rolls `.cos/root` back and keeps the prior stamp.
  - Fix any bug the tour uncovers in `core/lib/release/`, `core/lib/owner/` or `core/lib/wiring/`,
    each with a unit test in `test_release_*.py`, `test_owner_*.py` or `test_wiring_*.py`.
- **Tests to write / extend:** `core/tests/test_demo_seed.py`, `core/tests/test_demo_beats.py`
  (plus `510`–`530` in the tour), and regression tests for any release/owner/wiring fix.
- **Unchanged:** frozen pre-Vision tests; `core/tests/golden/`.
- **Not in this phase:** `docs/DEMO.md` and `README.md` (owned by D5).

### D5 · The demo guide

- **Needs:** `d4`, `tp`
- **Paths:** `docs`, `README.md`, `core/news`, `core/tests/test_demo_docs*.py`
- **Proof:** `grep -q "bin/demo" README.md docs/DEMO.md`
- **Deliver:**
  - `docs/DEMO.md`: what the demo shows, the three commands (`./bin/demo`, `./bin/demo tour`,
    `./bin/demo rm`, plus `./bin/demo --headless` without Herdr), the beats table generated by
    `beats.render_beats_table`, a clear section stating "The agents are scripted (no model, no
    account, no network)", how every trace is removed from `manifest.json`, and the tested Herdr
    versions (`herdr-app 0.1.21`, `hc 0.1.23`).
  - A "Try the demo" section in `README.md`, a pointer in `docs/GUIDE.md`, a valid news note in
    `core/news/YYYY-MM-DD-demo.md`, and updated `## Status` lines across `docs/design/*.md` stating
    what was built and what waits for a live run.
- **Tests to write:** `core/tests/test_demo_docs.py`.
- **Unchanged:** all code under `core/lib/`, `core/bin/` and `core/demo/`; `core/tests/golden/`.
- **Not in this phase:** any code change outside `core/tests/test_demo_docs*.py`.

## Rules for whoever builds this

1. Read `docs/design/vision.md` and this file before writing a line. For TB, TH, TS and TP, read
   the owning track's design and already-merged modules so seed files use the exact shipped schemas.
2. Build only the current phase; its "Not in this phase" and `Paths` lists are binding.
3. Public repository: use only `Ann`, `"Ann's Bakehouse"`, `shop`, `blog`, `acme`, `*.example` and
   `ann@example.invalid`. Never write a real name, host, e-mail or a `/home/...` or `/Users/...`
   path in code, seed files, tests, docs or commit messages.
4. Python 3.9, standard library only, `from __future__ import annotations`. New files hold at most
   400 lines, functions at most 50 lines, complexity `<= 10`, at most 4 positional and 6 total
   parameters, boolean parameters keyword-only, full type hints (`mypy --strict`) and docstrings.
5. Purity and naming: nothing in `core/lib/demo/` reads `os.environ`, `time.*`, `datetime.*`,
   `Path.home()` or `Path.cwd()` directly; no module shares a standard library module name; never
   put `mock`, `dummy`, `lorem`, `todo`, `fixme`, `xxx` or `hack` in non-test Python files; every
   `.py`, `.toml`, `.json` and `.js` under `core/demo/` must parse cleanly and pass Ruff (`sys.stdout.write`
   instead of `print` in `core/demo/seed/**/*.py`).
6. Run tests only inside the build box (`box.sh test`). Never run
   `bin/demo` without `--headless` and a temp `--dir`; never touch a real home, real Herdr, real
   session, credentials file or the network. Never weaken a gate (`noqa`, `type: ignore`, skip, or
   snapshot regeneration).

## Not built by an unattended run

- Running `./bin/demo` and `./bin/demo tour --auto` on a real display to verify the second Herdr
  window visually, and running `herdr-app check core/demo/herdr/tour` against the installed desktop
  binary.
- Checking optional `setWindowTitle("chief-of-staff demo")` and desktop taskbar grouping on a live
  Herdr release.
- The `--live` tier (initiative managers and workers driven by a cheap `pi` model) and
  `--live-manager`.
- Installing `chief-of-staff-demo.desktop` or a macOS `.app` bundle into the user's own
  applications folder.
