# The demo

The demo runs a made-up portfolio, **Ann's Bakehouse**, in a separate folder and its own Herdr
window. It shows the manager, initiative managers, workers, Attention and pi permission review
working together end to end without touching your live manager, your Herdr window or any outside
account.

- **`shop`** has an initiative manager, ad hoc workers (`review`, `gate`) and a local git repo.
- **`blog`** has an initiative manager.
- **`acme`** has no initiative manager; the manager handles it directly.

## The three commands

```sh
./bin/demo          # create the demo home and open its own Herdr window
./bin/demo tour     # step through the tour in that window (add --auto for no pauses)
./bin/demo rm       # stop the demo window and core and remove every trace
```

Without Herdr, run the same tour in memory:

```sh
./bin/demo --headless
```

By default the demo lives in `${TMPDIR:-/tmp}/cos-demo-<uid>` (outside `$HOME`).
If `$TMPDIR` is inside `$HOME`, the demo uses `/tmp/cos-demo-<uid>` instead.
Pass `--dir <path>` before or after any subcommand, or set `COS_DEMO_DIR`, to pick another folder
outside `$HOME`.
Other subcommands: `init`, `status`, `up`, `down`, `cue <beat|next>`, and `reset`.

## The tour

| Beat | What you see |
|---|---|
| `010-status` · See the portfolio | Shop and blog have initiative managers running; acme does not. |
| `020-message` · Send a message | Shop’s initiative manager gets the checkout note as soon as the manager sends it. |
| `030-raise-answer-relay` · Raise, answer and relay | Ann chooses Keep in Attention, and the initiative manager relays the answer to the worker. |
| `040-open-close-agent` · Open and close a worker | The manager opens a review tab and closes it without closing the initiative manager. |
| `050-pi-permission` · Review a pi permission request | The pi worker asks for permission, and shop’s scripted reviewer sends back a decision. |
| `110-bus-route-push` · Route an order to shop | The order source feeds the tree. Shop’s bookmarked queue pushes the order after its delivery wait. |
| `120-bus-dedupe` · See a keyed repeat collapse | The source sends the same key again. No second event or push appears. |
| `130-bus-handled` · Handle an owned order | Shop marks the oven order handled. It no longer owes a response. |
| `140-bus-delegated` · Delegate without giving up ownership | A worker checks the banner and reports back. Shop keeps the claim and resolves it on receipt. |
| `150-bus-passed-attention-answer` · Pass twice and ask Ann | Both pass notes follow the order into Attention. Ann answers and shop receives her decision to use the blue tray. |
| `160-bus-auto-pass` · Pass on time or when an urgent owner is down | The unanswered note moves to the manager after its wait. With shop down, the urgent order passes immediately and does not reappear when shop returns. |
| `170-bus-unsure-branch` · Send uncertain mail to its branch owner | The local decision table is not confident enough. Shop gets the mail and asks the manager for a rule. |
| `180-bus-unsure-root-replay` · Test and replay a new rule | The manager receives an unclassified tray count, replays a new rule, checks the fixtures and classifies the next count. |
| `190-bus-lookup-drop-urgent` · Look up a statement without dropping its urgent twin | The books confirm both statements are filed. Only the ordinary notice drops and counts in the digest. The urgent one reaches shop. |
| `200-bus-fyi-listener` · Copy a listener without giving it work | Blog receives the stock notice as FYI and cannot resolve it. Shop is the owner. |
| `210-bus-missed-schedule` · Wake after missed reviews | After two weeks away, the once schedule runs once and the skip schedule waits for its next slot. |
| `220-bus-source-health` · Report a source down and back up | Three failed polls mark the shop source down. Its next successful poll reports recovery. |
| `310-signals-wait-messages-now` · Messages arrive while signals wait | Shop receives the pricing note immediately. The signal stays in the queue. |
| `320-durable-queue-down` · Catch up after blog comes back | With blog down, its draft queues and an urgent signal passes up. On return blog gets the draft before its waiting signal, then takes the quiet report with read_messages. |
| `330-worker-reaches-manager` · A worker reaches the manager | The pricing worker reaches the manager and shop gets an FYI copy. |
| `340-handoff-brief` · Hand work over as a brief | Shop receives a link to the pricing brief and sends back a quiet report that points to the same brief. There is no inbox file. |
| `350-close-resume-by-id` · Resume the same worker by id | The manager closes the pricing worker and reopens its conversation by id. The worker uses a saved value without replaying its opening brief. |
| `360-exact-action-grant` · Approve one exact command | Ann allows the displayed command once. A different command does not use the grant, and the exact command prompts again on its second try. |
| `370-wind-down` · Wind down, wait, or stop now | Blog saves a pick-up note and stops cleanly. Shop ignores the checklist: the deadline closes nothing. Stop now skips the checklist and closes only the selected manager tab. |
| `380-loop-waiting` · A waiting loop recovers | The loop probe reports that worker_loop is waiting, then reports recovery when it runs again. |
| `990-nothing-leaked` · Nothing leaked | The second home, its Herdr state and its hub are untouched; no real agent or Herdr executable was called. |

The isolation checks in `990-nothing-leaked` run only in the headless tour.

## The agents are scripted

The agents are scripted: no model, no account, no network.

`core/demo/bin/claude` stands in for Claude Code and pi, parses the real launch flags, and speaks
MCP over stdio to the real `core/bin/cos-mcp.py`. Each role follows deterministic rules in
`core/demo/plays/`.

## Removing every trace

Before writing anything, the demo checks that the target folder is outside `$HOME`, `ROOT` and
`$MANAGER_HOME`, and either new, empty or marked by `.cos-demo`. Any path created outside the demo
folder (the place's hub folder and Herdr state and socket paths) is recorded in `manifest.json`
with its device and inode.

`./bin/demo rm` closes the demo's tabs by id, closes the demo window, stops the demo `hc` core,
deletes only the verified entries in `manifest.json`, and removes the demo folder.

## Tested Herdr versions

- `herdr-app 0.1.21`
- `hc 0.1.23`

## The chat window, scripted (separate from the tour)

`core/herdr/chat/` is the chat window: the owner's conversations with the manager and each
initiative manager, read from their own sessions (docs/design/chat.md). It has a second, scripted
source for the demo: a chat with a live trace of hub tool calls, charts, a sortable table, files to
save, a decision answered in the chat, messages arriving from initiative managers and workers, the
team's hub traffic, a voice mode and slash commands.

**Every scripted reply is a demo.** That source connects to nothing: no agent, no model, no hub, no
network. The header says "demo replies, not connected", and voice mode says nothing is recorded.
The conversation lives in memory and is gone when the window closes. The only thing it writes is a
file you choose to save, into a folder you pick.

In the demo window, the tour tab's **Chat (demo)** button opens it with the scripted source (props
`{"source": "demo"}`); its × closes it. It is not a beat of the tour, and nothing opens it for you.
The demo links the mod as `chat` (its icons are found by that name). Without those props, as from
the palette's entry **Chat with the manager and initiative managers**, the same window is the live one, and it says in one sentence why it
can't show anything until chat is set up and switched on.

To try the scripted window in another Herdr, link the mod under the name `chat`, then open it as a
tab with the props (`mod.open` takes none):

```sh
ln -s "$PWD/core/herdr/chat" "${HERDR_APP_HOME:-$HOME/.config/herdr-app}/mods/chat"
herdr-app do tab.new '{"mod": "chat", "props": {"source": "demo"}}'
```

Type `/` for its commands, or start with **Show me everything**. Close the tab, and remove the link
to take it away.
