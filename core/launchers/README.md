# Launchers

A menu or Dock entry that does what `manager` does: opens the Herdr window on your manager.
`/install` sets the right one up with your OK. Replace `{{home}}` with the private manager home's absolute path.

## macOS: `~/Applications/Manager.app`

```bash
app=~/Applications/Manager.app
mkdir -p "$app/Contents/MacOS"
cp core/launchers/macos/Info.plist "$app/Contents/"
sed "s#{{home}}#$PWD#g" core/launchers/macos/manager > "$app/Contents/MacOS/manager"
chmod +x "$app/Contents/MacOS/manager"
```

It shows in Launchpad and Spotlight as "Manager"; drag it to the Dock to keep it. The first open
may ask to confirm an app from the internet: right-click → Open. Remove: `rm -rf "$app"`.

## Linux: `~/.local/share/applications/chief-of-staff.desktop`

```bash
d=~/.local/share/applications; mkdir -p "$d"
sed "s#{{home}}#$PWD#g" core/launchers/linux/chief-of-staff.desktop > "$d/chief-of-staff.desktop"
```

It shows in the app menu as "Manager". Remove: `rm "$d/chief-of-staff.desktop"`.

## Demo launcher

`bin/demo up` renders `chief-of-staff-demo.desktop` inside the demo folder. It opens only
that demo. The entry is not installed in the app menu; `bin/demo rm` removes it with the demo.
