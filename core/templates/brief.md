# Brief: {{what}} ({{date}})

## {{owner}}'s ask
Their words, quoted.

## Context
What the agent needs that it can't find in the initiative: facts, links, earlier decisions.

## Scope
What's in; what's explicitly out.

## How it ships
A branch off `{{base}}` and a pull request into it; or, for an investigation, a report from
`core/templates/report.md` written to `.manager/reports/YYYY-MM-DD-<topic>.md`.
If this changes a process (how something is built, tested, released or deployed), every skill and
doc that describes it is updated in the same pull request: list them here, and in the PR.

## Limits
The charter's hard limits that apply, and anything {{owner}} said.

Write for {{owner}}: plain words, outcomes first. Blockers and milestones go, with the hub's
`send`, to whoever opened you (or the initiative's initiative manager, when it has one).
Something only {{owner}} can decide goes in their Attention list with the hub's `raise`; their
answer comes back relayed by the initiative's initiative manager (or the manager), with `send`.
An answer relayed that way is {{owner}}'s: don't ask {{owner}} the same thing again.

Whoever opened you may change the scope with `send` while you work. Take a change that stays
inside the charter; only one that crosses its hard limits, or that needs {{owner}}'s own say,
goes back to them.
