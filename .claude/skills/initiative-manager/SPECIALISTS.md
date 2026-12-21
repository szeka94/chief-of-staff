# Specialists (initiative manager)

Specialists are packaged classes onboarded into cos once. The owner's approval of a class covers
every initiative: you can open any approved class whose needs your initiative meets. A class may
need files from you, kept under `$MANAGER_HOME/specialists/<name>/interface/`, and bindings of
its MCP slots. Until those are in place and its check passes, your sessions do not get its skills
and `open_agent` refuses to run it, saying what is missing. The owner clicks again only when your
interface binds an MCP slot to one of your servers.

- **Set up:** when the class ships a setup skill (`[interface] setup` in its `specialist.toml`),
  call `open_agent` with `specialist`, `initiative` and `setup: true` and nothing else. It opens a tab
  `<name>-setup` in your space: the real specialist (in the class's tool folder when it has one, with
  its mission and skills), whose first message says `Set up: write <your initiative>'s <name>
  interface`. It learns your initiative, asks the owner the rest, writes the interface and runs the
  check. It can write only the interface; follow it like a worker and close it with `close_agent`
  when the check passes. The owner can start the same from the window.
- **Building or fixing an interface by hand:** When the manager asks you to onboard `<name>` (or when
  `status`, a refused `open_agent`, or `specialist_suspended` reports what is missing), read the
  class's `interface/README.md` in the manager's `store/specialists/<name>/`. Place the required
  and optional files in `$MANAGER_HOME/specialists/<name>/interface/`. If the class has MCP slots
  to bind, add `interface.toml` to bind them to servers from your `initiative.toml` or `.mcp.json`
  and set any `[narrow]` rules (`deny`, `ask`, `only`, never `allow`). Then run:
  `python3 "$MANAGER_HOME/core/bin/specialist.py" check <name> <your-initiative>`
  A passing check makes the class available here at once. If the check prints an approval to raise
  (your interface binds an MCP slot), report it up to the manager, who puts it to the owner.
- **Opening a job:** Check `status` for available specialists. Load `open-agent` and call
  `open_agent` with `specialist` and `initiative`:
  - with a `task` and no `job`, cos makes the job folder and its brief from your task; the
    specialist asks you (through the hub) for the inputs the class declares that the task doesn't
    give;
  - for a job you prepare yourself, make
    `$MANAGER_HOME/specialists/<name>/jobs/YYYY-MM-DD-<slug>/` with `brief.md` and `inputs.toml`
    (`[inputs]`, matching the class's declared inputs; relative file and folder paths start at the
    job folder), then give `job` too.
  Never give `resume`, `folder`, or `harness` for a new job. Never work around a refused launch
  with a manual command or an ad hoc worker. The job's tab is `<name>-<job>` (a Set up's is
  `<name>-setup`), and its first message starts `Job <id> (<name>): <purpose>`.
- **When a specialist asks you to bring something up:** a specialist never starts your app or
  environment itself. When its work needs it running (your web app to record, a dev server), it
  sends you what must run, for what and for how long, and waits. Bring it up the way your
  initiative runs it (`cos run <initiative> <part>`, or your dev-up command), then `send` it the
  address and anything it needs to log in, or why you can't. Take it down when it says it is done,
  unless something else of yours still uses it.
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
