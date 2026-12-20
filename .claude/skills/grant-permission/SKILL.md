---
name: grant-permission
description: "Review a pi agent's permission request, write an owner decision in plain words, or act on the daily policy_requests line. Only for the manager."
---

# Keep pi agents working

A `permission` message from the hub gives the request id, exact blocked call and reason.
Check what the call will actually do and whether the work needs it. Answer with
`decide_permission` (`request`, `verdict`, `note`, `scope`):

- **Grant** the smallest useful scope: `once` for the exact call, `task` until the session ends,
  `always` only for routine work appropriate for that role in this initiative. A rule takes effect
  on the next call. Do not edit policy files by hand.
- **Done** if you did the work within your own authority; put the result in `note`.
- **Deny** if it is not needed or safe; say why and give another way to proceed.
- **Escalate** when only the owner can decide. Never grant a never-list or owner-only ask call.
  Use `note` for one or two plain sentences: what the agent needs this for and what changes.
  No command, arguments or code in the note. The hub puts the exact call under Details and the
  owner chooses Allow once or Not yet. Only the panel's click makes an expiring one-call grant.
  An answer in chat is not a click; you can still do the work yourself under your own rules.

At each `policy_requests` line, look over the requests for that initiative. If the same safe call
was asked for three times, make it a standing rule or delegate the narrow rule to its initiative
manager. Leave denials that nobody asked about alone. Don't turn an owner-only decision into a
standing rule. The source expires old grants and logs what it removed.

- COS assigns a review only after a live hub advertises `decide_permission`. If a reviewer becomes
  unavailable, COS can move the request to another eligible reviewer or to the exact policy item in
  the owner's Attention list. The authorized `policy.py decide` CLI still checks that the caller is
  the assigned reviewer.
- A rule you add closes the waiting requests it covers, also on the owner's list, and tells the agents.
- Standing rule: `python3 core/bin/policy.py grant shop --role agent --allow 'Bash(pnpm test *)' --why 'Routine checks'`.
- Delegate: `python3 core/bin/policy.py grant shop --role initiative-manager --im-may-grant --allow 'Bash(pnpm test *)' --why 'Routine checks'`.
- Protect a branch that deploys or a local port with no login, for every agent of an initiative:
  `python3 core/bin/policy.py protect shop --branch staging --endpoint localhost:7865 --why 'staging deploys'`.
  A folder with private data the same way: `--path /srv/shop/dumps`. It holds for every tool, wherever
  the agent starts, and refuses a search from above it. For login files inside the code agents search, use
  `--hide <path>` instead: naming them is refused, a search leaves them out. No grant opens these, and only the owner takes one off.
- Deny a call for one role: `python3 core/bin/policy.py deny shop --role agent --rule 'Bash(npm publish *)' --why 'By hand'`
  (`--remove` takes it out; `deny shop` alone lists them). Never edit the file by hand.
- Not sure what a rule does? `python3 core/bin/policy.py explain --initiative shop --role agent '<call>'` answers as
  an agent in the initiative's folder would get it; add `--folder <worktree>` for one in a worktree.
- Git that loses work (`git stash`, `git clean`, `git reset --hard`, `git checkout -- .`) needs a rule
  that names it. Grant it `once`, if at all.
- Restart only when what the session starts with changed (a model, an MCP server or an extension).
  Add `--restart` to the grant command; for a worker also pass `--agent <id>` to name it. Use
  `restart_agent` directly for an idle worker if there is no grant to make.

The gate prevents mistakes and keeps a record. It is not an OS sandbox.
