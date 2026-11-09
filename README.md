# chief-of-staff

One manager for all your projects, in Claude Code. How it works: [docs/GUIDE.md](docs/GUIDE.md).

```bash
# fork this repo (private), then:
git clone <your-fork> ~/chief-of-staff && cd ~/chief-of-staff
git remote add upstream git@github.com:szeka94/chief-of-staff.git

./bin/manager            # first run: sets you up; puts `manager` on your PATH
manager                  # from then on, from anywhere: your manager

DEBUG=1 ./bin/manager    # rehearse the setup in a throwaway sandbox (starts over each time)
git pull upstream main   # get improvements
```

Needs Claude Code, git and Python 3. The setup installs the [Herdr](https://herdr.dev) GUI.
