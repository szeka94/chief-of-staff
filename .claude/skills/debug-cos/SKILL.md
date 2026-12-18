---
name: debug-cos
description: Find out what happened in cos - an agent that did something odd, a hub message that never arrived, a tab that vanished, a signal that didn't fire, the window or a mod misbehaving - from its logs before reading code. Use when debugging or fixing the manager, an initiative manager, the hub, signals or Herdr.
---

# Debug cos

Logs first, code second. `docs/DEBUGGING.md` lists every log and its fields.

1. **Is the trace on?** `cos logs --path`. Off: `[debug] trace = true` in the portfolio home's
   `manager.toml` (it applies at once). Nothing for a session: `python3 core/bin/cos-trace.py wire
   --check` (wiring reaches new sessions), then `trace-errors.log` beside the logs.
2. **Narrow to the moment.** `cos logs --since 1h --agent <manager|im:<i>|t42> --herdr`; failures
   alone with `--errors`. Note the session id (`sid`) and time.
3. **Read the whole call** in that session's transcript (`session.start` names the file): input,
   output and reasoning, which the trace leaves out.
4. **By symptom.**
   - Hub message lost: the sender's `cos logs --tool mcp__cos__send`, the receiver's `prompt` lines
     with `hub=`, then the hub's own log in `~/.cache/claude-cli-nodejs/<project>/mcp-logs-cos/`.
   - Signal didn't fire: `<home>/.signals/log.jsonl`, `signals.py --try <source>`.
   - Tab or terminal gone: `cos logs --only-herdr --ev hc.finished`, `hc ls --all`, `hc read <t>`.
   - Window or mod: `herdr-app status`, `cos logs --only-herdr --ev app.errors`, `herdr-app check`,
     `herdr-app shot`; the `herdr-mod` skill for the fix.
5. **Fix where it belongs.** `core/` changes go upstream (CONTRIBUTING.md); a home's own rule in
   `skills/`. A test that reproduces the failure comes before the fix.

When `feedback_history` is available, check it for the same symptom and link related ids with
`feedback_triage`. Doctor works from the evidence packet feedback prepares, never from raw
transcripts in a public place. Turn its finding into a regression test with fictional fixtures.
Keep the upstream revision, local patch, verified version and rollback point in the private record
(GUIDE section 19).

Never read or print the window's token files, secrets or `.env` files to debug; the trace never
holds them either.
