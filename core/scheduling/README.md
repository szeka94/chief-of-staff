# Scheduling the daily archive

`core/bin/archive.py` keeps `TODO.md` and `journal.md` to today: ticked items move to
`## Done today`, and earlier days move to `archive/todos/` and `archive/journal/`. It should run
**whenever TODO.md changes** (so a ticked item moves at once) and **daily just after midnight**
(so a new day starts clean even if nothing changed).

`/install` sets this up for you, with your OK. These are the files it uses, and the steps, if you
want to do it by hand. Replace `{{home}}` with the private manager home's absolute path and `{{python3}}` with
Python's real path (`python3 -c 'import sys; print(sys.executable)'`; a pyenv or asdf shim
can fail in a background job).

## macOS (launchd)

One file: `launchd/com.chief-of-staff.archive.plist` (`WatchPaths` for TODO.md,
`StartCalendarInterval` for 00:05; a run missed while the Mac slept happens when it wakes).

```bash
f=~/Library/LaunchAgents/com.chief-of-staff.archive.plist
sed -e "s#{{home}}#$PWD#g" -e "s#{{python3}}#$(python3 -c 'import sys; print(sys.executable)')#g" \
    core/scheduling/launchd/com.chief-of-staff.archive.plist > "$f"
launchctl bootstrap "gui/$(id -u)" "$f"
launchctl print "gui/$(id -u)/com.chief-of-staff.archive" | grep -E 'state|last exit'
```

Remove: `launchctl bootout "gui/$(id -u)/com.chief-of-staff.archive" && rm "$f"`.
Errors go to `/tmp/chief-of-staff-archive.log`.

**Keep both the home and checkout out of `~/Documents`, `~/Desktop` and `~/Downloads` on macOS.** Those folders are
privacy-protected, and a background job reading them fails with "Operation not permitted" unless
Python is given Full Disk Access. `~/chief-of-staff` works without it.

## Linux (systemd user units)

Three files in `systemd/`: a `.service` (the run), a `.path` (on TODO.md changes) and a `.timer`
(00:05; `Persistent=true` catches up after sleep).

```bash
d=~/.config/systemd/user; mkdir -p "$d"
for u in core/scheduling/systemd/chief-of-staff-archive.*; do
  sed -e "s#{{home}}#$PWD#g" -e "s#{{python3}}#$(python3 -c 'import sys; print(sys.executable)')#g" "$u" > "$d/$(basename "$u")"
done
systemctl --user daemon-reload
systemctl --user enable --now chief-of-staff-archive.path chief-of-staff-archive.timer
systemctl --user list-timers chief-of-staff-archive.timer
```

Remove: `systemctl --user disable --now chief-of-staff-archive.path chief-of-staff-archive.timer`,
then delete the three files.

## Check it works

```bash
python3 core/bin/archive.py          # by hand: writes only if something moved
python3 -m unittest discover -s core/tests
```

Tick an item in `TODO.md`; within a few seconds it sits under `## Done today` with today's date.

## Signals bus (opt-in)

`systemd/chief-of-staff-bus.service` and `launchd/com.chief-of-staff.bus.plist` are templates
for one long-running user service per manager home. They are not installed or enabled by
`/install` or `cos run`. They do not start a session. Use distinct unit names (and launchd
labels) for separate homes.

Both templates take `{{home}}` (the manager's absolute home path) and `{{python3}}` (the
absolute interpreter path). The service refuses to poll unless the manager's `manager.toml`
sets `[signals] engine = "bus"`. End any classic watch for this home and its initiatives
before starting the service: it holds their same watch locks. On the first tick it imports
classic source memory and pending signals. To inspect the last tick without polling, use
`core/bin/cos-bus.py --home <home> status`.
