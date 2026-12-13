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
