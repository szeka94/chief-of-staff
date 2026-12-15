# Release migrations

Name each file `<version>-<id>.toml`. Use a stable lowercase id, never reused or renamed. The
version and id in the file must match its name. When a home skips releases, the steps run in
numeric version order, then in file-name order within each release.

```toml
id = "shop-settings"
version = "1.8.0"
kind = "auto"
apply = "mkdir -p store/shop"
done_when = "test -d store/shop"
```

- `done_when` is required. It runs from the home, makes no changes and exits zero when the step
  is done. The check, not the log, decides whether to skip a step.
- `auto` steps have an `apply` command, also run from the home. Make it safe to retry after a
  partial failure. If it fails, or the check still fails afterward, nothing later runs. The
  home records each attempted step in `.cos/migrations.log`.
- `ask` steps have `question`, `recommended` and `record_to`, with an optional `why`, instead of
  `apply`. The manager brings them to the owner one at a time, just like the original files in
  `core/recommendations/`. Those files keep their ids and go first, as version `0.0.0` asks.

Use `cos migrate --dry-run` to list pending automatic steps without applying them. `--to V`
limits the run to that version or earlier; the default is `core/VERSION`. A successful run
records the target in `.cos/version.toml`; asks do not hold it back. Dry runs and failed runs
leave the stamp alone.
