---
id: worker-review
for: both
title: Workers review their own change before the pull request, and a Codex worker reads the app's logs
---
Every worker has a hub tool `review_guide`: a short way to review its own change before it opens a pull request.
A Codex worker is told to use it. Tell a Claude worker in its brief: "Before you open the pull request, load
the cos tool review_guide and do what it says."

A Codex worker also has `app_logs`: the last lines of the local app's logs, read only. It runs the `logs` command a
part has in the initiative's `initiative.toml`. Without one the tool says so, so add it for the parts a worker
needs, like `logs = "shop --logs api -n 200"`. The command must only print and end by itself.

**When to use it:** in each brief that ends in a pull request, and when you set up an initiative for Codex.

**How to start:** restart at a quiet moment.

**Journal:** `HH:MM [global] news: review_guide and app_logs for workers`.
