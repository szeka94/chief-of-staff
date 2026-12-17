---
id: pi-protected
for: both
title: Pi agents can't push to production branches, call protected ports or drive a browser
---
The pi gate now refuses, whatever a rule allows: a push to or a delete of `master` as well as `main`,
of the remote's default branch, and of the branches an initiative names; a merge through `gh api`;
a call to a local address an initiative names; and every browser tool. The default rules name git
verbs instead of `Bash(git *)`, and git that loses work (`stash`, `clean`, `reset --hard`,
`checkout -- .`) needs a rule that names it.

**When to use it:** Before pi agents work in an initiative whose deploy branch isn't `main` or
`master`, or that has a tool gateway on a local port without a login.

**How to start:** The manager runs, for each such initiative,
`python3 core/bin/policy.py protect shop --branch staging --endpoint localhost:7865 --why "staging deploys"`.
It holds from the agent's next call; no restart. An initiative manager sends the branches and ports
to the manager. This stops mistakes, not an agent that runs code it wrote: protect the branch on the
remote and put a login on the gateway too.

**Journal:** `HH:MM [global] news: protected branches and ports set for <initiatives>`.
