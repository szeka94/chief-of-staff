---
id: worker-review
for: both
title: Workers review their own change before the pull request
---
Every worker has a hub tool `review_guide`: a short way to review its own change before it opens a pull request.
A Codex worker is told to use it. Tell a Claude worker in its brief: "Before you open the pull request, load
the cos tool review_guide and do what it says."

**When to use it:** in each brief that ends in a pull request.

**How to start:** nothing to restart: workers opened from now on have it.

**Journal:** `HH:MM [global] news: review_guide for workers`.
