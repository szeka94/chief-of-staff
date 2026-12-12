---
id: pi-ask-precedence
for: both
title: Pi ask rules take precedence over allow rules
---
A pi tool call that matches an `ask` rule now needs the owner's approval even when a broad
`allow` rule or an ordinary grant also matches. In a compound shell command, one matching part
is enough to hold the whole call. Existing `deny` rules still apply.

**When to use it:** If the pi gate says a call needs the owner each time, don't add an allow rule
or hand out a grant to clear it.

**How to start:** The agent calls `request_permission` with the denial ID. The owner can approve
that exact call once in Attention. No restart is needed.

**Journal:** `HH:MM [global] news: pi ask rules now take precedence over allows and ordinary grants`.
