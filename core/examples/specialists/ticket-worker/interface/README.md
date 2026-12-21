# Ticket-worker interface

Put `worker.json` here: the project skill a loop worker runs for a ticket (`skill`) and any other
project skills it should apply (`additional_skills`, may be empty). See `sample/worker.json`. The
skills must exist in the initiative's own worker checkout.

This class runs no tab of its own (`mode = "skills"`). The initiative's ticket loop keeps
admission, permissions, isolation, credentials, retries and release; the class only shapes the
prompt one existing launch gets. The loop calls `core/bin/ticket_worker.py`:

- `prepare <ticket> <base> <invocation>`, after its own admission checks, with the board's work
  item (or `{"title": …, "body": …}`) on stdin. It prints the prompt to launch with. While the
  class or this interface is not approved, it prints the loop's own invocation unchanged.
- `result <ticket> <token>` records the outcome the loop saw.
- `snapshot <ticket>` records a ticket that a worker already has, without a launch.
- `list` prints what is recorded: the ticket's text, its last event and last handoff. A handoff
  says a launch was prepared, not that the worker is still running.
