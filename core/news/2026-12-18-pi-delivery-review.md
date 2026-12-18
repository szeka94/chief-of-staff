---
id: pi-delivery-review
for: both
title: Verify Pi delivery and send permission reviews to an eligible reviewer
---
A queued `send` reply confirms that COS accepted the message. Check the recipient or delivery
record before relying on it. Ordinary work can reach an idle session while a permission review is
waiting.

COS offers an exact Pi permission review only to a live hub that has advertised
`decide_permission`. If no eligible reviewer is available, the original request moves to the
owner's policy item in Attention. Use that item for the one-call decision. A denied call stays
blocked.
