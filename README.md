# chief-of-staff

One manager for all your projects, in Claude Code. How it works: [docs/GUIDE.md](docs/GUIDE.md).

```bash
# fork this repo (private), then:
git clone <your-fork> ~/chief-of-staff && cd ~/chief-of-staff
git remote add upstream git@github.com:szeka94/chief-of-staff.git

claude /install          # once: asks about you and your projects, sets everything up
claude                   # from then on: your manager

git pull upstream main   # get improvements
```

Needs Claude Code, git and Python 3. `/install` installs the [Herdr](https://herdr.dev) GUI.
