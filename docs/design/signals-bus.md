# Design: the signals bus

## Status

Design for the Signals bus track (`B1`–`B9`, `I1`, `I2`, `TB`) of the Vision build. Read beside
`docs/design/vision.md`; where the two disagree, `vision.md` wins. The classic watch is built;
B1–B9, I1, I2 and TB are not built in this checkout. Enabling the bus and its service on a real
home waits for the owner after the bus is built. Names in examples are made up: the owner is Ann;
her initiatives are `shop`, `blog` and `acme`.

## Why

Today each home runs its own `signals.py --wait` loop (or hub watch thread), polls in-process
Python `Source` classes, decides the initiative inside each source with an unchecked `tag` string,
dedupes in each source's own `memory` dict, and flushes one flat queue to one session. When an
agent forgets to re-arm the classic watch, signals stop arriving. When an initiative manager is
down, nothing routes around it. When two sources emit the same event or a wrong tag, duplicates and
orphan tags land in the journal.

The signals bus turns that into one pipeline per install:

`sources → ingest (id + dedupe) → decision tree → router → one append-only log → per-listener connector → hub push, with claim or pass`

One user service runs every source in a child process with only its declared secrets and an
approved file hash. The install's `signals/tree.py` classifies events on structured facts without
putting raw event text into rules. Every listener (`manager`, `im.<initiative>`, and standing
specialists) gets a durable cursor on one log, and every owner-routed event has one current owner
that resolves it (`handled`, `delegated`, `passed`) or passes it up on time until it becomes an
Attention item for Ann.

## What is decided

1. **One switch, off by default.** `<manager home>/manager.toml` gains `[signals] engine = "watch"
   | "bus"`, defaulting to `"watch"`. Initiative homes inherit `[signals]` from their parent
   `manager.toml`. Nothing uses an environment variable to select the engine.
2. **Additive in `watch.py`, everything else beside.** `Signal` gains `key` and `facts`,
   `Signal.record` adds `id` and `facts`, and `Watch._queue` drops repeated keyed ids (`B1`).
   `Watch.flush`, `Watch.wait` and `render` do not change. The log, tree, router, runner, service
   and connector live in `core/lib/bus/`.
3. **One log per install.** `<manager home>/.signals/bus/log/YYYY-MM.jsonl` (UTC month),
   append-only, with one global monotonic integer `seq` starting at `1` stored in `log/head` under
   an exclusive `flock` on `log/append.lock`. Closed past months compress to `YYYY-MM.jsonl.gz`.
   Every entry carries `seq`, `ts`, `type`; the only entry types are `event`, `delivery`,
   `resolve`, `message`, `drop`, `dead`, `source`.
4. **Event fields.** An `Event` keeps `kind`, `text`, `action`, `tag`, `level`, `within` (plus
   `source` and `ts`) and adds `id`, `facts`, `labels`, `classified_by`, `confidence`.
5. **Two cursors plus held lists per listener.** `<bus>/bookmarks/<listener>.json` stores
   `{"signals": seq, "messages": seq, "held_signals": [...], "held_messages": [...]}` (plus optional
   segment byte-offset hints), guarded by an exclusive `flock` on `<listener>.lock`. Delivering a
   message never moves `signals`. When `Connector` advances past a non-pushed item (`Keep()`
   `role = "briefing"` signal or quiet `kind = "report"` message), it records that entry's `seq` in
   `held_signals` or `held_messages`; `waiting.waiting()` keeps returning held items alongside
   entries after the cursor, and `waiting.take()` (`read_messages`) clears the held lists. A
   listener's initial cursor is `log.tail_seq()` when first registered, so pre-registration history
   is never replayed while later events collect even when no session runs.
6. **Stable listener names.** `manager`, `im.<initiative>`, `specialist.<initiative>.<name>`, and
   `agent.<session>` (keyed by session id so a worker's queue survives close and resume; never a
   terminal id). `"owner"` marks the Attention end of an owner chain and has no session connector.
7. **Push advances the cursor; claims guard owned work.** When a listener's channel write succeeds,
   `Connector` advances that cursor (preserving skipped briefing/report `seq`s in `held_*`). Because
   MCP channel notifications are unacknowledged, every owner-routed event also remains open in
   `claims` until `resolve(event, outcome, note)` or auto-pass, and remains visible in `status`.
8. **Batch wake on first due signal.** For a listener, once at least one waiting non-briefing
   signal (`role in ("owner", "fyi")`) has `due <= now`, all waiting non-briefing signals for that
   listener push together, urgent first then oldest `ts`. Messages push immediately and never flush
   waiting signals. A `report` message stays quiet: recorded in `held_messages`, counted, and
   returned by `read_messages`, never pushed.
9. **Catch-up order and long-absence digest.** Returning from downtime, a session receives unread
   messages first, then waiting signals. When waiting signals span at least `long_absence` seconds
   (default `14400`) and include non-urgent items, `urgent` signals render in full and non-urgent
   signals collapse into a digest grouped by `kind` with their event ids.
10. **One service per install, holding `watch.lock`.** `cos-bus.py` runs from the manager home,
    holds `<bus>/service.lock`, and holds `.signals/watch.lock` in the manager home and every
    initiative home so classic `signals.py --wait` exits `3` and never double-polls stateful
    sources. `cos.end_old_watch` leaves both `cos-mcp.py` and `cos-bus.py` lock holders alone.
11. **One-time carry-over.** On its first tick with `engine = "bus"`, the service copies per-source
    `memory` and `last_poll` and ingests `pending` records from `<home>/.signals/state.json` (source
    name `<stem>`) and `initiatives/<i>/.signals/state.json` (source name `<i>.<stem>`), then writes
    `<bus>/carried_over.json` so it never runs twice. Local drops in `.signals/inbox/*.json` are
    also ingested on every tick.
12. **Out-of-process sources, legacy adapter and scoped loading.** Every source runs as a child
    process through `bus/proc.py` with a scrubbed base environment (`PATH`, `HOME`, `USER`,
    `LOGNAME`, `LANG`, `LC_ALL`, `TZ`, `TMPDIR`, `SYSTEMROOT`, `PYTHONPATH`, `PYTHONIOENCODING`,
    `COVERAGE_PROCESS_START`, plus the place's runtime variables `COS_HUB_DIR`, `HERDR_HOME`,
    `HERDR_APP_HOME`, `HC_SESSION`, `XDG_RUNTIME_DIR`), injected `MANAGER_HOME` (`target_home`) and
    `COS_ROOT` (`root`), plus only its declared `secrets`, and a timeout. `bus/legacy_source.py` is
    a pure library module (no `if __name__ == "__main__":`, output via `sys.stdout.write`) invoked
    via `python3 -c` importing `bus.legacy_source.main` so no file inside `core/lib/bus/` is
    executed directly. `source_spec.load_all` loads `(core/sources/, core/bus-sources/, sources/)`
    for the manager home as `<stem>` (skipping `initiative_inbox` and `0`-class files) and loads
    `(core/sources/, initiatives/<i>/sources/)` for each initiative manager home as `<i>.<stem>`
    with `scope = <i>`. An empty `.py` file in `<home>/sources/` or `initiatives/<i>/sources/`
    disables the core source of the same stem in that scope.
13. **Source wire protocol.** `stdin`: one JSON line `{"bookmark": …, "config": {"name": …,
    "home": …, "manager_home": …, "root": …, "scope": …}, "now": float}`. `stdout`: zero or more
    event JSON lines and an optional final `{"bookmark": …}` line. Exit `0` with valid JSON is a
    good poll; non-zero exit, timeout, or malformed output increments `failures` without advancing
    `bookmark`. Three failures in a row emit one `source` log entry (`event = "down"`) and one
    `source_down` signal event; the next good poll emits `event = "up"` and `source_up`.
14. **Flat sidecar declaration and canonical names.** Native sources pair `<stem>.py` with
    `<stem>.toml` in the `flat_toml` subset: `schedule`, `secrets`, `timeout`, `on_missed`,
    `access = "read"`, and optional `replaces = ["<legacy_name>"]`. Canonical source names are
    `<stem>` at the manager root (`sources/<stem>.json`, `seen/<stem>.json`) and `<i>.<stem>` for
    any initiative-scoped source (`sources/<i>.<stem>.json`, `seen/<i>.<stem>.json`), which never
    collide because `<stem>` contains no dot; scoped sources force `facts["initiative"] = <i>`.
15. **Exact-hash code approval.** Install programs (`sources/<stem>.py`,
    `initiatives/<i>/sources/<stem>.py`, `signals/lookups/<stem>.py`) run only when the sha256 of
    `<py>` plus optional `<toml>` matches `<bus>/approved.json` (keyed by that home-relative `.py`
    path), recorded by `cos-bus.py approve <target>` via `source_spec.approve_program` (which does
    not require `schedule` on lookup `.toml` files). `<target>` accepts the relative path,
    `lookup:<stem>`, `<i>.<stem>`, or bare `<stem>`. Framework files under `<root>/core/` are
    trusted unless overridden in `<home>`. An unapproved source is skipped and emits
    `source_unapproved` once per hash.
16. **Closed schedule grammar and DST.** Five forms only: `every <N><s|m|h>`, `daily HH:MM`,
    `weekly <mon..sun> HH:MM`, `monthly <1..31> HH:MM` (clamped to month end), and
    `monthly last-workday HH:MM` (Monday–Friday, no holiday calendar), evaluated in the owner's
    `ZoneInfo` (`owner.toml` correction when set, else inferred from `TZ`, `/etc/timezone`,
    `/etc/localtime`, or `UTC`). Spring-forward gaps advance to the post-gap instant once; autumn
    folds fire on `fold=0` only.
17. **Missed runs.** `every` schedules run once and set `next_run = now + interval`. Calendar
    schedules within `60` seconds of `next_run` count as on-time; later than `60` seconds,
    `on_missed = "once"` (default) fires once however many slots passed, and `"skip"` jumps to the
    next future slot.
18. **Event ids and dedupe.** With `key` set, `id = "<source>:<key>"` and repeats in the source's
    bounded `Seen` window (`500` ids) are dropped at ingest and counted for the digest. With
    `key = None`, `id = "<source>:<ts_ms>-<n>"` is unique and never deduped.
19. **Tree boundary: rules never see text.** `<manager home>/signals/tree.py` exports `ROOT`.
    `Rule` and `Pick` receive `RuleInput(source, kind, level, facts)` without `text` or `action`;
    `Lookup` receives `facts` only. Only `Model`'s owner-supplied `ask(event)` callable receives
    `Event`. A missing or broken `tree.py` falls back to routing everything to `manager` and
    returns the problem string (reported once).
20. **Labels and legacy `tag`.** Matched branch names join with `/` (for example
    `shop/payments/routine`), plus any extra leaf `labels`. `classified_by` is `"source"`,
    `"rule:<node>"`, `"lookup:<node>"` or `"model:<node>"`; confidence starts at `1.0` and takes
    the minimum across visited `Model` nodes. A source-emitted `label` skips the tree only when it
    names an existing leaf path in `ROOT`. A legacy `tag` never skips the tree: when non-empty it
    populates `facts["initiative"]` (if absent) and enters `ROOT`. Core ships no tag alias table.
21. **Leaves, briefing holds and the urgent guard.** Four leaves:
    `Route(owner_chain, fyi, level, within, labels)`, `Keep()`, `Raise(kind)`, `Drop(reason)`.
    `Keep()` writes a `delivery` to `manager` with `role = "briefing"` — it has no owner claim, is
    never passed to `resolve`, is recorded in `held_signals` if `Connector` advances past it, and is
    returned and cleared from `held_signals` by `waiting.take()` (`read_messages`). Reaching `Drop`
    at `level == "urgent"` refuses the drop (`drop_refused = True`) and routes to the branch owner
    at `urgent`.
22. **Unsure vs dead letter.** `UNSURE` inside branch `<i>` routes to `(im.<i>, manager)` when
    `im.<i>` exists, else `(manager,)`; `UNSURE` at the root routes to `(manager,)` with label
    `"unclassified"`. When no branch matches (`Pick`/`Lookup` with `unsure=None`) or a `Route`
    names no known listener, the router emits a `dead` entry plus a dead-letter delivery to
    `manager`.
23. **Claim or pass, Attention handoff and configurable waits.**
    `resolve(event, handled | delegated | passed, note)` acts only on events owned by the caller;
    `note` is required on `handled` and `passed` and optional on `delegated`. `delegated` keeps the
    caller as owner and resets its timer while its worker runs; `passed` moves ownership to the next
    listener in `owner_chain` with `due = ts`, or at the chain's end emits an Attention delivery
    (`to = "owner"`, `role = "attention"`, `attention_kind = "decision"`) that the hub raises
    through `attention.raise_item` using deterministic key `bus-<slug>-<sha1_8>` under
    `bookmarks.lock(marks_dir, "owner")`. All waits come from `[signals]` settings (`wait_urgent`,
    `wait_important`, `wait_info`, `pass_urgent`, `pass_important`, `pass_info`, `day_ends`,
    `long_absence`), never hardcoded constants.
24. **Heartbeats, down owners and paused initiatives.** Connectors write
    `<bus>/listeners/<listener>.json` (`pid`, `terminal`, `hub`, `ts`) through `bus/bookmarks.py`,
    which also provides `live_listeners` (`pid_alive(pid)` with `now - ts <= 30`) to both
    `bus/service.py` and `bus/connector.py`. The service never talks to Herdr. When an owner is down
    (including a stopped initiative), `urgent` owned events pass up at once, while `important` and
    `info` events wait in its queue until their normal `pass_*` timer expires. Listeners without
    `--channel` collect in their queue and are never typed into with `hc send`.
25. **Lookup and Model nodes.** Lookups run via `bus/proc.py` from `<home>/signals/lookups/` with
    declared secrets, read-only access, a `10` s default timeout, hash approval, and per-event
    caching; errors or timeouts yield `UNSURE`. `Model` is a protocol only (`ask(event) ->
    ModelAnswer(choice, confidence)`): below `threshold` it yields `UNSURE` and never acts. The
    framework ships no model client and makes no network call.
26. **Replay over legacy logs.** `replay` evaluates logged `event` entries carrying `facts` and
    reports the count of skipped pre-`B1` records without guessing facts.
27. **Standing specialists and `cos_update`.** `specialist.<initiative>.<name>` is valid in a
    `Route` leaf only inside `<initiative>`'s branch and when the specialist registry confirms a
    standing, available instance (`I1`). `core/bus-sources/cos_update.py` (`replaces = ["update"]`)
    runs daily over `core/lib/release/updates.py` while `core/sources/update.py` stays for `watch`
    (`I2`).

## Words

- **Event**: one normalized fact-carrying record (`Event`) produced by a source or `cos-bus.py
  emit` and written as `type = "event"` in the log.
- **Listener**: a stable recipient (`manager`, `im.<initiative>`, `specialist.<initiative>.<name>`,
  `agent.<session>`) with its own two-cursor bookmark file.
- **Owner chain**: the ordered tuple of listeners responsible for acting on a routed event, one
  current owner at a time, ending with `"owner"` (an Attention item).
- **FYI listener**: a recipient on a `Route` leaf (`role = "fyi"`) that receives a copy of the
  event and owes no `resolve` call.
- **Branch**: the top-level segment of the matched tree path (`path[0]`, such as `"shop"`), naming
  whose initiative manager owns `UNSURE` and which standing specialists may appear in leaves.
- **Dead letter**: an event whose tree evaluation matched no branch (`unsure=None`), named only
  unknown or cross-branch listeners, or could not be delivered; logged as `type = "dead"` and
  routed to `manager`.

## What a fork that changes nothing sees

Nothing. With `[signals]` absent or `engine = "watch"` in `manager.toml`:

- `signals.py --wait`, `signals.py --flush`, `signals.py --try`, `signals.py --list` and
  `COS_HUB_SIGNALS=1` run the existing `Watch` code path and produce byte-identical output.
- `Signal.record` adds `id` and `facts` in `.signals/state.json` and `.signals/log.jsonl`; existing
  sources pass `key=None`, so nothing is deduped and `render()` output is unchanged.
- No `.signals/bus/` directory is created, `cos-bus.py tick` refuses to poll, the hub starts no
  `Connector`, `resolve` is absent from `tools/list`, `read_messages` and `status` return today's
  exact shapes, and `core/tests/golden/` for `engine = "watch"` is untouched.

## Data and files

### Settings in `<manager home>/manager.toml`

Parsed with `flat_toml.loads` (flat section keys, integers in seconds, strings):

```toml
[signals]
# How signals are polled and delivered: "watch" (classic) or "bus" (the signals bus service).
engine = "watch"
# Optional overrides (all durations in seconds; defaults shown):
# wait_urgent = 0
# wait_important = 600
# wait_info = 3600
# pass_urgent = 900
# pass_important = 7200
# pass_info = 0          # 0 = pass at day_ends in the owner's time zone; > 0 = seconds (demo: 9)
# day_ends = "18:00"
# long_absence = 14400
```

### Runtime and durable state in `<manager home>/.signals/bus/`

```text
<home>/.signals/bus/
  log/2030-03.jsonl            active UTC month segment (append-only JSON lines)
  log/2030-02.jsonl.gz         closed month segment, gzip-compressed
  log/head                     last assigned integer seq ("418\n")
  log/append.lock              flock guarding seq allocation, write, and month compression
  bookmarks/manager.json       {"signals": 412, "messages": 418, "held_signals": [405],
                                "held_messages": [408], "signals_pos": ["2030-03.jsonl", 98120]}
  bookmarks/manager.lock       flock guarding bookmark and held-list updates per listener
  bookmarks/im.shop.json       {"signals": 405, "messages": 410, "held_signals": [], "held_messages": []}
  bookmarks/owner.json         {"signals": 401, "messages": 0, "held_signals": [], "held_messages": []}
  bookmarks/owner.lock         flock serializing Attention raises between resolve() and Connector
  listeners/manager.json       {"pid": 48210, "terminal": "t1", "hub": "channel", "ts": 1899900012.5}
  sources/orders.json          {"bookmark": {"cursor": "ord_99"}, "last_run": 1899900000.0,
                                "next_run": 1899900300.0, "failures": 0, "down": false}
  sources/shop.initiative_inbox.json  scoped core/install source state ("<i>.<stem>")
  seen/orders.json             {"ids": ["orders:ord_98", "orders:ord_99"]}
  seen/shop.orders.json        {"ids": ["shop.orders:ord_12"]}
  approved.json                {"sources/orders.py": {"sha256": "9f2a…", "approved_at": 1899890000.0},
                                "initiatives/shop/sources/orders.py": {"sha256": "4c10…", "approved_at": 1899890005.0},
                                "signals/lookups/in_books.py": {"sha256": "7b81…", "approved_at": 1899890010.0}}
  carried_over.json            {"ts": 1899890100.0, "sources": 6, "pending": 1}
  digest_state.json            {"last_day": "2030-03-10"}
  status.json                  snapshot read by `cos-bus.py status`
  service.lock                 non-blocking flock with cos-bus.py pid
```

### Install files under `<manager home>/`

`sources/orders.toml` (beside `sources/orders.py`; Lookup sidecars in `signals/lookups/<name>.toml`
use `timeout`, `secrets`, `access = "read"` and omit `schedule`):

```toml
schedule = "every 5m"          # every Ns|Nm|Nh | daily HH:MM | weekly mon HH:MM |
                               # monthly 1..31 HH:MM | monthly last-workday HH:MM
secrets = ["SHOP_API_KEY"]
timeout = 30
on_missed = "once"             # once | skip
access = "read"
```

Source stdin/stdout wire lines (`core/templates/bus-source.py`):

```json
{"bookmark": {"cursor": "ord_98"}, "config": {"name": "orders", "home": "/tmp/ann-home", "manager_home": "/tmp/ann-home", "root": "/tmp/cos-root", "scope": ""}, "now": 1899900000.0}
{"key": "ord_99", "kind": "payout_failed", "text": "Order 1041 payout failed (£84)", "action": "retry payout in shop admin", "level": "urgent", "facts": {"domain": "shop.example", "amount": 84}}
{"bookmark": {"cursor": "ord_99"}}
```

Lookup stdin/stdout wire lines (`signals/lookups/in_books.py`):

```json
{"facts": {"domain": "shop.example", "statement": "2030-02"}}
{"answer": "yes"}
```

`signals/tree.py` (`core/templates/tree.py` ships a root `Route(("manager",))` with commented
examples):

```python
from __future__ import annotations

from bus.tree import UNSURE, Drop, Lookup, Pick, Route, Rule

SHOP = Rule(
    "payments",
    lambda r: r.facts.get("topic") == "payments",
    yes=Rule(
        "routine",
        lambda r: r.kind == "monthly_statement",
        yes=Lookup("in_books", "in_books", {"yes": Drop("already in books"), "no": Route(("im.shop", "manager"))}),
        no=Route(("im.shop", "manager"), fyi=("manager",)),
    ),
    no=UNSURE,
)

ROOT = Pick(
    "initiative",
    lambda r: str(r.facts.get("initiative", "")),
    {"shop": SHOP},
)
```

Note: in `Pick("initiative", choose, {"shop": SHOP, "blog": BLOG})`, choosing `"shop"` sets
`path = ("shop", ...)`, so `path[0]` is the initiative name `"shop"`.

`signals/fixtures/shop.json`:

```json
[
  {
    "name": "statement_in_books_dropped",
    "event": {"source": "mail", "kind": "monthly_statement", "text": "Feb statement", "level": "info",
              "facts": {"initiative": "shop", "topic": "payments"}},
    "lookups": {"in_books": "yes"},
    "expect_leaf": "drop",
    "expect_to": [],
    "expect_path": "shop/payments/routine"
  }
]
```

### Log entry formats (`<bus>/log/YYYY-MM.jsonl`)

Every line has `seq` (`int`), `ts` (`float`), `type` (`str`). The seven types:

```json
{"seq": 101, "ts": 1899900010.0, "type": "event", "id": "orders:ord_99", "source": "orders", "kind": "payout_failed", "text": "Order 1041 payout failed (£84)", "action": "retry payout", "tag": "", "level": "urgent", "within": null, "facts": {"initiative": "shop", "amount": 84}, "labels": ["shop/payments"], "classified_by": "rule:payments", "confidence": 1.0, "steps": ["initiative", "payments"], "unsure_at": null, "drop_refused": false, "cost_ms": 0}
{"seq": 102, "ts": 1899900010.0, "type": "delivery", "event_id": "orders:ord_99", "to": "im.shop", "role": "owner", "level": "urgent", "due": 1899900010.0, "chain": ["im.shop", "manager"], "notes": [], "unsure": false, "dead_letter": false}
{"seq": 103, "ts": 1899900010.0, "type": "delivery", "event_id": "orders:ord_99", "to": "manager", "role": "fyi", "level": "urgent", "due": 1899900010.0, "chain": [], "notes": [], "unsure": false, "dead_letter": false}
{"seq": 104, "ts": 1899900025.0, "type": "resolve", "event_id": "orders:ord_99", "by": "im.shop", "outcome": "passed", "note": "needs refund decision", "next_owner": "manager"}
{"seq": 105, "ts": 1899900030.0, "type": "drop", "event_id": "mail:stmt-2030-02", "path": "shop/payments/routine", "reason": "already in books", "classified_by": "lookup:in_books"}
{"seq": 106, "ts": 1899900040.0, "type": "dead", "event_id": "hook:x1", "reason": "no_branch", "detail": "Pick 'initiative' matched no branch"}
{"seq": 107, "ts": 1899900050.0, "type": "source", "source": "orders", "event": "down", "failures": 3, "detail": "exit 1: connection refused"}
{"seq": 108, "ts": 1899900060.0, "type": "message", "id": "msg-108", "from": "t2", "from_role": "initiative-manager", "initiative": "shop", "to": "manager", "cc": [], "kind": "escalation", "title": "Payout gateway", "body": "Gateway 502 since 09:00", "file": "", "re": ""}
```

When the final agent in `chain` passes (or a `Raise(kind)` leaf fires), the log receives a
`delivery` entry with `"to": "owner"`, `"role": "attention"`, `"attention_kind": "decision"` (or
`kind`, validated against `attention.KINDS`: `review`, `approve`, `merge`, `error`, `question`,
`decision`), and `"notes"` carrying all pass notes along the chain. `Keep()` writes a `delivery`
with `"to": "manager"`, `"role": "briefing"`.

### Pushed signal lines, channel `meta`, `resolve`, and Attention handoff

Signal line rendered by `waiting.render_signal(delivery, event)` (pushed by `Connector` and returned
by `read_messages`):

```text
URGENT [orders:ord_99 · owner] [shop/payments] payout_failed: Order 1041 payout failed (£84) → retry payout (notes: im.shop: needs refund decision)
```

Format: `<LEVEL> [<event_id> · <role_tag>]` (`role_tag` is `owner`, `owner · unsure`,
`owner · dead-letter`, `fyi`, or `briefing`), optional ` [<first_label_or_tag>]`,
` <kind>: <text>`, optional ` → <action>`, and optional ` (notes: <note1 | note2>)`.

Channel `meta` passed to `Server.channel(content, meta)`:

- Signal batch: `{"sender": "signals", "kind": "signals", "listener": "manager", "event_ids": "orders:ord_99", "owned_ids": "orders:ord_99"}`
- Message push: `{"sender": entry["from"], "kind": entry["kind"], "listener": "manager", "message_id": entry["id"]}`

`resolve` hub tool schema and rules:

```json
{"name": "resolve", "description": "Resolve an owned signal event from the bus: handled (done), delegated (handed to a worker while you stay the owner), or passed (escalate to the next owner in the chain, or Attention at the end).", "inputSchema": {"type": "object", "properties": {"event": {"type": "string", "description": "Event id shown in the signal line (e.g. orders:ord_99)."}, "outcome": {"type": "string", "enum": ["handled", "delegated", "passed"], "description": "How you are resolving this owned event."}, "note": {"type": "string", "description": "One-line summary (required for handled and passed; optional for delegated)."}}, "required": ["event", "outcome"], "additionalProperties": false}}
```

- `note` (whitespace-collapsed) is required when `outcome` is `"handled"` or `"passed"`, and
  defaults to `"delegated"` when omitted on `"delegated"`.
- Refuses (`Refused`) when the session has no bus listener, `outcome` is invalid, a required `note`
  is empty, `event` is not open in `claims.state` (unknown, already resolved, or `fyi`/`briefing`
  only), or `claim.owner != caller_listener`.
- Return text: `"resolved <event> as handled: <note>"`, `"marked <event> as delegated (you remain
  owner): <note>"`, `"passed <event> to <next_owner>: <note>"`, or `"passed <event> to owner:
  raised Attention item <item_id>"`.

Attention handoff (`to == "owner"`, `role == "attention"`):

- `attention.KEY` (`[a-z0-9][a-z0-9-]{0,63}`) rejects `:` and `_` in `event_id`, so the deterministic
  Attention key is `f"bus-{slug}-{sha1_8}"`, where `slug = re.sub(r"[^a-z0-9]+", "-", event_id.lower()).strip("-")[:47].rstrip("-") or "event"` and `sha1_8 = hashlib.sha1(event_id.encode()).hexdigest()[:8]` (`<= 60` chars).
- `fields`: `key = att_key`, `kind = delivery["attention_kind"]` (in `attention.KINDS`, default
  `"decision"`), `title` (`<= 120` chars), `about = event["text"]`, `decide = event["action"]` or
  last pass note or prompt, and Markdown `body` with `event_id`, `source`, `level`, `text`,
  `action` and `delivery["notes"]`. `raiser` sets `initiative` (from `facts["initiative"]` when in
  `hub.known`), `role` (`"initiative-manager"` if that initiative has an IM, else `"manager"`),
  `raised_by_desc = f"signals bus ({event_id})"`, `source = event_id`, followed by
  `dispatch.run(manager_home, queue, item_id, herdr, spool)`.
- Both synchronous `resolve(..., "passed")` and the manager's `Connector.pass_once()` drain unraised
  `owner` deliveries under `bookmarks.lock(marks_dir, "owner")` and advance `bookmarks/owner.json`,
  preventing duplicate raises.

### Model nodes (extension protocol)

The framework ships no model client and makes no network call. An owner who chooses to classify
with a decision model supplies any callable `ask(event: Event) -> ModelAnswer(choice, confidence)`
inside their own `signals/tree.py`:

```python
from bus.tree import Model, ModelAnswer, Route

def ask_topic(event: Event) -> ModelAnswer:
    # Owner's own local or zero-retention client; never shipped in cos.
    return ModelAnswer(choice="billing", confidence=0.91)

NODE = Model("mail_topic", ask=ask_topic, threshold=0.85, branches={"billing": Route(("im.shop", "manager"))})
```

Start `threshold` high (such as `0.85`) and add `Rule` nodes ahead of it as recurring patterns
appear. If `ask` raises, returns `confidence < threshold`, or names an unknown branch, `classify`
stops as `UNSURE` at that branch: a model node only chooses a branch and never acts directly.

## Modules

Inside `core/lib/bus/`, layers go strictly downward: `model` → `store` → `logic` → `service`. No
module imports upward; `model` and `store` never import old `core/lib/*.py` modules; nothing runs
at import time; every new file is at most 400 lines and every function at most 50 lines (complexity
at most 10). All signatures assume `from __future__ import annotations`.

| Module (layer) | One job | Public surface | Injected | May import |
|---|---|---|---|---|
| `bus/__init__.py` (`model`) | Package marker and layer map | `LAYERS: dict[str, str]` | none | stdlib |
| `bus/levels.py` (`model`) | Levels, delivery waits, auto-pass deadlines, `[signals]` settings | `URGENT`, `IMPORTANT`, `INFO`, `LEVELS`, `BusSettings`, `load_settings(raw: Mapping[str, object] \| None) -> BusSettings`, `wait_of(level: str, within: float \| None = None, settings: BusSettings \| None = None) -> float`, `pass_after(level: str, since: float, tz: ZoneInfo, settings: BusSettings) -> float` | `since`, `tz`, `settings` | stdlib |
| `bus/event.py` (`model`) | `Event` model, deterministic/unique ids, `facts` validation, record conversion | `FactValue`, `Event`, `event_id(source: str, key: str \| None, ts: float, seq: int) -> str`, `check_facts(facts: Mapping[str, object] \| None) -> dict[str, FactValue]`, `next_unkeyed() -> int`, `to_record(event: Event) -> dict[str, object]`, `from_record(record: Mapping[str, object]) -> Event` | `ts`, `seq` | `bus.levels` |
| `bus/tags.py` (`model`) | Count unknown tags in classic watch records | `unknown_tags(records: Iterable[Mapping[str, object]], known: Collection[str]) -> dict[str, int]`, `tag_counts(records: Iterable[Mapping[str, object]]) -> dict[str, int]` | `records`, `known` | stdlib |
| `bus/listeners.py` (`model`) | Stable listener names, parsing, branch owner, session-to-listener mapping | `MANAGER`, `OWNER`, `ParsedListener`, `SessionIdentity` (`role, initiative, specialist_name, job, opened_by, own_home`), `im(initiative: str) -> str`, `specialist(initiative: str, name: str) -> str`, `agent(session_id: str) -> str`, `parse(name: str) -> ParsedListener`, `is_valid(name: str) -> bool`, `branch_owner(path: Sequence[str], known: AbstractSet[str]) -> tuple[str, ...]`, `session_listener(ident: SessionIdentity, known: AbstractSet[str] \| None = None) -> str \| None` | `ident`, `known` | stdlib |
| `bus/entries.py` (`model`) | Builders and validators for the 7 log entry types | `ENTRY_TYPES`, `EventTrace`, `DeliverySpec`, `ResolveSpec`, `MessageSpec`, `make_event(event: Event, trace: EventTrace \| None = None) -> dict[str, object]`, `make_delivery(spec: DeliverySpec, ts: float) -> dict[str, object]`, `make_resolve(spec: ResolveSpec, ts: float) -> dict[str, object]`, `make_message(spec: MessageSpec, ts: float) -> dict[str, object]`, `make_drop(event_id: str, path: str, reason: str, classified_by: str, *, ts: float) -> dict[str, object]`, `make_dead(event_id: str, reason: str, detail: str, *, ts: float) -> dict[str, object]`, `make_source(source: str, state_event: str, *, failures: int = 0, detail: str = "", ts: float) -> dict[str, object]`, `validate_entry(entry: Mapping[str, object]) -> None` | `ts` | `bus.event`, `bus.levels`, `bus.listeners` |
| `bus/schedule.py` (`model`) | Parse the 5 schedule forms, compute next run and missed-run action across DST | `Schedule`, `MISSED_GRACE`, `parse(text: str) -> Schedule`, `next_run(sched: Schedule, after: float, tz: ZoneInfo) -> float`, `missed(sched: Schedule, next_due: float, now: float, *, tz: ZoneInfo, on_missed: str = "once") -> tuple[bool, float]` | `after`, `now`, `tz` | stdlib (`zoneinfo`, `calendar`, `datetime`) |
| `bus/log.py` (`store`) | Append-only monthly JSONL log with `flock`, `head` seq, gzip compression | `Log(folder: Path, clock: Callable[[], float])`: `append(entry: Mapping[str, object]) -> int`, `read(after_seq: int = 0, *, limit: int \| None = None, include_seqs: AbstractSet[int] \| None = None) -> list[dict[str, object]]`, `tail_seq() -> int`, `segments() -> list[Path]`, `compress_closed_months(now: float \| None = None) -> list[Path]` | `folder`, `clock` | stdlib |
| `bus/bookmarks.py` (`store`) | Per-listener bookmarks (`held_*` + `flock`) and connector heartbeats / liveness | `Bookmark` (`signals, messages, held_signals, held_messages, signals_pos`), `Heartbeat` (`pid, now, terminal, hub`), `lock(folder: Path, listener: str) -> AbstractContextManager[None]`, `ensure(folder: Path, listener: str, tail_seq: int) -> Bookmark`, `get(folder: Path, listener: str, default_seq: int = 0) -> Bookmark`, `advance(folder: Path, listener: str, kind: str, *, seq: int, add_held: Sequence[int] = (), clear_held: bool = False) -> Bookmark`, `write_heartbeat(folder: Path, listener: str, beat: Heartbeat) -> None`, `remove_heartbeat(folder: Path, listener: str) -> None`, `live_listeners(folder: Path, now: float, alive: Callable[[int], bool], *, max_age: float = 30.0) -> set[str]` | `folder`, `now`, `alive` | `bus.listeners` |
| `bus/proc.py` (`store`) | Run a child program with scrubbed base + place env, declared secrets only, and timeout | `ProcResult`, `build_env(base_env: Mapping[str, str], secrets: Sequence[str], *, extra: Mapping[str, str] \| None = None) -> dict[str, str]`, `run(argv: Sequence[str], stdin_obj: Mapping[str, object], *, env: Mapping[str, str], timeout: float, cwd: Path) -> ProcResult` | `env`, `timeout`, `cwd` | stdlib (`subprocess`) |
| `bus/waiting.py` (`logic`) | Listener queue view, held-item retention, `render_signal`, catch-up `take`, long-absence digest | `Waiting` (`messages, pushable_messages, signals, pushable_signals, events, due, urgent, long_absence, signals_seq, messages_seq, skipped_signals, skipped_messages`), `waiting(log: Log, marks_dir: Path, listener: str, *, now: float, settings: BusSettings \| None = None) -> Waiting`, `take(log: Log, marks_dir: Path, listener: str, *, now: float, settings: BusSettings \| None = None) -> Waiting`, `render_signal(delivery: Mapping[str, object], event: Mapping[str, object] \| None) -> str`, `digest(signals: Sequence[Mapping[str, object]], events: Mapping[str, Mapping[str, object]], *, long_absence: bool) -> list[str]` | `log`, `marks_dir`, `now`, `settings` | `bus.bookmarks`, `bus.levels`, `bus.listeners`, `bus.log` |
| `bus/tree.py` (`logic`) | Decision tree nodes, leaves, `UNSURE`, `classify`, urgent-drop guard (`Lookup` and `Model` added in `B8`) | `UNSURE`, `Unsure`, `RuleInput`, `ModelAnswer`, `Rule`, `Pick`, `Lookup`, `Model`, `Route`, `Keep`, `Raise`, `Drop`, `Decision`, `LookupAsk`, `classify(event: Event, root: Node \| Leaf \| Unsure, *, lookups: LookupAsk \| None = None, clock: Callable[[], float] \| None = None) -> Decision`, `walk(root: Node \| Leaf \| Unsure) -> Iterator[tuple[tuple[str, ...], Node \| Leaf \| Unsure]]`, `find_leaf(root: Node \| Leaf \| Unsure, label: str) -> tuple[tuple[str, ...], Leaf] \| None` | `lookups`, `clock` | `bus.event`, `bus.levels` |
| `bus/tree_loader.py` (`logic`) | Load `signals/tree.py` with fallback to manager; structural checks | `DEFAULT_ROOT`, `load(path: Path) -> tuple[Node \| Leaf, str]`, `check(root: object, *, known_listeners: AbstractSet[str] \| None = None, specialist_check: Callable[[str, str], str \| None] \| None = None) -> list[str]` | `path`, `known_listeners`, `specialist_check` | `bus.levels`, `bus.tree` (`bus.listeners` added in `I1`) |
| `bus/diagram.py` (`logic`) | Render live tree code to outline text or Mermaid flowchart | `outline(root: Node \| Leaf \| Unsure) -> str`, `mermaid(root: Node \| Leaf \| Unsure) -> str` | `root` | `bus.tree` |
| `bus/router.py` (`logic`) | Turn `(Event, Decision)` into `delivery`, `drop`, or `dead` entries | `route(event: Event, decision: Decision, known_listeners: AbstractSet[str], *, settings: BusSettings, now: float \| None = None, specialist_check: Callable[[str, str], str \| None] \| None = None) -> list[dict[str, object]]` | `known_listeners`, `settings`, `now`, `specialist_check` | `bus.entries`, `bus.event`, `bus.levels`, `bus.listeners`, `bus.tree` |
| `bus/claims.py` (`logic`) | Pure state machine for owned events, `resolve`, and timed/down auto-pass | `OpenClaim`, `ResolveAction` (`by, outcome, note, ts`), `state(entries: Iterable[Mapping[str, object]]) -> dict[str, OpenClaim]`, `resolve(open_claims: Mapping[str, OpenClaim], event_id: str, action: ResolveAction, *, settings: BusSettings) -> list[dict[str, object]]`, `expire(open_claims: Mapping[str, OpenClaim], *, now: float, up: AbstractSet[str], tz: ZoneInfo, settings: BusSettings) -> list[dict[str, object]]` | `now`, `up`, `tz`, `settings` | `bus.entries`, `bus.levels`, `bus.listeners` |
| `bus/source_spec.py` (`logic`) | Load root + initiative source specs, override rules, generic sha256 approval | `SourceSpec`, `ApprovedProgram` (`rel_path, sha256, approved_at`), `spec_sha256(program: Path, toml_path: Path \| None = None) -> str`, `load_approved(bus_dir: Path) -> dict[str, str]`, `approve_program(home: Path, bus_dir: Path, target: str, *, now: float) -> ApprovedProgram`, `load_all(home: Path, root: Path, bus_dir: Path) -> list[SourceSpec]` | `home`, `root`, `bus_dir`, `now` | `flat_toml`, `instance`, `watch`, `bus.schedule` |
| `bus/legacy_source.py` (`logic`) | Library adapter running a classic `watch.Source` on the JSON wire contract via `python3 -c` | `run_file(source_file: Path, home: Path, payload: Mapping[str, object]) -> tuple[list[dict[str, object]], object]`, `main(argv: Sequence[str]) -> int` | `source_file`, `home`, `payload` | `instance`, `watch`, `bus.event` |
| `bus/runner.py` (`logic`) | Poll due sources, persist bookmarks/health, enforce hash approval | `RunnerConfig` (`state_dir, root, home, clock, tz, env, run_proc`), `RawPollEvent`, `SourceNotice`, `RunnerTick`, `Runner(specs: Sequence[SourceSpec], cfg: RunnerConfig)`: `tick() -> RunnerTick`, `states() -> dict[str, dict[str, object]]` | `cfg` | `bus.levels`, `bus.proc`, `bus.schedule`, `bus.source_spec` |
| `bus/ingest.py` (`logic`) | Normalize raw events into `Event`, dedupe keyed ids in `Seen`, invoke optional pipeline hook | `Seen(folder: Path, limit: int = 500)`, `Ingest(seen: Seen, clock: Callable[[], float], *, on_event: Callable[[Event], Event] \| None = None)`: `take(raw: Mapping[str, object], source: str, *, forced_facts: Mapping[str, FactValue] \| None = None) -> tuple[Event \| None, bool]` | `seen`, `clock`, `on_event` | `bus.event`, `bus.levels` |
| `bus/lookup.py` (`logic`) | Run and cache read-only lookup programs per event | `LookupSpec`, `load_lookups(home: Path, bus_dir: Path) -> dict[str, LookupSpec]`, `Lookups(specs: Mapping[str, LookupSpec], *, env: Mapping[str, str], cwd: Path, run_proc: ProcRunner = proc.run)`: `ask(name: str, event_id: str, facts: Mapping[str, FactValue]) -> str \| None` | `specs`, `env`, `cwd`, `run_proc` | `flat_toml`, `bus.event`, `bus.proc`, `bus.source_spec` |
| `bus/fixtures.py` (`logic`) | Load and evaluate branch fixture cases | `FixtureCase`, `FixtureResult`, `load(folder: Path) -> list[FixtureCase]`, `run(root: Node \| Leaf, cases: Sequence[FixtureCase], *, known_listeners: AbstractSet[str], settings: BusSettings) -> list[FixtureResult]` | `folder`, `known_listeners`, `settings` | `bus.event`, `bus.levels`, `bus.router`, `bus.tree` |
| `bus/replay.py` (`logic`) | Diff old vs candidate tree over logged events | `EventDiff`, `ReplayDiff`, `replay(entries: Iterable[Mapping[str, object]], old_root: Node \| Leaf, new_root: Node \| Leaf, *, lookups: LookupAsk \| None = None) -> ReplayDiff` | `entries`, `lookups` | `bus.event`, `bus.tree` |
| `bus/digest.py` (`logic`) | Compute node stats, leaf pass rates, source health, daily text | `node_stats(entries: Iterable[Mapping[str, object]]) -> dict[str, dict[str, float \| int]]`, `leaf_pass_rates(entries: Iterable[Mapping[str, object]]) -> dict[str, dict[str, float \| int]]`, `source_health(states: Mapping[str, Mapping[str, object]], entries: Iterable[Mapping[str, object]], *, now: float) -> dict[str, dict[str, object]]`, `daily(entries: Sequence[Mapping[str, object]], states: Mapping[str, Mapping[str, object]], *, day: str, tz: ZoneInfo) -> str` | `entries`, `states`, `now`, `tz` | stdlib |
| `bus/service.py` (`service`) | One tick, loop, watch carry-over, `status.json`, CLI command handler | `ServiceEnv` (`home, root, clock, sleep, tz, env, run_proc`), `EmitRequest`, `Service(ctx: ServiceEnv)`: `tick() -> dict[str, int]`, `run(stop: threading.Event \| None = None) -> int`, `emit(req: EmitRequest) -> Event \| None`; `carry_over(home: Path, bus_dir: Path, ingest: Ingest, *, now: float) -> bool`, `rewind_slept(state_dir: Path, seconds: float) -> int`, `run_cli(args: Namespace, ctx: ServiceEnv) -> int` | `ctx` | `bus.*`, `hub`, `instance`, `watch` (`place` if present, `specialists.registry` in `I1`) |
| `bus/connector.py` (`service`) | Per-session hub thread: heartbeats, push-then-advance, owner Attention handoff | `ConnectorHooks` (`push, raise_attention, pid, terminal, hub_mode`), `Connector(bus_dir: Path, listener: str, *, clock: Callable[[], float], settings: BusSettings, hooks: ConnectorHooks \| None = None)`: `pass_once() -> int`, `heartbeat() -> None`, `close() -> None` | `bus_dir`, `clock`, `settings`, `hooks` | `bus.bookmarks`, `bus.claims`, `bus.levels`, `bus.listeners`, `bus.log`, `bus.waiting`, `hub` (`pid_alive`) |
| `core/bin/cos-bus.py` (`entry`) | CLI entry (`argparse` + one `service.run_cli` call, <= 120 lines) | `main(argv: Sequence[str] \| None = None) -> int` (`run`, `tick`, `status`, `emit`, `approve`, `fixtures`, `replay`, `digest`, `tree`) | `paths.home`, `os.environ`, `time.time` | `paths`, `bus.service` |
| `core/lib/checks/signals_bus.py` (`check`) | Validate `[signals]`, `signals/tree.py`, and source/lookup `.toml` files in `cos check` | `check(home: Path) -> list[str]` | `home` | `flat_toml`, `hub`, `instance`, `bus.levels`, `bus.source_spec`, `bus.tree_loader` |
| `core/lib/hubtools/bus_tools.py` (`hubtool`) | `resolve` tool spec/handler, bus `read_messages` merge, waiting counts, connector hook | `specs(hub: HubBase) -> dict[str, dict[str, object]]`, `listener_of(hub: HubBase) -> str \| None`, `initiative_waiting(manager_home: Path, initiative: str, now: float) -> str`, `BusTools` mix-in (`resolve`, `bus_read_messages`, `start_bus_connector`) | `hub` (`clock`, `now`, `manager_home`) | `attention`, `dispatch`, `hub`, `instance`, `bus.bookmarks`, `bus.claims`, `bus.connector`, `bus.entries`, `bus.levels`, `bus.listeners`, `bus.log`, `bus.waiting` |
| `core/bus-sources/cos_update.py` (`source`) | Daily native source checking installed stamp vs latest release | `main() -> int` (stdin/stdout source contract) | stdin JSON (`config`), `MANAGER_HOME`, `COS_ROOT` | `release.updates`, `release.version` |

## Tests

Every module has its own in-process unit test in `core/tests/` using temp dirs, `Clock`,
`ZoneInfo("Europe/London")` and an injected runner — never sleeping, never reading the machine, and
passing alone in a fresh process via `box.sh test -p 'test_<name>.py'`.

1. **Per-module tests**:
   - `test_bus_levels.py`: `wait_of`, `pass_after` (`urgent`, `important`, `day_ends` across midnight and DST, `pass_info > 0` seconds override), `load_settings` validation.
   - `test_bus_event.py`: `event_id` keyed vs unkeyed uniqueness, `check_facts` type/size limits, `Event` ↔ record round-trip, `tag` → `facts["initiative"]`.
   - `test_bus_tags.py`: `unknown_tags` and `tag_counts` against known initiatives and `""`.
   - `test_bus_signals.py`: `Watch._queue` keyed dedupe, unkeyed kept, legacy inbox JSON without `key`/`facts`, `signals.py --tags`.
   - `test_bus_listeners.py`: formatting/parsing all 4 listener forms, rejecting invalid/traversal names, `branch_owner`, `session_listener` (including standing vs job specialists).
   - `test_bus_log.py`: two-process concurrent `append` never shares a `seq`, incomplete trailing line ignored, `include_seqs`, month rollover, `compress_closed_months` + `.jsonl.gz` reads.
   - `test_bus_bookmarks.py`: `ensure` sets initial cursors to `tail_seq`, advancing `messages` leaves `signals` untouched, `held_signals`/`held_messages` add and clear under `lock`, `write_heartbeat`/`remove_heartbeat`/`live_listeners`.
   - `test_bus_waiting.py`: batch readiness on first due signal, urgent-first sort, quiet `report` and `Keep()` briefing items preserved across later pushes via `held_*` and cleared by `take()`, `render_signal` line format, long-absence `digest` (urgent in full, others grouped).
   - `test_bus_tree.py`: `Rule` (never sees `text`, raising test → `UNSURE`), `Pick` (`UNSURE` vs `None`), `Route`/`Keep`/`Raise`/`Drop`, urgent `Drop` refused, `Lookup` and `Model` threshold (`B8`).
   - `test_bus_tree_loader.py`: missing/syntax-error/missing-`ROOT` fallback with problem string, `check()` cycle, invalid `Raise.kind`, and unknown-listener detection, `core/templates/tree.py` clean, `signals.py --classify`.
   - `test_bus_diagram.py`: `outline` and `mermaid` include every node, edge and leaf.
   - `test_bus_entries.py`: all 7 entry builders (`EventTrace`, `DeliverySpec`, `ResolveSpec`, `MessageSpec`) and `validate_entry` rejections.
   - `test_bus_router.py`: owner chain + FYI deliveries, root vs branch `UNSURE`, `acme` (no IM) fallback to `manager`, `no_branch` → `dead` + delivery to `manager`, `Keep()` and `Raise()`.
   - `test_bus_claims.py`: `handled`, `delegated` (owner kept, timer reset), `passed` (`due = ts`, sliced `chain`) through chain to `"owner"` Attention delivery, non-owner/FYI/briefing rejected, `expire` on time and immediate urgent pass when owner is down.
   - `test_bus_schedule.py`: all 5 schedule forms, spring-forward and fall-back DST in `Europe/London`, Feb 28/29 month end, last-workday when month ends on Sat/Sun, `on_missed` `once` vs `skip` with `60` s grace.
   - `test_bus_source_spec.py`: `.toml` parsing, manager + per-initiative `<i>.<stem>` loading, empty `.py` disables default, `replaces`, `approve_program` for root sources, `<i>.<stem>` and `lookup:<stem>` (no `schedule`), and sha256 mismatch on `.py` or `.toml` edit.
   - `test_bus_proc.py`: undeclared env vars stripped, base + place runtime vars + `extra` + declared `secrets` passed, timeout kills child and sets `timed_out=True` (using a 3-line temp Python script).
   - `test_bus_legacy_source.py`: all 11 `core/sources/*.py` run via the `python3 -c` `bus.legacy_source.main` argv against temp home copies (manager and `shop` IM) with stub `hc` on `PATH`, matching direct `poll` signal-for-signal.
   - `test_bus_runner.py`: due polling, bookmark persistence, `RunnerTick` notices + synthetic events (`3` failures → `source_down` then `source_up`, unapproved hash refused with single `source_unapproved`).
   - `test_bus_ingest.py`: keyed dedupe across `Seen` reloads, unkeyed kept, forced `initiative` fact, `on_event` called only for accepted events.
   - `test_bus_service.py`, `test_cos_bus.py`, `test_checks_signals_bus.py`: full tick pipeline (`ingest → classify → make_event → log.append → route → log.append`), `service.lock`, `watch.lock` blocking `signals.py --wait` (exit `3`), `cos.end_old_watch` sparing `cos-bus.py`, engine `"watch"` refusal, idempotent carry-over (including `shop.<stem>`), `emit` without `service.lock`, `--pretend-slept` state rewind, `--home` before/after subcommand, `cos check` problems.
   - `test_bus_connector.py`, `test_hubtools_bus_tools.py`: push-then-advance with `meta` and `render_signal`, skipped `Keep()`/`report` retained in `held_*`, failed push keeps cursor, `im.shop` and standing-specialist listener gating, `read_messages` queue + mailbox merge, `resolve` schema/validation/returns, locked `bus-<slug>-<sha1_8>` Attention raise, `status` waiting counts, `engine = "watch"` contract unchanged.
   - `test_bus_lookup.py`, `test_bus_fixtures.py`, `test_bus_replay.py`, `test_bus_digest.py`: lookup caching/timeout/approval, failing fixture branch report, replay diff categories + legacy count, node/leaf/source digest + daily digest event.
   - `test_bus_specialist.py` (`I1`), `test_bus_source_cos_update.py` (`I2`): standing specialist branch check + connector, `cos_update.py` over temp release repos.
2. **Neighbouring-component tests**: `runner → ingest → tree → router → log → waiting → connector → claims` stepped in-process in `test_bus_service.py` and `test_hubtools_bus_tools.py`.
3. **End-to-end tour (`TB`, `test_demo_bus.py` / `test_demo_tour.py`)**: headless tour beats for event push, dedupe, `handled`, `delegated`, double `passed` → Attention → owner answer, timed and down-owner auto-pass, branch and root `UNSURE` + rule/fixture/replay edit, lookup + `Drop` + digest + urgent twin never dropped, FYI listener, missed schedule (`once` vs `skip`), and `source_down`/`source_up`.

## Build order

### B1 · Events have an id and facts

- **Needs:** `f5`, `dz-x`
- **Paths:** `core/lib/bus/__init__.py`, `core/lib/bus/event.py`, `core/lib/bus/levels.py`, `core/lib/bus/tags.py`, `core/tests/test_bus_event*.py`, `core/tests/test_bus_levels*.py`, `core/tests/test_bus_tags*.py`, `core/lib/watch.py`, `core/bin/signals.py`, `core/tests/test_bus_signals*.py`
- **Deliver:**
  - Create `core/lib/bus/__init__.py` (`LAYERS`), `bus/levels.py`, `bus/event.py` and `bus/tags.py`.
  - Extend `watch.Signal` (`__slots__` and `__init__`) with optional `key: str | None = None` and `facts: Mapping[str, FactValue] | None = None`, validated through `bus.event`.
  - Extend `Signal.record(now, source)` to include `"id"` (`"<source>:<key>"` when keyed, else `"<source>:<ts_ms>-<n>"`) and `"facts"` (`dict`).
  - Guard top-level `bus.*` imports in `core/lib/watch.py` and `core/bin/signals.py` with `try … except ModuleNotFoundError` (falling back to inline unkeyed id `f"{source}:{int(now * 1000)}-{n}"` and `{}` facts when `key is None and not facts`): `core/tests/test_watch.py` is frozen in `B1`, and if `F2` (`dz-x`) left `LoaderAndCliTest.setUp` copying only individual `.py` files into a temp `core/lib/` without `core/lib/bus/`, `LoaderAndCliTest`'s subprocess `signals.py --list|--try|--wait|--flush` calls still pass without `ModuleNotFoundError`.
  - Update `Watch._queue` (returning `dict | None`) and its callers in `_poll` and `_take_inbox`: maintain `data["seen_ids"][source]` (last `500` keyed ids in `state.json`); if a keyed id is already present, log to `self.log` and return `None` without appending to `pending` or `log.jsonl`. Unkeyed signals are never added to `seen_ids` and never dropped. `_take_inbox` accepts existing JSON drop files that omit `key` and `facts`.
  - Add `--tags` to `core/bin/signals.py`: read the last 30 days of `<home>/.signals/log.jsonl`, compare tags against `hub.known(manager_home)` via `bus.tags`, print counts and mark unknown tags, exit `0` without writing anything.
- **Tests:** `core/tests/test_bus_levels.py`, `core/tests/test_bus_event.py`, `core/tests/test_bus_tags.py`, `core/tests/test_bus_signals.py`.
- **Unchanged:** `render()`, `Watch.flush`, `Watch.wait`, `watch_lock`, every shipped source, and all existing tests in `test_watch.py` and `test_hub_signals.py`.
- **Not in this phase:** any tree, label or routing; what a signal line looks like, the lock, `flush` and `wait`; giving any shipped source a `key`.

### B2 · One log, bookmarks, a listener's queue

- **Needs:** `b1`
- **Paths:** `core/lib/bus/log.py`, `core/lib/bus/bookmarks.py`, `core/lib/bus/waiting.py`, `core/lib/bus/listeners.py`, `core/tests/test_bus_log*.py`, `core/tests/test_bus_bookmarks*.py`, `core/tests/test_bus_waiting*.py`, `core/tests/test_bus_listeners*.py`
- **Deliver:**
  - `bus/listeners.py`: stable listener names (`manager`, `im.<initiative>`, `specialist.<initiative>.<name>`, `agent.<session>`), `OWNER = "owner"`, `SessionIdentity` (rejecting ad hoc workers and specialist jobs where `opened_by` or `job` is set), `parse`, `is_valid`, `branch_owner`, `session_listener`.
  - `bus/log.py`: `Log(folder, clock)` writing `YYYY-MM.jsonl` with single `os.write` under `flock` on `append.lock`, `head` counter, `read(after_seq, *, limit=None, include_seqs=None)` ignoring any unterminated trailing line, `tail_seq()`, `segments()`, and `compress_closed_months()`.
  - `bus/bookmarks.py`: `Bookmark`, `lock(folder, listener)` (`flock` on `<listener>.lock`), `ensure`, `get`, `advance(folder, listener, kind, *, seq, add_held=(), clear_held=False)` storing `{"signals", "messages", "held_signals", "held_messages"}` with atomic `.tmp` + `os.replace`, plus `Heartbeat`, `write_heartbeat`, `remove_heartbeat`, and `live_listeners(folder, now, alive, *, max_age=30.0)` so both `B6` (`service.py`) and `B7` (`connector.py`) share liveness without upward imports.
  - `bus/waiting.py`: `Waiting` dataclass, `waiting`, `take`, `render_signal`, and `digest`. `waiting` merges `held_signals` (`role == "briefing"`) and `held_messages` (`kind == "report"`) via `log.read(..., include_seqs=...)` with entries after `mark.signals`/`mark.messages`, computes `skipped_signals`/`skipped_messages` for `Connector`, and `take` advances both cursors under `bookmarks.lock` with `clear_held=True` (never writing a `resolve` entry for `Keep()`).
- **Tests:** `core/tests/test_bus_listeners.py`, `core/tests/test_bus_log.py` (including two `multiprocessing` / subprocess writers), `core/tests/test_bus_bookmarks.py`, `core/tests/test_bus_waiting.py`.
- **Unchanged:** `core/lib/watch.py`, `core/bin/`, `core/lib/hub.py`, `core/lib/hubtools/`.
- **Not in this phase:** writing anything from the watch or the hub into the log.

### B3 · The decision tree

- **Needs:** `b1`
- **Paths:** `core/lib/bus/tree.py`, `core/lib/bus/tree_loader.py`, `core/lib/bus/diagram.py`, `core/tests/test_bus_tree*.py`, `core/tests/test_bus_tree_loader*.py`, `core/tests/test_bus_diagram*.py`, `core/templates/tree.py`, `core/bin/signals.py`
- **Deliver:**
  - `bus/tree.py`: `RuleInput` (exposing `source`, `kind`, `level`, `facts` only — never `text`), `UNSURE`, `Rule`, `Pick`, leaves `Route`, `Keep`, `Raise` (validating `kind` against `("review", "approve", "merge", "error", "question", "decision")`), `Drop`, `Decision`, `classify` (catching rule exceptions as `UNSURE`; refusing `Drop` when `event.level == "urgent"` with `drop_refused = True` and replacing the leaf with `Route((f"im.{path[0]}", "manager") if path else ("manager",), level="urgent")`), `walk`, `find_leaf`.
  - `bus/tree_loader.py`: `load(path) -> (root, problem)` falling back to `DEFAULT_ROOT = Route(("manager",))` when `signals/tree.py` is absent, fails to import, lacks `ROOT`, or fails structural `check()`.
  - `bus/diagram.py`: `outline(root)` and `mermaid(root)` (`graph TD` flowchart).
  - `core/templates/tree.py`: valid Python exporting `ROOT = Route(("manager",))` with commented `Rule`, `Pick` and `Drop` examples using `shop`, `blog` and `acme`.
  - `core/bin/signals.py`: read-only `--classify [N]` (default `20`), with the same `ModuleNotFoundError` import guard as `B1` so frozen `LoaderAndCliTest` stays green, printing the path and leaf each of the last `N` records in `.signals/log.jsonl` takes through `<manager_home>/signals/tree.py`.
- **Tests:** `core/tests/test_bus_tree.py`, `core/tests/test_bus_tree_loader.py` (including `core/templates/tree.py` and `signals.py --classify` CLI tests), `core/tests/test_bus_diagram.py`.
- **Unchanged:** `core/lib/watch.py`, all existing `signals.py` flags.
- **Not in this phase:** `Lookup` and `Model` nodes (`B8`); the router; stamping labels into the watch's records.

### B4 · The router, owner chains, claim or pass

- **Needs:** `b2`, `b3`
- **Paths:** `core/lib/bus/entries.py`, `core/lib/bus/router.py`, `core/lib/bus/claims.py`, `core/tests/test_bus_entries*.py`, `core/tests/test_bus_router*.py`, `core/tests/test_bus_claims*.py`
- **Deliver:**
  - `bus/entries.py`: `EventTrace`, `DeliverySpec`, `ResolveSpec`, `MessageSpec`, builders (`make_event`, `make_delivery`, `make_resolve`, `make_message`, `make_drop`, `make_dead`, `make_source`) and `validate_entry` for all 7 entry types.
  - `bus/router.py`: pure `route(event, decision, known_listeners, *, settings, now=None, specialist_check=None)` producing `delivery` entries (owner chain filtered to `known_listeners` + FYI listeners, `Keep()` briefing delivery, `Raise(kind)` owner Attention delivery), `drop` entries, branch-IM vs root-manager `UNSURE` deliveries, and `dead` + manager deliveries when `decision.leaf is None` (`no_branch`) or no recipient in a `Route` is in `known_listeners`.
  - `bus/claims.py`: pure `OpenClaim`, `ResolveAction`, `state`, `resolve` (`handled`, `delegated`, `passed` with required `note` on `handled`/`passed`), and `expire` reading waits from `BusSettings`, passing urgent events at once when `claim.owner not in up`, setting `due = ts` and `chain = claim.chain[1:]` on passed agent deliveries, and emitting the `"owner"` Attention `delivery` entry (`attention_kind = "decision"`) at the end of `owner_chain`.
- **Tests:** `core/tests/test_bus_entries.py`, `core/tests/test_bus_router.py`, `core/tests/test_bus_claims.py`.
- **Unchanged:** `core/lib/watch.py`, `core/lib/hubtools/`, `core/lib/attention.py`.
- **Not in this phase:** raising the Attention item; any hub tool; any disk write of its own.

### B5 · Schedules, the source contract, the runner

- **Needs:** `b1`
- **Paths:** `core/lib/bus/schedule.py`, `core/lib/bus/source_spec.py`, `core/lib/bus/proc.py`, `core/lib/bus/runner.py`, `core/lib/bus/legacy_source.py`, `core/lib/bus/ingest.py`, `core/tests/test_bus_schedule*.py`, `core/tests/test_bus_source_spec*.py`, `core/tests/test_bus_proc*.py`, `core/tests/test_bus_runner*.py`, `core/tests/test_bus_legacy_source*.py`, `core/tests/test_bus_ingest*.py`, `core/templates/bus-source.py`, `core/templates/bus-source.toml`
- **Deliver:**
  - `bus/schedule.py`: the 5 schedule forms, `next_run`, `missed` (`once` vs `skip`, `60` s grace), DST and month-end handling.
  - `bus/source_spec.py`: `SourceSpec`, `ApprovedProgram`, `spec_sha256`, `load_approved`, `approve_program` (generic sha256 recorder for `sources/<stem>.py`, `initiatives/<i>/sources/<stem>.py`, and `signals/lookups/<stem>.py`, without requiring `schedule` on lookup `.toml`s), and `load_all` loading manager sources as `<stem>` and per-initiative `(core/sources/, initiatives/<i>/sources/)` as `<i>.<stem>` with `scope = <i>` (supporting `replaces`, `0`-class skip, and empty-file disable). For legacy sources, `argv` is `[sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); from bus.legacy_source import main; raise SystemExit(main(sys.argv[2:]))", str(root / "core" / "lib"), str(source_file), str(target_home)]`.
  - `bus/proc.py`: `build_env` keeping safe base + place runtime variables (`PATH`, `HOME`, `USER`, `LOGNAME`, `LANG`, `LC_ALL`, `TZ`, `TMPDIR`, `SYSTEMROOT`, `PYTHONPATH`, `PYTHONIOENCODING`, `COVERAGE_PROCESS_START`, `COS_HUB_DIR`, `HERDR_HOME`, `HERDR_APP_HOME`, `HC_SESSION`, `XDG_RUNTIME_DIR`) plus `extra` (`MANAGER_HOME`, `COS_ROOT`) and declared `secrets` only; `run` with timeout and clean kill.
  - `bus/legacy_source.py`: library module (no `if __name__ == "__main__":`, no top-level `sys.path`/`os.environ` edits, JSON lines written via `sys.stdout.write`, `poll` stdout redirected to `sys.stderr`) running one classic `watch.Source` file on the stdin/stdout JSON contract and handling `0`-class files like disabled `timer.py` cleanly.
  - `bus/runner.py`: `RunnerConfig`, `RunnerTick` (`events: tuple[RawPollEvent, ...]`, `notices: tuple[SourceNotice, ...]`), per-source `<bus>/sources/<name>.json`, `stdin` `config` (`name`, `home`, `manager_home`, `root`, `scope`), failure counting (`3` failures → `SourceNotice("down")` + `source_down` `RawPollEvent`; recovery → `SourceNotice("up")` + `source_up`), and hash-approval gate (`SourceNotice("unapproved")` + `source_unapproved` once per `sha256`).
  - `bus/ingest.py`: `Seen` window (`<bus>/seen/<source>.json`, guarded by `.lock`), `Ingest(seen, clock, *, on_event=None)` normalizing raw dicts into `Event`, deduping keyed ids, forcing `facts["initiative"]` for scoped sources, and calling `on_event(event)` only for accepted events (never writing an unclassified `event` entry before `tree.classify`).
  - `core/templates/bus-source.py` and `core/templates/bus-source.toml`.
- **Tests:** `core/tests/test_bus_schedule.py`, `core/tests/test_bus_source_spec.py`, `core/tests/test_bus_proc.py`, `core/tests/test_bus_legacy_source.py` (running every shipped `core/sources/*.py` through the `python3 -c` adapter against temp manager and `shop` IM home copies and asserting identical signals to direct `poll`), `core/tests/test_bus_runner.py`, `core/tests/test_bus_ingest.py`.
- **Unchanged:** `core/sources/*.py`, `core/lib/watch.py`, `core/templates/source.py`.
- **Not in this phase:** a loop or a service; converting any shipped source.

### B6 · The service and the engine setting

- **Needs:** `b4`, `b5`
- **Paths:** `core/lib/bus/service.py`, `core/tests/test_bus_service*.py`, `core/bin/cos-bus.py`, `core/lib/instance.py`, `core/bin/cos.py`, `core/lib/checks`, `core/templates/manager.toml`, `core/scheduling`, `core/tests/test_cos_bus*.py`, `core/tests/test_checks*.py`
- **Deliver:**
  - `core/lib/instance.py`: `Instance.signals` loaded from `[signals]` in `manager.toml` (for an initiative home, inherited from its `parent / "manager.toml"`).
  - `core/templates/manager.toml`: `[signals]` section with `engine = "watch"` and commented wait keys.
  - `core/lib/checks/signals_bus.py`: `check(home)` reporting problems in `[signals]`, `signals/tree.py` (when present), and source/lookup `.toml` sidecars.
  - `bus/service.py`: `ServiceEnv`, `EmitRequest`, `Service` (`tick`, `run`, `emit`). `tick()` runs `Runner.tick()` → logs `SourceNotice`s via `entries.make_source` → passes each `RawPollEvent` (and `.signals/inbox/*.json` drops) into `Ingest` whose `on_event` runs `tree.classify` → `entries.make_event` → `log.append` → `router.route` → `log.append`; expires claims using `bookmarks.live_listeners(bus_dir / "listeners", now, hub.pid_alive)`; compresses closed months; writes `status.json`. Holds `service.lock` and `.signals/watch.lock` in manager + initiative homes during `tick`/`run`; runs one-time idempotent `carry_over` (mapping manager sources to `<stem>` and `initiatives/<i>/.signals/state.json` sources to `<i>.<stem>`). `emit` runs without `service.lock` (`--kind --text [--action] [--level] [--key] [--source] [--fact k=v ...]`). `--pretend-slept DURATION` calls `rewind_slept(bus_dir / "sources", seconds)` to subtract `seconds` from existing `last_run`/`next_run` timestamps before polling.
  - `core/bin/cos-bus.py`: thin `argparse` entry (`run`, `tick`, `status`, `emit`, `approve`) using a shared `--home` parent parser so `--home` is accepted either before or after the subcommand.
  - `core/bin/cos.py`: `end_old_watch` leaves a `cos-bus.py` holder of `watch.lock` alone.
  - `core/scheduling/systemd/chief-of-staff-bus.service`, `core/scheduling/launchd/com.chief-of-staff.bus.plist`, and a bus section in `core/scheduling/README.md`.
- **Tests:** `core/tests/test_bus_service.py`, `core/tests/test_cos_bus.py`, `core/tests/test_checks_signals_bus.py`.
- **Unchanged:** `core/lib/hubtools/`, `core/bin/cos-mcp.py`, `core/tests/golden/`.
- **Not in this phase:** anything in the hub; installing or enabling a unit; `cos run` starting it.

### B7 · The connector in the hub

- **Needs:** `b6`
- **Paths:** `core/lib/bus/connector.py`, `core/tests/test_bus_connector*.py`, `core/lib/hubtools`, `core/lib/overview.py`, `core/tests/test_hubtools_bus*.py`, `core/tests/golden`, `core/tests/test_contract.py`, `core/news`
- **Deliver:**
  - `bus/connector.py`: `ConnectorHooks` and `Connector` (`heartbeat`, `pass_once`, `close`), writing/removing heartbeats via `bus.bookmarks`. Pushes unread `pushable_messages` first, then due `pushable_signals` batches (via `waiting.render_signal` or long-absence `waiting.digest`) with the channel `meta` contract, advancing bookmarks and recording `skipped_signals`/`skipped_messages` in `held_*` only after `push` succeeds; in the manager's session, drains unraised `to == "owner"` Attention deliveries under `bookmarks.lock(marks_dir, "owner")`.
  - `core/lib/hubtools/bus_tools.py` (+ registration in `catalog.py`, `server.py`, `messages.py`, `initiatives.py`, and `core/lib/overview.py` when present): gate both `Connector` thread startup (`bool(hub.channel)`) and `resolve` in `specs(hub)` on `engine == "bus"` and `listener_of(hub) is not None` (passing `specialist_name` and `job` in `SessionIdentity`, never gating on `hub.manages`, so `I1` standing specialists work without `hubtools` edits); merge `waiting.take` into `read_messages` alongside mailbox files; if `core/lib/overview.py` exists (from `H2`), extend it with waiting/open-event counts when `engine == "bus"`, else append `bus_tools.initiative_waiting` in `hubtools/initiatives.py` (never creating `overview.py` without `test_overview.py`); implement `resolve(event, outcome, note)` with synchronous locked Attention handoff (`bus-<slug>-<sha1_8>`) when `passed` reaches `"owner"`; update `Server.instructions()`.
  - `core/tests/golden/` and `core/tests/test_contract.py`: keep the `engine = "watch"` snapshot byte-identical and add the `engine = "bus"` contract assertion.
  - `core/news/2026-12-13-bus-connector.md` (`id: bus-connector`, `for: both`, `restart: true`).
- **Tests:** `core/tests/test_bus_connector.py`, `core/tests/test_hubtools_bus_tools.py`, `core/tests/test_contract.py`.
- **Unchanged:** `send`, `hub.Spool`, mailbox file writing, `cos status` CLI output, all existing tests in `test_hub_signals.py` and `test_cos_mcp.py`.
- **Not in this phase:** `send`, the spool, mailbox files; the skills (`B9`).

### B8 · Tree tooling, lookup nodes, model nodes as a protocol

- **Needs:** `b7`
- **Paths:** `core/lib/bus/fixtures.py`, `core/lib/bus/replay.py`, `core/lib/bus/digest.py`, `core/lib/bus/lookup.py`, `core/lib/bus/tree.py`, `core/lib/bus/service.py`, `core/tests/test_bus_fixtures*.py`, `core/tests/test_bus_replay*.py`, `core/tests/test_bus_digest*.py`, `core/tests/test_bus_lookup*.py`, `core/tests/test_bus_tree*.py`, `core/tests/test_bus_service*.py`, `core/bin/cos-bus.py`, `core/tests/data/bus-home`, `core/tests/test_cos_bus*.py`
- **Deliver:**
  - `bus/lookup.py` (verifying `"signals/lookups/<stem>.py"` in `<bus>/approved.json` via `B5`'s `source_spec.load_approved` / `spec_sha256`, approved with `cos-bus.py approve`) and `Lookup` + `Model` (`ModelAnswer`, `threshold` guard) in `bus/tree.py`.
  - `bus/fixtures.py`, `bus/replay.py`, `bus/digest.py`.
  - `bus/service.py` and `core/bin/cos-bus.py`: subcommands `fixtures`, `replay [--days N] [--tree FILE]`, `digest [--date YYYY-MM-DD]`, `tree [--mermaid]` (all sharing the `--home` parent parser so `cos-bus.py tree --home …` works); wire `Lookups` into `Service.tick()` and `Service.emit()`; emit the once-daily `bus_daily_digest` event (`digest_state.json`); ensure dead letters surface in the manager's queue and digest.
  - `core/tests/data/bus-home/`: sample manager home (`manager.toml`, `initiatives/shop/manager.toml`, `signals/tree.py`, `signals/fixtures/sample.json`).
- **Tests:** `core/tests/test_bus_lookup.py`, `core/tests/test_bus_fixtures.py`, `core/tests/test_bus_replay.py`, `core/tests/test_bus_digest.py`, plus additions to `test_bus_tree.py`, `test_bus_service.py`, `core/tests/test_cos_bus.py`.
- **Unchanged:** `core/lib/hubtools/`, `core/tests/golden/`.
- **Not in this phase:** any model client or network call; an Attention panel view.

### B9 · What the agents and the owner read about the bus

- **Needs:** `b8`
- **Paths:** `.claude/skills/signals`, `.claude/skills/session-start`, `.claude/skills/initiative-manager`, `docs/GUIDE.md`, `core/news`, `core/recommendations`
- **Deliver:**
  - One conditional sentence in `.claude/skills/signals/SKILL.md`, `.claude/skills/session-start/SKILL.md`, and `.claude/skills/initiative-manager/SKILL.md` telling sessions whose hub runs on the bus not to arm `signals.py --wait`, to `resolve` owned events, and (for initiative managers) to request tree/listener changes from the manager via `send`.
  - `docs/GUIDE.md`: a `"With the bus"` subsection in section 8 (and a conditional note on section 14's daemon line) covering `cos-bus.py`, `signals/tree.py`, fixtures, replay, source approval, `Model` thresholds, and `resolve`.
  - `core/news/2026-12-13-signals-bus.md` (`id: signals-bus`, `for: both`, `restart: false`).
  - `core/recommendations/2026-12-13-signals-bus.toml` (`id = "signals-bus"`, `done_when = "test -f manager.toml && grep -qE '^engine *= *\"bus\"' manager.toml"`).
- **Tests:** existing `test_skills.py`, `test_news.py` and `test_recommend.py` validate the added skill lines, news note and recommendation.
- **Unchanged:** `core/templates/manager.toml` keeps `engine = "watch"`; `watch.py`, `signals.py` and all `core/sources/*.py` stay intact.
- **Not in this phase:** changing the default; removing the watch or any shipped source.

### I1 · A standing specialist as a route leaf

- **Needs:** `b8`, `s8`
- **Paths:** `core/lib/bus/router.py`, `core/lib/bus/listeners.py`, `core/lib/bus/tree_loader.py`, `core/lib/bus/service.py`, `core/lib/specialists/registry.py`, `core/tests/test_bus_specialist*.py`
- **Deliver:**
  - `core/lib/specialists/registry.py`: expose standing listener names and branch validator (`specialist.<initiative>.<name>` valid only when `branch == <initiative>` and `<name>` is an available standing instance in `<initiative>`).
  - `bus/tree_loader.py` and `bus/router.py`: wire `specialist_check` so `tree_loader.check` names any leaf breaking the branch/standing rule and `router.route` refuses cross-branch or unavailable specialist endpoints at runtime (logging `dead` with `reason = "invalid_specialist_leaf"` and routing to `manager`).
  - `bus/listeners.py` and `bus/service.py`: register standing specialists in `known_listeners`, initialize their bookmarks, and validate standing specialist sessions in `session_listener` so `B7`'s `Connector` and `resolve` work for them without touching `core/lib/hubtools/`.
- **Tests:** `core/tests/test_bus_specialist.py` (valid branch leaf delivers and connects; another initiative's specialist in `shop`'s branch fails `tree_loader.check` by name and dead-letters at route time; on-demand or suspended specialist refused).
- **Unchanged:** ad hoc worker routing (workers never subscribe), `core/lib/hubtools/`, `engine = "watch"`.
- **Not in this phase:** any other routing change.

### I2 · The update source on the source contract

- **Needs:** `b8`, `p10`
- **Paths:** `core/bus-sources`, `core/tests/test_bus_source*.py`
- **Deliver:**
  - `core/bus-sources/cos_update.py` and `core/bus-sources/cos_update.toml` (`schedule = "daily 09:00"`, `on_missed = "once"`, `access = "read"`, `replaces = ["update"]`), reading `config["home"]` / `MANAGER_HOME` and `config["root"]` / `COS_ROOT` injected by `Runner` (declaring no `secrets`), calling `core/lib/release/updates.py`, and emitting `kind = "update_available"`, `key = <latest>`, `level = "urgent"` when any intervening release has `kind == "security"` else `"important"`, and `{"bookmark": {"told": <latest>}}`.
- **Tests:** `core/tests/test_bus_source_cos_update.py` (against temp `file://` git release repos: normal vs security release, told once per version, `hold` respected except security, `source_spec.load_all` replaces classic `update` so only `cos_update` runs under `bus`).
- **Unchanged:** `core/sources/update.py` stays in place for `engine = "watch"`; default engine remains `"watch"`.
- **Not in this phase:** changing the default engine.

### TB · The tour: the bus

- **Needs:** `d3`, `b9`
- **Paths:** `core/demo`, `core/lib/demo`, `core/lib/bus`, `core/bin/cos-bus.py`, `core/tests/test_demo_*.py`, `core/tests/test_bus_*.py`
- **Deliver:**
  - Seed in `core/demo/seed/` (scripted bus sources with `.toml` and approvals, `signals/tree.py` exercising `Rule`, `Pick`, `Lookup`, `Model` via a demo-only table callable in `core/demo/`, `Route` with owner chain and FYI, `Keep`, `Raise`, `Drop`, `signals/fixtures/`, and short second-scale `[signals]` waits in demo `manager.toml`).
  - Stand-in play lines and tour beats in `core/demo/` and `core/lib/demo/` for: (1) event → tree → route → queue → push; (2) keyed dedupe; (3) `handled`; (4) `delegated` to worker then `handled`; (5) `passed` twice → Attention item with chain notes → Ann answers → relayed back; (6) auto-pass on time and immediate urgent pass when an IM is down; (7) `UNSURE` in `shop` branch (IM requests rule) and at root (`manager` adds rule + fixture, runs `fixtures` and `replay`); (8) `Lookup` + `Drop` + `digest`, and an urgent twin never dropped; (9) FYI listener owing nothing; (10) missed schedule (`once` vs `skip` via `--pretend-slept` / fake clock); (11) `source_down` after 3 failures and `source_up` on recovery.
  - Fix any defect the tour uncovers in `core/lib/bus/` or `core/bin/cos-bus.py`, each paired with a unit test in `core/tests/test_bus_*.py`.
- **Tests:** `core/tests/test_demo_bus.py` (and the full headless tour run in `test_demo_tour.py`).
- **Unchanged:** non-bus demo beats; primary-home isolation guards.
- **Not in this phase:** beats of other tracks.

## Rules for whoever builds this

1. Read `docs/design/vision.md` and this file first. Look every name, path, entry field and setting
   up here; reply `BLOCKED` rather than inventing when a contradiction appears.
2. Build only your phase's deliverables within its allowed `paths`. Its "Not in this phase" list is
   binding.
3. Python 3.9, standard library only, `from __future__ import annotations`, PEP 585/604 type
   annotations (`list[str]`, `str | None`), docstrings on everything public, `mypy --strict` and
   `ruff` clean, files <= 400 lines, functions <= 50 lines, complexity <= 10. No `noqa`, no
   `type: ignore`, no skipped test, no stand-in data in production code.
4. Inject `clock`, `tz`, `env`, paths and `run_proc`; run nothing at module import; follow the
   `model → store → logic → service` layer order strictly.
5. Run tests **only** through `box.sh test` (`-p 'test_x.py'`), with temp homes, temp hub dirs and
   passed-in clocks — never touching a real home, Herdr, session, unit manager or network.
6. Keep made-up names only (`Ann`; `shop`, `blog`, `acme`; `*.example`).

## Not built by an unattended run

Each requires Ann and a live setup: setting `[signals] engine = "bus"` in a real manager home;
enabling or starting the systemd or launchd bus unit on the host; approving real service sources in
an install and merging real mailbox pollers or client domain tables into an install's
`signals/tree.py`; adding a real external model client to a `Model` node; an Attention panel UI
tab for bus metrics; and running `bin/demo` in a live GUI window.
