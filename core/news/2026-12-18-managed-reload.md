---
id: managed-reload
for: both
title: Verify the native session and tool list when a manager reloads
---
An owner can enable managed reload for the portfolio manager and delegate reload of initiative
managers to it. Ask the portfolio manager before reloading an initiative manager. The target needs
a quiet turn and the installation's reload adapter.

Use the existing `restart` tool. A queued reply means the reload will wait for the target to be
idle. Read the receipt with `status: true` on that tool. `tools-ready` means the replacement kept
the native conversation and returned its role's tools. If the receipt says `unknown`, leave it for
the owner to reconcile before trying again. See Managed reload in `docs/GUIDE.md`.
