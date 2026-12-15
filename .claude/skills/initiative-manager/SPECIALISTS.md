# Specialists (initiative manager)

Specialists are packaged classes onboarded into cos once and customized for your initiative
through an interface under `$MANAGER_HOME/specialists/<name>/interface/`. Until the interface is
built, its check passes, and the owner approves it, your sessions do not get its skills and
`open_agent` refuses to run it.

- **Building or fixing an interface:** When the manager asks you to onboard `<name>` (or when
  `status` or `specialist_suspended` reports a broken interface), read the class's
  `interface/README.md` in the manager's `store/specialists/<name>/`. Place the required and
  optional files in `$MANAGER_HOME/specialists/<name>/interface/`, add `interface.toml` to bind
  `[mcp]` slots to servers from your `initiative.toml` or `.mcp.json` and set any `[narrow]`
  rules (`deny`, `ask`, `only` — never `allow`), then run:
  `python3 "$MANAGER_HOME/core/bin/specialist.py" check <name> <your-initiative>`
  Report the passing check up to the manager so the owner can approve it.
- **Opening a job:** Check `status` for available specialists. Prepare
  `$MANAGER_HOME/specialists/<name>/jobs/YYYY-MM-DD-<slug>/` with `brief.md` and `inputs.toml`
  (`[inputs]`, matching the class's declared inputs; relative file/folder paths start at the job
  folder). Preparing inputs is your job. Load `open-agent` and call `open_agent` with
  `specialist`, `job`, and `initiative` (never `resume`, `folder`, or `harness` for a new job).
  Never work around a refused launch with a manual command or an ad hoc worker.
- **Draft-then-approve for outward messages:** Outward actions (such as sending messages to
  customers) are held by `ask` in the class policy. On pi, the call stops with "needs the owner
  each time" and raises an Attention item; the specialist drafts the message, waits for the
  owner's click in Attention (which grants that exact call once), and sends only the approved
  draft.
- **Closing and resuming:** Call `close_agent` when the job's work has landed; closing archives
  the transcript and launch manifest under `transcripts/<job>/` for the manager only. To resume
  that conversation later, call `open_agent` with `specialist`, `resume` (the job id returned by
  `close_agent`), and `initiative`. Standing specialists (`lifetime = "standing"`) run as parts
  of your initiative (`cos run` / `cos stop` / `cos restart`) and can receive routed events from
  the signals bus when the manager wires them into `signals/tree.py`.
