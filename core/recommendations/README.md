# Release recommendations

Each `.toml` file here is something a release added that an owner can start using, but that a
pull alone doesn't switch on: a source to turn on, a setting, a skill, a change in an initiative.
After someone pulls a release that brings a new file, their manager's `recommend` source
(`core/sources/recommend.py`) turns it into a question for them in the briefing. The question is
kept in their `asks/` like any other.

The same limits keep it from nagging: one recommendation is open at a time (in file-name order),
there are at most two questions a day, "later" snoozes it, and "skip" means it is never asked
again. Someone who pulls five releases at once gets them one by one, not five at once.

These files are closed: they keep their ids and are asked first, as version `0.0.0`. A new
recommendation is an `ask` step in `core/migrations/` (see its README), which the same source asks.

## When to add one

Add one only when the owner has to do something to benefit. A fix, or a change that works as soon
as it is pulled, needs no question. Add the file in the same PR as the change it recommends.

## The file

Name it `YYYY-MM-DD-<id>.toml`, dated on the day the PR is made, so that recommendations are asked
in the order they shipped.

```toml
id = "example-source"            # lowercase-with-dashes; never reuse or rename one
question = "Turn on the example source, so the manager hears when X happens?"
why = "Without it, X is noticed only when you mention it."
recommended = "Yes: copy core/examples/sources/example.py to sources/, then restart the watch."
record_to = "sources/example.py"
done_when = "test -f sources/example.py"
```

- **`done_when` is required.** It is a shell check, run from the manager's home, that exits 0 once
  the improvement is in use. It keeps the question from anyone who has the improvement already:
  owners who set it up by hand, and new installs whose setup does it. It also closes the question
  the moment the owner acts on it.
- Write it for someone who has never seen the change: what it does for them, in one line, and the
  exact steps in `recommended`.
- The fields are those of an ask (`core/lib/asks.py`).
- Once released, its `id` never changes: owners who answered or skipped it keep that answer under
  the `id`. To ask something new, add a new file.
