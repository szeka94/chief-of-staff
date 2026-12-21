---
name: feedback
description: Capture concrete Chief of Staff workflow friction in the private history for Doctor to investigate.
---

# Feedback

The private feedback history preserves observations and investigations as Chief of Staff evolves.
The portfolio manager uses that evidence to decide what to improve.

Report a real observation while it is fresh, or at task wrap-up if a workaround let you continue.
Look for missing tools, repeated or misrouted permission requests, missing visibility, unreliable
delivery and extra handoff steps. A manager can capture an issue the owner points out in the
owner's words. If you describe your own experience, include what you tried, expected and saw, why
it mattered, and any workaround or improvement you can suggest.

Call cos `feedback` with `text` containing the original account. Give the harness, initiative
and current conversation ID if known. An ad hoc session can omit the initiative. Include
`references` to permitted private evidence if useful. Omit secrets and customer data.

If the hub's tools fail (the hub ended, or it can't load the code), file from your shell:
`python3 "$MANAGER_HOME/core/bin/cos-mcp.py" feedback "<text>" --initiative <i>` (your session
and harness come from the shell; `--session`, `--harness`, `--related` and `--reference` as
above). It writes the same record with the same checks.

The manager, and an initiative manager for its own agents, can file for another agent: add
`on_behalf_of` with its id (`--on-behalf-of` from the shell), and give that agent's harness,
initiative and session, not yours. The record names you as the relayer.

For example, file `text` “The review tab was idle. I expected my message to wake it, but the
hub only queued it. Review moved to the next turn. I put the notes in the next launch prompt”
and `harness` “pi”. Keep the returned feedback ID. For another observation or new evidence,
submit new text with the earlier ID in `related`.

Each new record reaches the manager within minutes as an important `feedback_new` signal line
with your words (and your initiative manager too, when you work in an initiative), so it is acted
on the same hour. You don't need to `send` it as well. A manager or initiative manager that gets
the line follows the signal playbook's `feedback_new` section.

Doctor investigates asynchronously using available evidence tied to the submitting session and
notes any gaps. It proposes a fix and verification. The portfolio manager decides whether to
assign upstream work or route an installation change through its owner. Continue using the usual
permission and approval processes when work needs authorization.
