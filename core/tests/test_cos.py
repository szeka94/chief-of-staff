"""Tests for cos: core/lib/toml_lite.py, core/lib/initiative.py and core/bin/cos.py, with a stand-in
for Herdr (the real one is never touched). Run: python3 -m unittest discover -s core/tests"""

from __future__ import annotations

import importlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core" / "lib"))

import callbacks
import feedback
import initiative  # noqa: E402
import toml_lite  # noqa: E402
import winddown
from herdr import HerdrError, Snapshot  # noqa: E402

_spec = importlib.util.spec_from_file_location("cos", ROOT / "core" / "bin" / "cos.py")
cos = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cos)

try:
    import tomllib
except ImportError:          # Python < 3.11: the comparison tests are skipped
    tomllib = None


class FakeHerdr:
    """Spaces and tabs in memory. A tab's program is live unless its name is in `dead`;
    `working` names tabs whose agent is working. `calls` records every do(). A tab opened with an
    argv runs Claude Code (hc's `agent`), unless its id is in `shell` (its program exited, and the
    tab's shell is left); one opened without runs a shell."""

    def __init__(self) -> None:
        self.spaces = []
        self.calls = []
        self.dead = set()            # tab ids whose program ended
        self.never = set()           # tab names whose program never runs
        self.working = set()
        self.n = 0
        self.screens = {}            # terminal → what `read` shows
        self.keyed = []              # (terminal, keys) for every keys()
        self.sent = []               # (terminal, text) for every send()
        self.labels = {}             # terminal → its labels (the hub's registry)
        self.blocked = set()         # terminals whose agent waits on a dialog: send() fails
        self.held = set()            # terminals where a person's draft holds send() past its timeout
        self.send_timeouts = []      # the timeout each send() was given
        self.cwd = {}                # terminal → its working folder (hc ls reports it)
        self.shell = set()           # tab ids whose program exited back to the tab's shell
        self.statuses = {}           # terminal → its status, over working/idle ("blocked": on a prompt)
        self.owners = {}             # terminal → the command its owner pane (for-owner.py) holds
        self.running = {}            # terminal → what its shell runs in front (hc get's foreground)
        self.since = {}              # terminal → since when (ms) it has had its status (hc get's status_ms)
        self.unnamed = set()         # space ids nobody named: called after their first tab's folder
        self.mods = {}               # tab id → its mod panes ({"mod", "props"}), after its terminals

    def available(self) -> bool:
        return True

    def _tab(self, name, argv=None):
        self.n += 1
        return {"id": f"tb{self.n}", "name": name, "argv": argv,
                "terminals": [{"terminal": f"t{self.n}", "pane": f"pt{self.n}", "status": None}]}

    def add_space(self, name, *tabs, folder=None):
        self.spaces.append({"id": f"sp-{name}", "name": name, "folder": folder,
                            "tabs": [self._tab(t) for t in tabs]})

    def given_name(self, space_id):
        return next(("" if s["id"] in self.unnamed else s["name"] for s in self.spaces if s["id"] == space_id), None)

    def snapshot(self) -> Snapshot:
        live = {}
        for s in self.spaces:        # as Herdr does it
            if s["id"] in self.unnamed and s["tabs"] and self.cwd.get(s["tabs"][0]["terminals"][0]["terminal"]):
                s["name"] = Path(self.cwd[s["tabs"][0]["terminals"][0]["terminal"]]).name
        for s in self.spaces:
            for t in s["tabs"]:
                for term in t["terminals"]:
                    term["status"] = self.statuses.get(term["terminal"]) or (
                        "working" if t["name"] in self.working else "idle")
                    if t["id"] not in self.dead and t["name"] not in self.never:
                        agent = "claude-code" if t.get("argv") and t["id"] not in self.shell else "zsh"
                        live[term["terminal"]] = {"address": term["terminal"], "state": "live",
                                                  "cwd": self.cwd.get(term["terminal"]), "agent": agent}
        for address in self.owners.keys() & live.keys():
            live[address]["agent"] = "env"      # as hc names that pane
        return Snapshot(json.loads(json.dumps(self.spaces)), live)

    def do(self, command, args):
        self.calls.append((command, args))
        if command == "space.new":
            self.spaces.append({"id": f"sp-{args['name']}", "name": args["name"],
                                "folder": args.get("folder"),
                                "tabs": [self._tab(args.get("tab") or "1", args.get("argv"))]})
        elif command == "tab.new":
            space = next(s for s in self.spaces if s["id"] == args["space"])
            space["tabs"].append(self._tab(args["name"], args.get("argv")))
        elif command == "tab.close":
            for s in self.spaces:
                s["tabs"] = [t for t in s["tabs"] if t["id"] != args["id"]]
            self.spaces = [s for s in self.spaces if s["tabs"]]
        elif command == "space.rename":
            next(s for s in self.spaces if s["id"] == args["id"])["name"] = args["name"]
            self.unnamed.discard(args["id"])
        elif command == "space.close":
            self.spaces = [s for s in self.spaces if s["id"] != args["id"]]
        elif command in ("tab.move", "pane.close", "tab.rename"):
            self._in_tabs(command, args)
        return {"ok": True}

    def _in_tabs(self, command, args):
        for s in self.spaces:
            for tab in list(s["tabs"]):
                if command == "pane.close":
                    tab["terminals"] = [one for one in tab["terminals"] if one.get("pane") != args["pane"]]
                elif tab["id"] == args["id"] and command == "tab.rename":
                    tab["name"] = args["name"]
                elif tab["id"] == args["id"]:
                    s["tabs"].remove(tab)
                    s["tabs"].insert(args["index"] - 1, tab)

    def read(self, address, lines=0):
        return self.screens.get(address, "")

    def keys(self, address, *keys):
        self.keyed.append((address, keys))
        return {"ok": True}

    def send(self, address, text, *, timeout=30, idle_only=False):
        if address in self.blocked:
            raise HerdrError(f"hc send {address}: blocked")
        if address in self.held:          # a person's draft there outlasts the caller's timeout
            raise HerdrError(f"hc send {address}: Command '['hc', 'send']' timed out after {timeout} seconds")
        self.sent.append((address, text))
        self.send_timeouts.append(timeout)
        return {"ok": True}

    def label(self, address, labels):
        mine = self.labels.setdefault(address, {})
        for k, v in labels.items():
            if v:
                mine[k] = v
            else:
                mine.pop(k, None)
        return {"ok": True}

    def busy(self, address):
        return self.running.get(address, "")

    def get(self, address):
        running = self.running.get(address, "")
        if address in self.owners:               # that pane is its terminal's own process
            argv = ["/usr/bin/python3", "/x/core/bin/for-owner.py", "--home", "/x", self.owners[address]]
            return {"labels": self.labels_of(address), "pid": 1,
                    "foreground": {"pid": 1, "name": "python3", "argv": argv}}
        return {"labels": self.labels_of(address), "pid": 1, "status_ms": self.since.get(address),
                "foreground": {"pid": 2 if running else 1, "name": running or "zsh",
                               "argv": [running or "zsh"]}}

    def panes(self, tab_id):
        tab = next((t for s in self.spaces for t in s["tabs"] if t["id"] == tab_id), None)
        if tab is None:
            return []
        return ([{"pane": f"p{t['terminal']}", "terminal": t["terminal"], "mod": None, "props": {}}
                 for t in tab["terminals"]]
                + [{"pane": f"p{tab_id}-{i}", "terminal": None, **m} for i, m in enumerate(self.mods.get(tab_id, []))])

    def labels_of(self, address):
        return dict(self.labels.get(address, {}))

    def labeled(self, label="cos=1"):
        key, value = label.split("=", 1)
        live = self.snapshot().live
        return {a: self.labels_of(a) for a, l in self.labels.items() if l.get(key) == value and a in live}

    def tabs(self, space):
        s = next((s for s in self.spaces if s["name"] == space), None)
        return [t["name"] for t in s["tabs"]] if s else []

    def tab_argv(self, space, tab):
        s = next(s for s in self.spaces if s["name"] == space)
        return next(t["argv"] for t in s["tabs"] if t["name"] == tab)


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += s


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name).resolve()  # macOS: /var/folders is /private/var/folders, as cos prints it
        # FakeHerdr replaces terminal operations, but manager starts also write
        # layout files. Keep those writes inside this test's temporary tree.
        env = mock.patch.dict(os.environ, {"HERDR_APP_HOME": str(root / "herdr-app")})
        env.start()
        self.addCleanup(env.stop)
        self.home = root / "home"
        self.folder = root / "shop"
        self.folder.mkdir(parents=True)
        (self.home / "initiatives" / "shop").mkdir(parents=True)
        self.herdr = FakeHerdr()
        self.out = io.StringIO()
        self.clock = Clock()
        self.cos = cos.Cos(self.home, herdr=self.herdr, out=self.out, child_out=-3,  # DEVNULL
                           sleep=self.clock.sleep, clock=self.clock)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def write(self, text: str, name: str = "shop") -> None:
        notes = self.home / "initiatives" / name
        notes.mkdir(parents=True, exist_ok=True)
        text = textwrap.dedent(text).replace("FOLDER", str(self.folder))
        (notes / "initiative.toml").write_text(text, encoding="utf-8")

    def load(self, name: str = "shop"):
        return initiative.load(self.home, name)

    def output(self) -> str:
        return self.out.getvalue()

    def manager_toml(self) -> None:
        (self.home / "initiatives" / "shop" / "manager.toml").write_text(
            f'[instance]\nkind = "initiative"\ninitiative = "shop"\nparent = "{self.home}"\n', encoding="utf-8")


SAMPLE = """\
# a comment
folder = "~/src/shop"   # trailing comment
launcher = 'claude-shop --local'
env = { A = "1", "B" = "two words" }

[parts]
plain = "npm run worker"

[parts.services]
run = "stack --up"
up = "test -f \\"x\\""
wait = 1_000
needs = [
  "a",
  "b",   # comment inside
]

[parts."quoted-name"]
on = true
off = false
n = -3
nested = { k = ["x", "y"], t = { u = "v" } }
empty = []
empty_t = {}

[profiles]
default = ["services", "plain"]
unicode = "\\u00e9t\\u00E9"
"""


class TomlLite(unittest.TestCase):
    def test_reads_the_subset(self) -> None:
        data = toml_lite.loads(SAMPLE)
        self.assertEqual(data["env"], {"A": "1", "B": "two words"})
        self.assertEqual(data["parts"]["services"]["needs"], ["a", "b"])
        self.assertEqual(data["parts"]["services"]["wait"], 1000)
        self.assertEqual(data["parts"]["quoted-name"]["nested"], {"k": ["x", "y"], "t": {"u": "v"}})
        self.assertEqual(data["profiles"]["unicode"], "été")

    @unittest.skipIf(tomllib is None, "no tomllib before Python 3.11")
    def test_same_as_tomllib(self) -> None:
        docs = [SAMPLE, (ROOT / "core" / "templates" / "initiative.toml").read_text().replace(
            "{{folder_line}}", 'folder = "x"').replace("{{name}}", "shop"),
            (ROOT / "docs" / "design" / "cos-cli.md").read_text().split("```toml")[1].split("```")[0]]
        for doc in docs:
            self.assertEqual(toml_lite.loads(doc), tomllib.loads(doc))

    def test_refuses_what_it_does_not_read(self) -> None:
        bad = {
            "d = 2030-01-01": "unsupported value",
            "f = 1.5": "unsupported value",
            "a.b = 1": "dotted keys",
            "[[x]]": "arrays of tables",
            'm = """x"""': "multi-line",
            's = "open': "unterminated",
            "k = 1\nk = 2": "set twice",
            "[t]\n[t]": "appears twice",
            "k = 1 2": "unexpected text",
            "t = { a = 1,\n b = 2 }": "one line only",
            "a = [1 2]": "expected , or ]",
        }
        for text, why in bad.items():
            with self.subTest(text=text):
                with self.assertRaises(ValueError) as cm:
                    toml_lite.loads(text)
                self.assertIn(why, str(cm.exception))
                self.assertTrue(str(cm.exception).startswith("line "))

    def test_line_numbers(self) -> None:
        with self.assertRaises(ValueError) as cm:
            toml_lite.loads("a = 1\n\n# c\nb = 1.5\n")
        self.assertTrue(str(cm.exception).startswith("line 4:"))


class Load(Base):
    def problems(self, text: str):
        self.write(text)
        return "\n".join(self.load().problems)

    def test_a_good_file(self) -> None:
        (self.home / "initiatives" / "shop" / "agents").mkdir()
        (self.home / "initiatives" / "shop" / "agents" / "a.md").write_text("x")
        self.write("""\
            folder = "FOLDER"
            launcher = "sh -c true"
            env = { X = "1" }
            [parts]
            services = { run = "up.sh", up = "true", stop = "down.sh", wait = 5 }
            worker = "npm run worker"
            agent = { needs = ["services"], prompt = "agents/a.md", env = { Y = "2" }, mcp = ["plane"] }
            [profiles]
            default = ["agent"]
            [mcp.plane]
            command = "plane-mcp"
            """)
        ini = self.load()
        self.assertEqual(ini.problems, [])
        self.assertEqual(ini.folder, self.folder)
        self.assertEqual(ini.space, "shop")
        agent = ini.parts["agent"]
        self.assertEqual(agent.kind, "agent")
        self.assertEqual(agent.env, {"X": "1", "Y": "2"})
        self.assertEqual(agent.first_message(), f"Read {ini.notes / 'agents' / 'a.md'} and follow it.")
        self.assertFalse(ini.parts["services"].in_tab)
        self.assertTrue(ini.parts["worker"].in_tab)
        self.assertEqual(ini.parts["worker"].run, "npm run worker")

    def test_missing_file(self) -> None:
        self.assertIn("cos new shop", "\n".join(self.load().problems))

    def test_mistakes(self) -> None:
        cases = {
            'colour = "x"\n[parts]\na = "x"': "colour: unknown key",
            '[parts]\na = { run = "x", launcher = "sh" }': "an agent part's key",
            '[parts]\na = { launcher = "sh", up = "x" }': "a command part's",
            '[parts]\na = { run = "x", bogus = 1 }': "unknown key",
            "[parts]\na = {}": "no launcher",
            '[parts]\na = { launcher = "no-such-launcher-xyz" }': "not on PATH",
            '[parts]\na = { launcher = "sh", prompt = "p.md", task = "t" }': "both set",
            '[parts]\na = { launcher = "sh", prompt = "nope.md" }': "no file",
            '[parts]\na = { launcher = "sh", mcp = ["ghost"] }': "unknown server 'ghost'",
            '[parts]\na = "x"\n[profiles]\na = ["a"]': "a word must mean one thing",
            '[parts]\na = "x"\n[profiles]\ndefault = ["b"]': "no part 'b'",
            '[parts]\na = { run = "x", needs = ["z"] }': "no part 'z'",
            '[parts]\na = { run = "x", needs = ["b"] }\nb = { run = "y", needs = ["a"] }': "a cycle",
            '[parts]\nmanager = { launcher = "sh" }': "kind = \"initiative\"",
            '[parts]\nmanager = "x"': "an agent part, without run",
            '[parts]\na = "x"\nb = { launcher = "sh", tab = "a" }': "tab 'a' is parts.a's too",
            '[parts]\na = { run = "x", stop = "y" }': "stop needs an up check",
            '[parts]\na = { run = "x", up = "y", tab = "t" }': "runs no tab of its own",
            '[parts]\na = { run = "x", up = "y", wait = 0 }': "positive number",
            'folder = "/no/such/folder"\n[parts]\na = "x"': "is not a folder",
            'repos = ["/no/such/repo"]\n[parts]\na = "x"': "repos: /no/such/repo is not a folder",
            'repos = "FOLDER"\n[parts]\na = "x"': "repos must be a list",
            "[parts]": "no parts yet",
            "[parts\n": "initiative.toml: line 1",
            '[parts]\na = { run = "x", env = { "1A" = "x" } }': "variable name",
            '[parts]\na = { launcher = "sh", resume = "no" }': "resume must be true or false",
            '[parts]\na = { run = "x", resume = false }': "an agent part's key",
        }
        for text, why in cases.items():
            with self.subTest(text=text):
                self.assertIn(why, self.problems(text))

    def test_repos_are_folders_beside_its_own(self) -> None:
        self.write('repos = ["FOLDER", "../../../shop"]\n[parts]\na = "x"')
        ini = self.load()
        self.assertEqual(ini.problems, [])
        self.assertEqual([p.resolve() for p in ini.repos], [self.folder.resolve()] * 2)

    def test_mcp_from_the_folders_mcp_json(self) -> None:
        (self.folder / ".mcp.json").write_text(json.dumps({"mcpServers": {"db": {"command": "x"}}}))
        self.assertEqual(self.problems('folder = "FOLDER"\n[parts]\na = { launcher = "sh", mcp = ["db"] }'), "")

    def test_manager_with_an_initiative_manager(self) -> None:
        self.manager_toml()
        self.assertEqual(self.problems('[parts]\nmanager = { launcher = "sh" }'), "")

    def test_resume_says_whether_the_launcher_takes_it(self) -> None:
        self.write('[parts]\na = { launcher = "sh" }\nb = { launcher = "sh", resume = false }')
        ini = self.load()
        self.assertEqual((ini.problems, ini.parts["a"].resume, ini.parts["b"].resume), ([], True, False))

    def test_words(self) -> None:
        self.write("""\
            [parts]
            s = { run = "x", up = "true" }
            w = "y"
            a = { launcher = "sh", needs = ["s"] }
            b = { launcher = "sh", needs = ["a"], tab = "bb" }
            [profiles]
            default = ["a", "w"]
            full = ["w", "b"]
            """)
        ini = self.load()
        self.assertEqual(ini.problems, [])
        self.assertEqual(ini.words([]), ["a", "w"])
        self.assertEqual(ini.words(["full", "w", "s"]), ["w", "b", "s"])
        self.assertEqual(ini.with_needs(ini.words(["b"])), ["s", "a", "b"])
        self.assertEqual(sorted(ini.needers("s")), ["a", "b"])
        with self.assertRaises(ValueError):
            ini.words(["nope"])

    def test_no_default_profile(self) -> None:
        self.write('[parts]\na = "x"')
        with self.assertRaisesRegex(ValueError, "no default profile"):
            self.load().words([])


class StackBase(Base):
    def stack(self, extra: str = "") -> None:
        """services: a flag file; worker: a tab; agent: a tab that needs services."""
        self.write(f"""\
            folder = "FOLDER"
            launcher = "sh -c 'sleep 1' --"
            [parts]
            services = {{ run = "touch up", up = "test -f up", stop = "rm -f up", wait = 5 }}
            worker = "sleep 100"
            agent = {{ needs = ["services"], task = "Hello." }}
            {extra}
            [profiles]
            default = ["worker", "agent"]
            """)


class Run(StackBase):
    def test_run_starts_what_is_missing_once(self) -> None:
        self.stack()
        self.assertEqual(self.cos.run("shop", []), 0)
        self.assertTrue((self.folder / "up").exists())
        self.assertEqual(self.herdr.tabs("shop"), ["worker", "agent"])
        self.assertEqual(self.herdr.calls[0][0], "space.new")
        self.assertEqual(self.herdr.calls[0][1]["tab"], "worker")
        self.assertFalse(self.herdr.calls[0][1]["focus"])
        self.assertEqual(self.herdr.calls[1][0], "tab.new")
        self.assertEqual(self.herdr.calls[1][1]["task"], "Hello.")
        self.assertEqual(self.herdr.tab_argv("shop", "worker"), ["sh", "-c", "sleep 100"])
        self.assertEqual(self.herdr.tab_argv("shop", "agent"), ["sh", "-c", "sleep 1", "--"])
        calls = len(self.herdr.calls)
        self.out.truncate(0)
        self.assertEqual(self.cos.run("shop", []), 0)
        self.assertEqual(len(self.herdr.calls), calls)
        self.assertEqual(self.output().count("already running"), 3)

    def test_needs_start_first_and_a_failure_skips_what_needs_it(self) -> None:
        self.stack()
        self.write((self.home / "initiatives/shop/initiative.toml").read_text().replace(
            'run = "touch up"', 'run = "exit 3"'))
        self.assertEqual(self.cos.run("shop", ["agent"]), 1)
        self.assertIn("exited 3", self.output())
        self.assertIn("agent: skipped, it needs services", self.output())
        self.assertEqual(self.herdr.calls, [])

    def test_up_that_never_passes(self) -> None:
        self.stack()
        self.write((self.home / "initiatives/shop/initiative.toml").read_text().replace(
            'run = "touch up"', 'run = "true"'))
        self.assertEqual(self.cos.run("shop", ["services"]), 1)
        self.assertIn("not up 5 s after it started", self.output())

    def test_env_mcp_and_the_manager_first(self) -> None:
        self.manager_toml()
        self.write("""\
            folder = "FOLDER"
            launcher = "sh"
            env = { A = "1" }
            [parts]
            worker = "sleep 100"
            manager = { mcp = ["plane"], env = { B = "2" } }
            [mcp.plane]
            command = "plane-mcp"
            args = ["--x"]
            """)
        self.herdr.add_space("shop", "term")
        self.herdr.screens["t3"] = "WARNING: Loading development channels"     # the manager tab's
        self.assertEqual(self.cos.run("shop", ["worker", "manager"]), 0)
        self.assertEqual(self.herdr.tabs("shop"), ["manager", "term", "worker"])
        argv = self.herdr.tab_argv("shop", "manager")
        self.assertEqual(argv[:4], ["env", "A=1", "B=2", "sh"])
        # `--opt=value`: each option takes a list, and Herdr appends the first message to argv
        self.assertTrue(argv[4].startswith("--mcp-config="))
        self.assertEqual(json.loads(argv[4].split("=", 1)[1]),
                         {"mcpServers": {"plane": {"command": "plane-mcp", "args": ["--x"]}}})
        hub_config = json.loads(argv[5].split("=", 1)[1])["mcpServers"]["cos"]
        self.assertEqual(hub_config["args"][1:], ["--home", str(self.home / "initiatives" / "shop"), "--channel"])
        self.assertEqual(argv[6], "--dangerously-load-development-channels=server:cos")
        self.assertEqual(self.herdr.keyed, [("t3", ("enter",))])           # the warning passed
        self.assertNotIn("--dangerously", " ".join(self.herdr.tab_argv("shop", "worker")))

    def test_a_manager_start_asks_the_space_view_for_its_chat(self) -> None:
        """A restart makes the agent's tab anew: the space view, the one place that opens and pairs a
        manager's chat tab, is asked to look now (views/chats.py); cos opens no chat itself."""
        self.manager_toml()
        self.write("""\
            folder = "FOLDER"
            launcher = "sh"
            [parts]
            manager = {}
            """)
        self.herdr.add_space("shop", "term")
        self.assertEqual(self.cos.run("shop", ["manager"]), 0)
        commands = [c for c, _ in self.herdr.calls]
        self.assertIn(("space-view.sync", {}), self.herdr.calls)
        self.assertFalse(any(c == "tab.new" and a.get("mod") == "chat" for c, a in self.herdr.calls))
        self.assertLess(commands.index("tab.move"), commands.index("space-view.sync"))
        self.herdr.do = mock.Mock(side_effect=HerdrError("no window"))  # a window that isn't up: no failure
        self.cos.ask_chats()

    def test_the_manager_part_gets_its_home_when_the_launcher_lacks_it(self) -> None:
        self.manager_toml()
        notes = self.home / "initiatives" / "shop"
        (notes / ".claude").mkdir()
        (notes / ".claude" / "settings.json").write_text('{"agent": "initiative-manager"}')
        self.write('folder = "FOLDER"\nlauncher = "sh"\n[parts]\nmanager = {}\n')
        argv = self.cos.argv(self.load(), self.load().parts["manager"])
        self.assertEqual(argv[:3], ["sh", f"--add-dir={notes}", f"--settings={notes}/.claude/settings.json"])
        self.assertTrue(argv[3].startswith("--mcp-config="))                # then the hub
        self.assertEqual(argv[-1], "--dangerously-load-development-channels=server:cos")

    def test_a_launcher_that_spells_them_out_is_not_given_them_twice(self) -> None:
        self.manager_toml()
        notes = self.home / "initiatives" / "shop"
        (notes / ".claude").mkdir()
        (notes / ".claude" / "settings.json").write_text('{"agent": "initiative-manager"}')
        self.write(f'folder = "FOLDER"\n[parts]\nmanager = {{ launcher = "sh --add-dir {notes} '
                   f'--settings={notes}/.claude/settings.json" }}\n')
        argv = self.cos.argv(self.load(), self.load().parts["manager"])
        self.assertEqual(argv[:5], ["sh", "--add-dir", str(notes), f"--settings={notes}/.claude/settings.json",
                                    argv[4]])
        self.assertEqual(sum(a.startswith("--add-dir") for a in argv), 1)
        self.assertEqual(sum(a.startswith("--settings") for a in argv), 1)

    def test_no_home_settings_no_home_arguments(self) -> None:
        self.manager_toml()
        self.write('folder = "FOLDER"\nlauncher = "sh"\n[parts]\nmanager = {}\nagent = {}\n')
        ini = self.load()
        self.assertFalse(any(a.startswith(("--add-dir", "--settings")) for a in self.cos.argv(ini, ini.parts["manager"])))
        (ini.notes / ".claude").mkdir()
        (ini.notes / ".claude" / "settings.json").write_text("{}")
        self.assertEqual(self.cos.argv(ini, ini.parts["agent"]), ["sh"])      # only the manager part

    def test_the_trust_prompt_is_left_to_the_owner(self) -> None:
        self.manager_toml()
        self.write('launcher = "sh"\n[parts]\nmanager = {}\n')
        self.herdr.screens["t1"] = "Quick safety check: Is this a project you created or one you trust?"
        self.assertEqual(self.cos.run("shop", ["manager"]), 0)
        self.assertEqual(self.herdr.keyed, [])
        self.assertIn("asks whether to trust", self.output())

    def test_a_dead_tab_is_replaced(self) -> None:
        self.stack()
        self.herdr.add_space("shop", "worker", "other")
        old = self.herdr.spaces[0]["tabs"][0]["id"]
        self.herdr.dead.add(old)
        self.assertEqual(self.cos.run("shop", ["worker"]), 0)
        self.assertIn(("tab.close", {"id": old, "confirmed": True}), self.herdr.calls)
        self.assertEqual(self.herdr.tabs("shop"), ["other", "worker"])

    def test_a_tab_whose_program_never_runs(self) -> None:
        self.stack()
        self.herdr.add_space("shop", "other")
        self.herdr.never.add("worker")
        self.assertEqual(self.cos.run("shop", ["worker"]), 1)
        self.assertIn("its program isn't running", self.output())

    def space_by(self, builds: bool = True) -> None:
        """services builds the space itself, as a stack CLI does (here: the stand-in adds it)."""
        self.write("""\
            folder = "FOLDER"
            launcher = "sh"
            space_by = "services"
            [parts]
            services = { run = "touch up", up = "test -f up", wait = 5 }
            agent = { task = "Hello." }
            """)
        real = self.cos.start_command

        def stack_cli(name, part):
            ok = real(name, part)
            if builds:
                self.herdr.add_space("shop", "agents")
            return ok

        self.cos.start_command = stack_cli

    def test_space_by_builds_the_space_and_cos_joins_it(self) -> None:
        self.space_by()
        self.assertEqual(self.cos.run("shop", ["agent"]), 0)
        self.assertTrue((self.folder / "up").exists())
        self.assertEqual([s["name"] for s in self.herdr.spaces], ["shop"])     # one space, the CLI's
        self.assertNotIn("space.new", [c for c, _ in self.herdr.calls])
        self.assertEqual(self.herdr.tabs("shop"), ["agents", "agent"])
        self.assertIn("no space shop yet; services builds it", self.output())

    def test_the_manager_tab_stays_first_when_the_clis_tabs_join_late(self) -> None:
        self.manager_toml()
        self.space_by()
        self.write((self.home / "initiatives/shop/initiative.toml").read_text().replace(
            'agent = { task = "Hello." }', 'manager = {}'))
        real, late = self.herdr.do, ["stack", "term"]

        def do(command, args):        # the CLI's tabs join the space after cos's moves, in front
            out = real(command, args)
            if command == "tab.move" and late:
                self.herdr.spaces[0]["tabs"].insert(0, self.herdr._tab(late.pop(0)))
            return out

        self.herdr.do = do
        self.assertEqual(self.cos.run("shop", ["manager"]), 0)
        self.assertEqual(self.herdr.tabs("shop")[0], "manager")
        self.assertEqual(sorted(self.herdr.tabs("shop")), ["agents", "manager", "stack", "term"])
        self.assertEqual([c for c, _ in self.herdr.calls].count("tab.move"), 3)

    def test_a_manager_tab_that_wont_stay_first_is_left_to_the_owner(self) -> None:
        self.manager_toml()
        self.write('launcher = "sh"\n[parts]\nmanager = {}\n')
        self.herdr.add_space("shop", "stack")
        self.herdr.do = lambda command, args: {"ok": True} if command == "tab.move" else \
            FakeHerdr.do(self.herdr, command, args)
        self.assertEqual(self.cos.run("shop", ["manager"]), 0)
        self.assertEqual(self.herdr.tabs("shop"), ["stack", "manager"])
        self.assertIn("could not keep its tab first", self.output())

    def test_space_by_already_running_is_not_started_again(self) -> None:
        self.space_by()
        (self.folder / "up").touch()
        self.herdr.add_space("shop", "agents")
        self.cos.start_command = lambda name, part: self.fail("services runs already")
        self.assertEqual(self.cos.run("shop", ["agent"]), 0)
        self.assertEqual(self.herdr.tabs("shop"), ["agents", "agent"])

    def test_space_by_that_builds_no_space_is_never_replaced_by_one_of_cos(self) -> None:
        self.space_by(builds=False)
        self.assertEqual(self.cos.run("shop", ["agent"]), 1)
        self.assertEqual(self.herdr.spaces, [])
        self.assertIn("services runs, but there is no space shop", self.output())

    def test_a_space_the_cli_built_under_another_name_gets_no_twin(self) -> None:
        self.stack()
        real = self.cos.start_command

        def stack_cli(name, part):                    # builds "shop-local", and no space_by says so
            ok = real(name, part)
            self.herdr.add_space("shop-local", "agents", folder=str(self.folder))
            return ok

        self.cos.start_command = stack_cli
        self.assertEqual(self.cos.run("shop", ["agent"]), 1)
        self.assertEqual([s["name"] for s in self.herdr.spaces], ["shop-local"])
        self.assertNotIn("space.new", [c for c, _ in self.herdr.calls])
        self.assertIn('set space = "shop-local" and space_by = "services"', self.output())

    def test_a_twin_nobody_named_is_to_be_named_not_configured(self) -> None:
        self.stack()
        self.herdr.add_space("shop-core", "term", folder=str(self.folder))
        self.herdr.unnamed.add("sp-shop-core")
        self.assertEqual(self.cos.run("shop", ["worker"]), 1)
        self.assertEqual(self.herdr.calls, [])
        self.assertIn("""herdr-app do space.rename '{"id": "sp-shop-core", "name": "shop"}'""", self.output())
        self.assertNotIn("initiative.toml", self.output())

    def test_a_space_the_stack_left_unnamed_is_found_by_its_id_and_named(self) -> None:
        self.stack()
        self.herdr.add_space("shop", "services", folder=str(self.folder))
        self.herdr.spaces[0]["id"] = "shop"                        # a stack CLI's id for it
        self.herdr.unnamed.add("shop")
        self.herdr.cwd[self.herdr.spaces[0]["tabs"][0]["terminals"][0]["terminal"]] = "/srv/shop-core"
        self.assertEqual(self.herdr.snapshot().spaces[0]["name"], "shop-core")
        self.assertEqual(self.cos.run("shop", ["worker"]), 0)
        self.assertEqual([(s["id"], s["name"]) for s in self.herdr.spaces], [("shop", "shop")])
        self.assertEqual(self.herdr.tabs("shop"), ["services", "worker"])

    def test_a_space_its_owner_renamed_keeps_that_name(self) -> None:
        self.stack()
        self.herdr.add_space("The shop", "services", folder=str(self.folder))
        self.herdr.spaces[0]["id"] = "shop"
        self.assertEqual(self.cos.run("shop", ["worker"]), 0)
        self.assertEqual(self.herdr.tabs("The shop"), ["services", "worker"])
        self.assertNotIn("space.rename", [c for c, _ in self.herdr.calls])

    def test_a_space_on_another_folder_is_no_twin(self) -> None:
        self.stack()
        self.herdr.add_space("blog", "term", folder=str(self.home))
        self.assertEqual(self.cos.run("shop", ["worker"]), 0)
        self.assertEqual(sorted(s["name"] for s in self.herdr.spaces), ["blog", "shop"])

    def test_light_starts_only_the_parts_named(self) -> None:
        self.stack()
        self.assertEqual(self.cos.run("shop", ["agent"], light=True), 0)
        self.assertFalse((self.folder / "up").exists())               # its needs: not started
        self.assertEqual(self.herdr.tabs("shop"), ["agent"])

    def light_manager(self) -> None:
        """space_by builds shop's space; the manager needs services."""
        self.manager_toml()
        self.space_by()
        self.write((self.home / "initiatives/shop/initiative.toml").read_text().replace(
            'agent = { task = "Hello." }', 'manager = { needs = ["services"] }\nworker = "sleep 100"'))

    def test_light_builds_a_missing_space_with_space_by_then_only_the_manager(self) -> None:
        self.light_manager()
        self.assertEqual(self.cos.run("shop", ["manager"], light=True), 0)
        self.assertTrue((self.folder / "up").exists())               # the stack built the space
        self.assertEqual(self.herdr.tabs("shop"), ["manager", "agents"])
        self.assertNotIn("space.new", [c for c, _ in self.herdr.calls])

    def test_light_in_an_open_space_adds_only_the_manager_first(self) -> None:
        self.light_manager()
        self.herdr.add_space("shop", "agents")
        self.cos.start_command = lambda name, part: self.fail("a light start in an open space starts no services")
        self.assertEqual(self.cos.run("shop", ["manager"], light=True), 0)
        self.assertFalse((self.folder / "up").exists())
        self.assertEqual(self.herdr.tabs("shop"), ["manager", "agents"])

    def test_light_on_the_command_line(self) -> None:
        with mock.patch.object(cos.Cos, "run", return_value=0) as run, \
                mock.patch.dict(os.environ, {"MANAGER_HOME": str(self.home)}):
            self.assertEqual(cos.main(["run", "shop", "manager", "--light"]), 0)
        run.assert_called_once_with("shop", ["manager"], light=True)

    def test_space_by_must_name_a_command_part_with_up(self) -> None:
        for value, problem in (("nope", "space_by: no part 'nope'"),
                               ("agent", "space_by: parts.agent must be a command part")):
            self.write(f"""\
                folder = "FOLDER"
                launcher = "sh"
                space_by = "{value}"
                [parts]
                agent = {{ task = "Hello." }}
                """)
            self.assertTrue(any(p.startswith(problem) for p in self.load().problems), self.load().problems)

    def test_refuses_a_file_with_problems(self) -> None:
        self.write('[parts]\na = { run = "x", bogus = 1 }')
        self.assertEqual(self.cos.run("shop", ["a"]), 1)
        self.assertIn("nothing done", self.output())
        self.assertEqual(self.cos.stop("shop", ["a"]), 1)

    def test_unknown_word(self) -> None:
        self.stack()
        self.assertEqual(self.cos.run("shop", ["nope"]), 1)
        self.assertIn("no part or profile 'nope'", self.output())


class Stop(StackBase):
    def test_stop_reverses_and_touches_only_its_parts(self) -> None:
        self.stack()
        self.cos.run("shop", ["services", "worker", "agent"])
        self.herdr.spaces[0]["tabs"].append(self.herdr._tab("someone-elses"))
        self.out.truncate(0)
        self.assertEqual(self.cos.stop("shop", ["services", "worker", "agent"]), 0)
        self.assertEqual(self.herdr.tabs("shop"), ["someone-elses"])
        self.assertFalse((self.folder / "up").exists())
        out = self.output()
        self.assertLess(out.index("agent: stopped"), out.index("worker: stopped"))
        self.assertLess(out.index("worker: stopped"), out.index("services: stopped"))

    def test_stop_default_and_a_note_on_what_still_needs_it(self) -> None:
        self.stack()
        self.cos.run("shop", [])
        self.assertEqual(self.cos.stop("shop", ["services"]), 0)
        self.assertIn("note: agent need(s) it", self.output())
        self.assertEqual(self.cos.stop("shop", []), 0)
        self.assertEqual(self.herdr.tabs("shop"), [])

    def test_a_working_agent_needs_force(self) -> None:
        self.stack()
        self.cos.run("shop", [])
        self.herdr.working.add("agent")
        self.assertEqual(self.cos.stop("shop", ["agent"]), 1)
        self.assertIn("left it (--force closes it)", self.output())
        self.assertIn("agent", self.herdr.tabs("shop"))
        self.assertEqual(self.cos.stop("shop", ["agent"], force=True), 0)
        self.assertNotIn("agent", self.herdr.tabs("shop"))

    def test_not_running_is_fine(self) -> None:
        self.stack()
        self.assertEqual(self.cos.stop("shop", ["services", "worker"]), 0)
        self.assertEqual(self.output().count("not running"), 2)

    def stack_space(self) -> None:
        """shop's stack builds its space and leaves its own tab there, a shell once it stops."""
        self.manager_toml()
        self.write("""\
            folder = "FOLDER"
            launcher = "sh"
            space_by = "services"
            [parts]
            services = { run = "touch up", up = "test -f up", stop = "rm up" }
            manager = { needs = ["services"] }
            [profiles]
            default = ["services", "manager"]
            """)
        (self.folder / "up").touch()
        self.herdr.add_space("shop", "services", "chat")          # a shell, and a tab left empty
        self.herdr.spaces[0]["tabs"][1]["terminals"] = []
        self.herdr.spaces[0]["tabs"].insert(0, self.herdr._tab("manager", ["claude"]))

    def test_stop_closes_a_stack_built_space_left_with_shells(self) -> None:
        self.stack_space()
        self.assertEqual(self.cos.stop("shop", []), 0)
        self.assertEqual(self.herdr.spaces, [])
        self.assertIn(("space.close", {"id": "sp-shop", "confirmed": True}), self.herdr.calls)
        self.assertIn("every part stopped; closed space shop (only shells were left)", self.output())

    def test_stop_leaves_a_stack_built_space_with_an_agent_in_it(self) -> None:
        self.stack_space()
        self.herdr.spaces[0]["tabs"].append(self.herdr._tab("shop-33", ["claude"]))     # a worker
        self.assertEqual(self.cos.stop("shop", []), 0)
        self.assertEqual(self.herdr.tabs("shop"), ["services", "chat", "shop-33"])
        self.assertNotIn("space.close", [c for c, _ in self.herdr.calls])
        self.assertIn("left space shop open: an agent runs in tab shop-33", self.output())

    def test_stop_leaves_a_stack_built_space_with_a_shell_running_something(self) -> None:
        self.stack_space()
        shell = self.herdr.spaces[0]["tabs"][1]["terminals"][0]["terminal"]     # the services tab
        self.herdr.running[shell] = "npm"                                         # a dev server, by hand
        self.assertEqual(self.cos.stop("shop", []), 0)
        self.assertEqual(self.herdr.tabs("shop"), ["services", "chat"])
        self.assertNotIn("space.close", [c for c, _ in self.herdr.calls])
        self.assertIn(f"left space shop open: npm runs in tab services ({shell})", self.output())

    def test_stop_leaves_the_space_while_a_part_still_runs(self) -> None:
        self.stack_space()
        self.assertEqual(self.cos.stop("shop", ["manager"]), 0)                # the stack runs on
        self.assertEqual(self.herdr.tabs("shop"), ["services", "chat"])
        self.assertNotIn("space.close", [c for c, _ in self.herdr.calls])

    def test_a_sweep_keeps_the_tab_of_a_stack_that_still_runs(self) -> None:
        self.stack_space()
        run = winddown.Run(winddown.Options(now=True, close_space=True), False, lambda: None, lambda: 0.0)
        self.assertEqual(winddown.stop(self.cos, "shop", ["manager"], run), 0)
        self.assertIn("services", self.herdr.tabs("shop"))
        self.assertNotIn("manager", self.herdr.tabs("shop"))

    def test_stop_never_closes_a_space_cos_made(self) -> None:
        self.stack()
        self.cos.run("shop", ["worker"])
        self.herdr.spaces[0]["tabs"].append(self.herdr._tab("term"))          # the owner's shell
        self.assertEqual(self.cos.stop("shop", ["worker"]), 0)
        self.assertEqual(self.herdr.tabs("shop"), ["term"])

    def test_a_command_part_without_stop(self) -> None:
        self.write('folder = "FOLDER"\n[parts]\ns = { run = "true", up = "true" }')
        self.assertEqual(self.cos.stop("shop", ["s"]), 1)
        self.assertIn("no stop command", self.output())


class StatusCheckNew(StackBase):
    def test_status_one_and_all(self) -> None:
        self.stack()
        self.cos.run("shop", ["services", "worker"])
        self.herdr.spaces[0]["tabs"].append(self.herdr._tab("aside"))
        self.write('[parts]\na = { run = "x", bogus = 1 }', name="broken")
        self.out.truncate(0)
        self.out.seek(0)
        self.assertEqual(self.cos.status("shop"), 0)
        out = self.output()
        self.assertRegex(out, r"services\s+running")
        self.assertRegex(out, r"worker\s+running\s+command, tab worker")
        self.assertRegex(out, r"agent\s+stopped\s+agent, no tab agent")
        self.assertIn("  space shop · not on screen\n    tab worker\n"
                      "      t1 claude-code · agent · idle · part worker\n"
                      "    tab aside\n      t2 shell ? · at prompt\n", out)
        self.out.truncate(0)
        self.out.seek(0)
        self.assertEqual(self.cos.status(None), 0)
        self.assertIn("broken  1 problem(s)", self.output())
        self.assertIn("shop    2/3 running (services, worker) · space open (2 tabs)", self.output())

    def test_status_says_when_feedback_waits_and_doctor_is_silent(self) -> None:
        self.stack()
        history = feedback.History(self.home, time.time)
        history.capture({"id": "w1"}, "The review tab was idle.", related=[], references=[])
        self.out.truncate(0)
        self.out.seek(0)
        self.assertEqual(self.cos.status(None), 0)
        self.assertIn("doctor: 1 feedback report(s) wait and Doctor is silent: ", self.output())

    def test_status_shows_a_stacks_own_tab_as_its_part(self) -> None:
        self.manager_toml()
        self.write("""\
            folder = "FOLDER"
            launcher = "sh"
            space_by = "services"
            [parts]
            services = { run = "touch up", up = "test -f up" }
            manager = {}
            """)
        (self.folder / "up").touch()
        self.herdr.add_space("shop", "services", "aside")
        self.assertEqual(self.cos.status("shop"), 0)
        out = self.output()
        self.assertRegex(out, r"services\s+running\s+command, its up check, its tab services")
        self.assertIn("    tab services\n      t1 shell ? · at prompt · part services\n    tab aside\n", out)

    def test_check(self) -> None:
        self.stack()
        self.assertEqual(self.cos.check("shop"), 0)
        self.assertIn("shop: ok · parts: services, worker, agent · default: worker agent", self.output())
        self.write('[parts]\na = { run = "x", bogus = 1 }', name="broken")
        self.assertEqual(self.cos.check(None), 1)
        self.assertIn("broken: 1 problem(s)", self.output())

    def test_views_says_each_view_and_builds_only_when_asked(self) -> None:
        self.stack()
        herdr = self.home / "herdr"
        (herdr / "layouts").mkdir(parents=True)
        layout = herdr / "layouts" / "attention.json"
        main = {"id": "main", "type": "block", "content": {"tab": "active"}}
        layout.write_text(json.dumps({"id": "root", "type": "row", "children": [main]}), encoding="utf-8")
        (self.home / "manager.toml").write_text("[chat]\nenabled = true\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {"HERDR_APP_HOME": str(herdr)}):
            self.assertEqual(self.cos.show_views(), 0)
            self.assertIn("views: ok · ", self.output())
            self.assertNotIn("space-view", layout.read_text(encoding="utf-8"))  # a look writes nothing
            self.assertEqual(self.herdr.calls, [])
            self.assertEqual(self.cos.show_views(build=True), 0)
            self.assertEqual(self.herdr.calls, [("space-view.sync", {})])     # the chats: bin/manager, an install
            self.assertIn("space-view-area", layout.read_text(encoding="utf-8"))
            self.assertTrue((herdr / "cos-views.json").is_file())
            self.assertEqual(self.cos.show_views(build=True), 0)
            self.assertIn("views: the layout is up to date", self.output())
            layout.unlink()
            self.assertEqual(self.cos.show_views(build=True), 1)
            self.assertIn("attention.py install-layout", self.output())

    def test_views_chats_is_a_dry_run_until_fix(self) -> None:
        self.manager_toml()
        self.write("""\
            folder = "FOLDER"
            launcher = "sh"
            [parts]
            manager = {}
            """)
        herdr = self.home / "herdr"
        herdr.mkdir()
        (self.home / "manager.toml").write_text("[chat]\nenabled = true\n", encoding="utf-8")
        self.herdr.add_space("shop", "manager", "chat", "chat 2")
        tabs = {t["name"]: t["id"] for t in self.herdr.spaces[0]["tabs"]}
        self.herdr.spaces[0]["tabs"][1]["terminals"] = []                    # a chat tab: no terminal
        self.herdr.spaces[0]["tabs"][2]["terminals"] = []
        chat = {"mod": "chat", "props": {"thread": "shop", "nativeManager": True}}
        self.herdr.mods = {tabs["chat"]: [chat], tabs["chat 2"]: [chat]}
        self.herdr.panes_by_tab = lambda: {t["id"]: self.herdr.panes(t["id"]) for t in self.herdr.spaces[0]["tabs"]}
        with mock.patch.dict(os.environ, {"HERDR_APP_HOME": str(herdr)}):
            self.assertEqual(self.cos.show_chats(), 1)
            out = self.output()
            self.assertIn(f"shop: 2 chats: keeps tab 'chat' (pane p{tabs['chat']}-0); closes tab 'chat 2'", out)
            self.assertIn("a dry run; --fix does it", out)
            self.assertEqual(self.herdr.calls, [])                              # nothing changed
            self.assertEqual(self.cos.show_chats(fix=True), 0)
        self.assertEqual(self.herdr.calls, [("tab.close", {"id": tabs["chat 2"], "confirmed": True})])
        self.assertEqual(self.herdr.tabs("shop"), ["manager", "chat"])

    def test_views_on_the_command_line(self) -> None:
        with mock.patch.object(cos.Cos, "show_views", return_value=0) as shown, \
                mock.patch.dict(os.environ, {"MANAGER_HOME": str(self.home)}):
            self.assertEqual(cos.main(["views", "--build"]), 0)
        shown.assert_called_once_with(build=True, chats=False, fix=False)
        with mock.patch.object(cos.Cos, "show_chats", return_value=0) as chats, \
                mock.patch.dict(os.environ, {"MANAGER_HOME": str(self.home)}):
            self.assertEqual(cos.main(["views", "--chats", "--fix"]), 0)
        chats.assert_called_once_with(fix=True)

    def test_new(self) -> None:
        self.assertEqual(self.cos.new("acme", str(self.folder)), 0)
        notes = self.home / "initiatives" / "acme"
        self.assertEqual(sorted(p.name for p in notes.iterdir()),
                         ["charter.md", "initiative.toml", "playbook.md", "state.md"])
        self.assertTrue((notes / "charter.md").read_text().startswith("# Acme\n"))
        self.assertIn(f"`{self.folder}`", (notes / "charter.md").read_text())
        self.assertIn(("space.new", {"name": "acme", "folder": str(self.folder), "tab": "term", "focus": False}),
                      self.herdr.calls)
        ini = initiative.load(self.home, "acme")
        self.assertEqual(ini.folder, self.folder)
        self.assertEqual(ini.problems, ["no parts yet: add one under [parts]"])
        self.assertEqual(self.cos.new("acme", None), 1)
        self.assertIn("is there already", self.output())

    def test_new_keeps_an_existing_charter(self) -> None:
        notes = self.home / "initiatives" / "shop"
        (notes / "charter.md").write_text("mine")
        self.herdr.add_space("shop", "term")
        self.assertEqual(self.cos.new("shop", None), 0)
        self.assertEqual((notes / "charter.md").read_text(), "mine")
        self.assertIn("kept as they were: charter.md", self.output())
        self.assertEqual([c for c in self.herdr.calls if c[0] == "space.new"], [])
        self.assertEqual(self.cos.new("../x", None), 1)


class StartBuildsViews(StackBase):
    """A manager's start puts every view in Herdr's views layout (docs/design/views.md)."""

    def setUp(self) -> None:
        super().setUp()
        self.herdr_home = self.home / "herdr"
        (self.herdr_home / "layouts").mkdir(parents=True)
        self.layout = self.herdr_home / "layouts" / "attention.json"
        env = mock.patch.dict(os.environ, {"HERDR_APP_HOME": str(self.herdr_home)})
        env.start()
        self.addCleanup(env.stop)
        self.manager_toml()
        (self.home / "manager.toml").write_text("[chat]\nenabled = true\n", encoding="utf-8")
        self.write("""\
            folder = "FOLDER"
            launcher = "sh -c 'sleep 1' --"
            [parts]
            manager = { task = "Hello." }
            """)

    def test_a_manager_start_builds_the_views_once_its_tab_runs(self) -> None:
        main = {"id": "main", "type": "block", "content": {"tab": "active"}}
        self.layout.write_text(json.dumps({"id": "root", "type": "row", "children": [main]}), encoding="utf-8")
        self.assertEqual(self.cos.run("shop", ["manager"]), 0)
        self.assertIn("space-view-area", self.layout.read_text(encoding="utf-8"))
        out = self.output()
        self.assertIn("shop manager: views: the views of ", out)
        self.assertLess(out.index("shop manager: running"), out.index("shop manager: views:"))
        self.assertNotIn("chat", self.herdr.tabs("shop"))  # no chat tab is docked any more

    def test_a_manager_that_never_runs_builds_nothing_and_says_so(self) -> None:
        self.herdr.add_space("shop", "other")
        self.herdr.never.add("manager")
        self.assertEqual(self.cos.run("shop", ["manager"]), 1)
        self.assertIn("the views were not built (cos views --build once it runs)", self.output())
        self.assertFalse((self.herdr_home / "cos-views.json").exists())

    def test_without_the_views_layout_the_start_says_so_and_the_agent_runs(self) -> None:
        self.assertEqual(self.cos.run("shop", ["manager"]), 0)
        self.assertIn("attention.py install-layout", self.output())
        self.assertEqual(self.herdr.tabs("shop"), ["manager"])


class Restart(StackBase):
    """shop's initiative manager runs in tab `manager` (its hub registered session s-1), beside a term."""

    def setUp(self) -> None:
        super().setUp()
        self.manager_toml()
        self.write('folder = "FOLDER"\nlauncher = "sh"\n[parts]\nmanager = { task = "Start." }\n')
        self.herdr.add_space("shop", "term")
        self.assertEqual(self.cos.run("shop", ["manager"]), 0)
        self.im = self.live("shop", "manager")
        self.herdr.labels[self.im] = {"cos": "1", "cos.session": "s-1"}
        self.spawned = []
        self.cos.spawn = lambda cmd, env, log: self.spawned.append((cmd, env, log))
        self.proc = Path(self.tmp.name) / "proc"           # never the machine's own processes
        self.proc.mkdir()
        self.cos.proc = self.proc
        self.hub_dir = Path(self.tmp.name) / "hub"         # never the machine's own hub
        self.cos.place = self.cos.place._replace(hub_dir=self.hub_dir)
        self.herdr.calls.clear()
        self.out.truncate(0)

    def process(self, pid: int, cmdline: list, env: dict) -> None:
        """A process in the fake /proc, as Linux shows it: NUL-separated cmdline and environ."""
        folder = self.proc / str(pid)
        folder.mkdir()
        (folder / "cmdline").write_bytes(b"\0".join(a.encode() for a in cmdline) + b"\0")
        (folder / "environ").write_bytes(b"".join(f"{k}={v}".encode() + b"\0" for k, v in env.items()))

    def refuse_resume(self) -> None:
        """The launcher refuses --resume: it prints why and exits, and the tab's shell is left."""
        real = self.herdr.do

        def do(command, args):
            out = real(command, args)
            if command == "tab.new" and any(a.startswith("--resume") for a in args["argv"]):
                tab = self.herdr.spaces[0]["tabs"][-1]
                self.herdr.shell.add(tab["id"])
                self.herdr.screens[tab["terminals"][0]["terminal"]] = (
                    "$ launcher --resume=s-1\nlauncher: --resume refused: always a new session\n$ ")
            return out

        self.herdr.do = do

    def signals(self) -> list:
        inbox = self.home / ".signals" / "inbox"
        return [json.loads(f.read_text()) for f in sorted(inbox.glob("*.json"))] if inbox.is_dir() else []

    def live(self, space: str, tab: str) -> str:
        snap = self.herdr.snapshot()
        return snap.live_terminals(snap.tab(space, tab))[0]["terminal"]

    def manager_running(self) -> None:
        """The manager's own space, its tab running Claude Code (a tab with no argv holds a shell)."""
        self.herdr.add_space(cos.hub.MANAGER_SPACE, "manager")
        self.herdr.spaces[-1]["tabs"][0]["argv"] = ["claude"]

    def opened(self) -> dict:
        return [a for c, a in self.herdr.calls if c in ("tab.new", "space.new")][-1]

    def test_it_comes_back_on_its_conversation_first_in_its_space(self) -> None:
        (self.home / "initiatives" / "shop" / ".claude").mkdir()
        (self.home / "initiatives" / "shop" / ".claude" / "settings.json").write_text("{}")
        self.assertEqual(self.cos.restart("shop", ["manager"]), 0)
        self.assertEqual([c for c, _ in self.herdr.calls][:2], ["tab.close", "tab.new"])
        self.assertEqual(self.herdr.tabs("shop"), ["manager", "term"])
        argv = self.herdr.tab_argv("shop", "manager")
        self.assertEqual(argv[-1], "--resume=s-1")
        self.assertTrue(argv[1].startswith("--add-dir="))                # its home and the hub, as cos run
        self.assertTrue(any(a.startswith("--mcp-config=") for a in argv))   # gives them
        self.assertEqual(self.opened()["task"], cos.RESUMED)             # its home has its settings
        self.assertNotEqual(self.live("shop", "manager"), self.im)
        self.assertIn("resuming conversation s-1", self.output())

    def watched(self, label: str = "stack.space") -> list[bool]:
        """What a stack CLI's watcher reads after each Herdr call: does a live terminal have its label?"""
        seen, real = [], self.herdr.do

        def do(command, args):
            out = real(command, args)
            seen.append(any(label in self.herdr.labels_of(t) for t in self.herdr.snapshot().live))
            return out

        self.herdr.do = do
        return seen

    def test_a_stack_clis_label_never_leaves_the_space(self) -> None:
        # A stack CLI finds its space by a label on a terminal, and stops its stack when no live one
        # has it. After a reboot only the manager's may: a restart then took a running stack down.
        self.herdr.label(self.im, {"stack.space": "shop", "stack.tab": "manager", "herdr.tab": "old"})
        seen = self.watched()
        self.assertEqual(self.cos.restart("shop", ["manager"]), 0, self.output())
        self.assertTrue(seen and all(seen), seen)
        self.assertEqual(self.herdr.tabs("shop"), ["manager", "term"])          # the stand-in tab is gone
        new = self.herdr.labels_of(self.live("shop", "manager"))
        self.assertEqual((new.get("stack.space"), new.get("stack.tab")), ("shop", "manager"))
        self.assertFalse({"cos.session", "herdr.tab"} & set(new))               # its own are never copied

    def test_no_stand_in_when_another_tab_has_the_label(self) -> None:
        self.herdr.label(self.im, {"stack.space": "shop", "stack.tab": "manager"})
        self.herdr.label(self.live("shop", "term"), {"stack.space": "shop", "stack.tab": "term"})
        seen = self.watched()
        self.assertEqual(self.cos.restart("shop", ["manager"]), 0, self.output())
        self.assertTrue(all(seen))
        self.assertEqual([a["name"] for c, a in self.herdr.calls if c == "tab.new"], ["manager"])
        self.assertEqual(self.herdr.labels_of(self.live("shop", "manager")).get("stack.tab"), "manager")

    def test_a_restart_that_fails_leaves_the_label_in_the_space(self) -> None:
        self.herdr.label(self.im, {"stack.space": "shop"})
        seen, real = self.watched(), self.herdr.do

        def do(command, args):
            if command == "tab.close":
                self.herdr.never.add("manager")        # what opens in its place never runs
            return real(command, args)

        self.herdr.do = do
        self.assertEqual(self.cos.restart("shop", ["manager"]), 1)
        self.assertTrue(all(seen), seen)
        self.assertIn("tab manager did not come back: tab restarting keeps the space's labels", self.output())

    def test_a_herdr_that_cannot_label_does_not_stop_the_restart(self) -> None:
        self.herdr.label(self.im, {"stack.space": "shop"})
        with mock.patch.object(self.herdr, "label", side_effect=HerdrError("hc label: no")):
            self.assertEqual(self.cos.restart("shop", ["manager"]), 0, self.output())
        self.assertIn("could not hold the labels", self.output())
        self.assertEqual(self.herdr.tabs("shop"), ["manager", "term"])          # no stand-in left behind

    def test_its_open_waits_go_to_its_next_session(self) -> None:
        # notify_when keeps waits per terminal; the reopened tab is a new terminal, so the restart
        # hands the closed one's waits to the manager's next hub (callbacks.hand_over)
        waits = self.hub_dir / "waits"
        callbacks.Waits.kept(waits / self.im).add("agent_idle", "t5", "merge it", now=0, minutes=60)
        self.assertEqual(self.cos.restart("shop", ["manager"]), 0)
        self.assertFalse((waits / self.im).exists())
        handed = callbacks.handoff_path(waits, cos.hub.INITIATIVE_MANAGER, self.home / "initiatives" / "shop")
        self.assertEqual([w.note for w in callbacks.Waits.kept(handed).waits.values()], ["merge it"])
        self.assertIn("shop manager: carried 1 open wait(s) (notify_when) over to the restarted session",
                      self.output())

    def test_the_managers_open_waits_go_to_its_next_session(self) -> None:
        self.manager_running()
        old = self.live(cos.hub.MANAGER_SPACE, "manager")
        callbacks.Waits.kept(self.hub_dir / "waits" / old).add("checks_done", "acme/shop#1", "", now=0, minutes=60)
        self.assertEqual(self.cos.restart(None, [], session="s-9"), 0)
        handed = callbacks.handoff_path(self.hub_dir / "waits", cos.hub.MANAGER, self.home)
        self.assertEqual(list(callbacks.Waits.kept(handed).waits), ["w1"])

    def test_it_is_first_again_when_its_launcher_moved_it_while_starting(self) -> None:
        # a launcher can open or move tabs of its own while Claude Code starts, after start_tab's
        # own check: the manager's tab came back last in its space
        started = self.cos.start_claude

        def launcher_moves_it_last(ini, part, argv, task=None):
            result = started(ini, part, argv, task)
            space = next(s for s in self.herdr.spaces if s["name"] == "shop")
            tab = next(t for t in space["tabs"] if t["name"] == "manager")
            space["tabs"].remove(tab)
            space["tabs"].append(tab)
            return result

        self.cos.start_claude = launcher_moves_it_last
        self.assertEqual(self.cos.restart("shop", ["manager"]), 0)
        self.assertEqual(self.herdr.tabs("shop"), ["manager", "term"])

    def test_a_space_nobody_named_keeps_its_name_when_the_managers_tab_closes(self) -> None:
        # Herdr calls it after its first tab, so closing that one would rename it under the restart
        space = next(s for s in self.herdr.spaces if s["name"] == "shop")
        self.herdr.unnamed.add(space["id"])
        for tab, cwd in zip(space["tabs"], ("/srv/shop", "/srv/shop-core")):
            self.herdr.cwd[tab["terminals"][0]["terminal"]] = cwd
        self.assertEqual(self.cos.restart("shop", ["manager"]), 0, self.output())
        self.assertEqual([c for c, _ in self.herdr.calls][:3], ["space.rename", "tab.close", "tab.new"])
        self.assertEqual(self.herdr.tabs("shop"), ["manager", "term"])
        self.assertEqual(self.herdr.tab_argv("shop", "manager")[-1], "--resume=s-1")

    def test_a_session_whose_home_has_no_settings_is_only_told_to_carry_on(self) -> None:
        # without them it has no MANAGER_HOME, and "arm the watch, journal" would send it looking for
        # a home: the wrong one
        self.assertEqual(self.cos.restart("shop", []), 0)
        self.assertEqual(self.opened()["task"], cos.RESUMED_PLAIN)

    def test_the_watch_its_old_session_left_running_is_ended(self) -> None:
        state = self.home / "initiatives" / "shop" / ".signals"
        state.mkdir()
        fake = Path(self.tmp.name) / "signals.py"          # holds the lock as signals.py --wait does
        fake.write_text(
            "import fcntl, os, sys, time\n"
            "lock = open(sys.argv[1], 'a+'); fcntl.flock(lock, fcntl.LOCK_EX)\n"
            "lock.truncate(0); lock.write(f'{os.getpid()}\\n'); lock.flush()\n"
            "print('held', flush=True); time.sleep(60)\n")
        import subprocess
        old = subprocess.Popen([sys.executable, str(fake), str(state / "watch.lock")], stdout=subprocess.PIPE, text=True)
        self.addCleanup(old.kill)
        self.assertEqual(old.stdout.readline().strip(), "held")
        self.assertEqual(self.cos.restart("shop", []), 0)
        self.assertEqual(old.wait(timeout=10), -15)                      # SIGTERM
        self.assertIn(f"ended the signal watch its old session left running (pid {old.pid})", self.output())

    def test_a_lock_held_by_something_else_is_left_alone(self) -> None:
        state = self.home / "initiatives" / "shop" / ".signals"
        state.mkdir()
        import fcntl
        with open(state / "watch.lock", "a+") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            fh.write(f"{os.getpid()}\n")
            fh.flush()
            self.assertEqual(self.cos.restart("shop", []), 0)            # this test holds it: not killed
        self.assertIn("isn't a signal watch; left it", self.output())

    def test_a_lock_its_old_hub_drops_while_exiting_is_not_reported(self) -> None:
        # its hub holds the lock until it has ended, and by then ps shows no command line for it
        state = self.home / "initiatives" / "shop" / ".signals"
        state.mkdir()
        import fcntl
        with open(state / "watch.lock", "a+") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            fh.write("999999999\n")
            fh.flush()
            real = self.cos.sleep
            self.cos.sleep = lambda s: (fcntl.flock(fh, fcntl.LOCK_UN), real(s))
            self.cos.end_old_watch(self.home / "initiatives" / "shop", "shop manager")
        self.assertNotIn("isn't a signal watch", self.output())

    def test_a_working_one_needs_force(self) -> None:
        self.herdr.working.add("manager")
        self.assertEqual(self.cos.restart("shop", []), 1)
        self.assertIn("is working", self.output())
        self.assertEqual(self.herdr.calls, [])
        self.assertEqual(self.cos.restart("shop", [], force=True), 0)

    def test_when_idle_waits_until_its_turn_has_ended(self) -> None:
        self.herdr.working.add("manager")
        sleep = self.clock.sleep

        def turn_ends(s: float) -> None:
            sleep(s)
            if self.clock.t >= 5:
                self.herdr.working.discard("manager")

        self.cos.sleep = turn_ends
        self.assertEqual(self.cos.restart("shop", [], when_idle=True), 0)
        closed_at = self.clock.t
        self.assertGreaterEqual(closed_at, 5 + cos.IDLE_SETTLE - 1)
        self.assertEqual(self.herdr.tab_argv("shop", "manager")[-1], "--resume=s-1")

    def test_from_inside_it_the_restart_is_detached(self) -> None:
        self.cos.me = self.im
        self.herdr.labels[self.im] = {"cos": "1"}           # no label: the environment's session
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "s-own"}):
            self.assertEqual(self.cos.restart("shop", ["manager"]), 0)
        self.assertEqual(self.herdr.calls, [])                              # nothing closed: it would kill the caller
        cmd, env, log = self.spawned[0]
        self.assertEqual(cmd[2:], ["restart", "shop", "manager", "--session", "s-own", "--when-idle", "--detached"])
        self.assertEqual(env["MANAGER_HOME"], str(self.home))
        self.assertNotIn("CLAUDE_CODE_SESSION_ID", env)
        self.assertIn("End your turn now", self.output())

    def test_from_inside_it_with_when_idle_the_restart_is_still_detached(self) -> None:
        # Waiting in this process would close the tab under it: the session ends, and this restart
        # with it, before the tab opens again.
        self.cos.me = self.im
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "s-own"}):
            self.assertEqual(self.cos.restart("shop", ["manager"], when_idle=True), 0)
        self.assertEqual(self.herdr.calls, [])
        self.assertEqual(self.spawned[0][0][2:],
                         ["restart", "shop", "manager", "--session", "s-1", "--when-idle", "--detached"])
        self.assertIn("End your turn now", self.output())

    def test_from_a_pane_split_into_its_tab_the_restart_is_detached(self) -> None:
        tab = next(t for s in self.herdr.spaces for t in s["tabs"] if t["name"] == "manager")
        tab["terminals"].append({"terminal": "t-split", "status": None})
        self.cos.me = "t-split"
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "s-split"}):
            self.assertEqual(self.cos.restart("shop", ["manager"]), 0)
        self.assertEqual(self.herdr.calls, [])
        self.assertEqual(self.spawned[0][0][-4:], ["--session", "s-1", "--when-idle", "--detached"])

    def test_the_detached_restart_never_closes_the_tab_it_runs_in(self) -> None:
        self.cos.me = self.im                 # --detached given by hand, from inside the tab
        self.cos.detached = True
        self.assertEqual(self.cos.restart("shop", ["manager"], when_idle=True), 1)
        self.assertNotIn("tab.close", [c for c, _ in self.herdr.calls])
        self.assertEqual(self.spawned, [])
        self.assertIn(f"holds this command's own terminal ({self.im})", self.output())
        self.assertEqual(self.herdr.tabs("shop"), ["manager", "term"])

    def test_the_detached_restart_closes_and_reopens_the_tab(self) -> None:
        # The handed-off process runs with no terminal of its own (clean_env drops HC_TERMINAL_ID).
        self.cos.detached = True
        self.assertEqual(self.cos.restart("shop", ["manager"], session="s-own", when_idle=True), 0)
        self.assertEqual([c for c, _ in self.herdr.calls][:2], ["tab.close", "tab.new"])
        self.assertEqual(self.herdr.tab_argv("shop", "manager")[-1], "--resume=s-own")

    def test_the_command_line_marks_the_copy_with_detached(self) -> None:
        seen = []
        with mock.patch.object(cos.Cos, "restart", lambda c, *a, **k: seen.append(c.detached) or 0), \
                mock.patch.dict(os.environ, {"MANAGER_HOME": str(self.home)}):
            self.assertEqual(cos.main(["restart", "shop", "--when-idle", "--detached"]), 0)
            self.assertEqual(cos.main(["restart", "shop", "--when-idle"]), 0)
        self.assertEqual(seen, [True, False])

    def test_from_inside_it_after_a_clear_it_resumes_the_conversation_it_is_on_now(self) -> None:
        # /clear started a new conversation; this process (or the hub running the restart) still
        # has the old one in its environment, and the hub may not have moved the label yet.
        self.cos.me = self.im
        cos.hub.save_session(self.hub_dir, self.im, "5a1e0000-0000-4000-8000-0000000000c2")
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "s-own"}):
            self.assertEqual(self.cos.restart("shop", ["manager"]), 0)
        cmd, _, _ = self.spawned[0]
        self.assertEqual(cmd[-4:], ["--session", "5a1e0000-0000-4000-8000-0000000000c2", "--when-idle", "--detached"])
        self.assertIn("on this conversation (5a1e0000-0000-4000-8000-0000000000c2)", self.output())

    def test_from_inside_it_the_label_the_hub_moved_wins_over_the_environment(self) -> None:
        self.cos.me = self.im
        self.herdr.labels[self.im] = {"cos": "1", "cos.session": "s-2"}
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "s-own"}):
            self.assertEqual(self.cos.restart("shop", ["manager"]), 0)
        self.assertEqual(self.spawned[0][0][-4:], ["--session", "s-2", "--when-idle", "--detached"])

    def test_from_outside_a_cleared_session_is_resumed_on_its_new_conversation(self) -> None:
        cos.hub.save_session(self.hub_dir, self.im, "5a1e0000-0000-4000-8000-0000000000c2")
        self.assertEqual(self.cos.restart("shop", []), 0)
        self.assertEqual(self.herdr.tab_argv("shop", "manager")[-1], "--resume=5a1e0000-0000-4000-8000-0000000000c2")

    def test_from_inside_it_a_launcher_that_wont_resume_is_told_it_comes_back_afresh(self) -> None:
        self.write('folder = "FOLDER"\nlauncher = "sh"\n[parts]\nmanager = { task = "Start.", resume = false }\n')
        self.cos.me = self.im
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "s-own"}):
            self.assertEqual(self.cos.restart("shop", ["manager"]), 0)
        self.assertIn("AFRESH", self.output())
        self.assertIn("Journal what the next session needs", self.output())

    def test_no_registered_session_and_no_transcript_starts_it_afresh_and_says_so(self) -> None:
        self.herdr.labels[self.im] = {"cos": "1"}
        self.assertEqual(self.cos.restart("shop", []), 0)
        self.assertIn("registered no session id", self.output())
        self.assertIn("no earlier conversation of it", self.output())
        self.assertIn("not running; starting it afresh", self.output())
        self.assertFalse(any(a.startswith("--resume") for a in self.herdr.tab_argv("shop", "manager")))
        self.assertEqual(self.opened()["task"], "Start.")

    def test_a_resume_that_fails_starts_it_afresh(self) -> None:
        real = self.herdr.do

        def do(command, args):
            out = real(command, args)
            if command == "tab.new" and any(a.startswith("--resume") for a in args["argv"]):
                self.herdr.dead.add(self.herdr.spaces[0]["tabs"][-1]["id"])
            return out

        self.herdr.do = do
        self.assertEqual(self.cos.restart("shop", []), 0)
        self.assertIn("starting it afresh", self.output())
        self.assertFalse(any(a.startswith("--resume") for a in self.herdr.tab_argv("shop", "manager")))
        self.assertEqual(self.opened()["task"], "Start.")

    def test_a_launcher_that_wont_resume_by_its_key_starts_afresh_at_once(self) -> None:
        self.write('folder = "FOLDER"\nlauncher = "sh"\n[parts]\nmanager = { task = "Start.", resume = false }\n')
        self.assertEqual(self.cos.restart("shop", []), 0)
        self.assertEqual([c for c, _ in self.herdr.calls].count("tab.new"), 1)     # no try at --resume
        argv = self.herdr.tab_argv("shop", "manager")
        self.assertFalse(any(a.startswith("--resume") for a in argv))
        self.assertTrue(any(a.startswith("--mcp-config=") for a in argv))         # otherwise as cos run
        self.assertEqual(self.opened()["task"], "Start.")                          # its first message
        self.assertIn("resume = false", self.output())
        self.assertIn("came back fresh, not resumed", self.output())
        self.assertEqual(self.signals(), [])

    def test_a_launcher_that_refuses_resume_is_seen_and_it_starts_afresh(self) -> None:
        self.refuse_resume()
        opened_at = []
        real = self.herdr.do
        self.herdr.do = lambda c, a: (opened_at.append(self.clock.t) if c == "tab.new" else None) or real(c, a)
        self.assertEqual(self.cos.restart("shop", []), 0)
        self.assertLess(opened_at[1] - opened_at[0], 10)      # its launcher exited: no minute's wait for it
        self.assertEqual(self.herdr.tabs("shop"), ["manager", "term"])            # the shell's tab replaced
        self.assertFalse(any(a.startswith("--resume") for a in self.herdr.tab_argv("shop", "manager")))
        self.assertEqual(self.opened()["task"], "Start.")
        out = self.output()
        self.assertIn("its launcher exited: its terminal runs zsh, not Claude Code", out)
        self.assertIn("--resume refused", out)                                    # what the tab said
        self.assertIn("set resume = false on parts.manager", out)
        self.assertIn("came back fresh, not resumed", out)
        self.assertEqual(self.signals(), [])

    def test_a_launcher_still_running_in_front_of_its_shell_is_waited_for(self) -> None:
        real = self.herdr.do

        def do(command, args):                    # the resumed tab's launcher runs on, no Claude Code yet
            out = real(command, args)
            if command == "tab.new" and any(a.startswith("--resume") for a in args["argv"]):
                tab = self.herdr.spaces[0]["tabs"][-1]
                self.herdr.shell.add(tab["id"])
                self.herdr.running[tab["terminals"][0]["terminal"]] = "bash"
            return out

        self.herdr.do = do
        self.assertEqual(self.cos.restart("shop", []), 0)
        self.assertGreaterEqual(self.clock.t, cos.CLAUDE_WAIT)          # it waited the whole minute
        self.assertIn("its terminal runs zsh, not Claude Code", self.output())

    def test_a_restart_that_leaves_no_claude_is_loud(self) -> None:
        self.refuse_resume()
        real = self.herdr.do

        def do(command, args):                    # the fresh start fails too: the launcher is broken
            out = real(command, args)
            if command == "tab.new":
                self.herdr.shell.add(self.herdr.spaces[0]["tabs"][-1]["id"])
            return out

        self.herdr.do = do
        self.assertEqual(self.cos.restart("shop", [], when_idle=True), 1)        # as the detached copy runs
        [line] = self.signals()
        self.assertEqual((line["kind"], line["level"], line["tag"], line["action"]),
                         ("restart_failed", "important", "shop", "cos run shop manager"))
        self.assertIn("without a Claude session", line["text"])
        self.assertIn("its launcher exited: its terminal runs zsh", line["text"])
        self.assertIn("the restart failed, it is down", self.output())
        self.assertIn("told the manager's signal watch", self.output())

    def test_the_managers_own_failed_restart_says_how_to_start_it(self) -> None:
        self.manager_running()
        self.herdr.labels[self.live(cos.hub.MANAGER_SPACE, "manager")] = {"cos": "1", "cos.session": "s-m"}
        real = self.herdr.do

        def do(command, args):                    # neither the resume nor the fresh start runs Claude
            out = real(command, args)
            self.herdr.shell.update(t["id"] for sp in self.herdr.spaces for t in sp["tabs"] if t["argv"])
            return out

        self.herdr.do = do
        self.assertEqual(self.cos.restart(None, [], when_idle=True), 1)
        [line] = self.signals()
        self.assertEqual((line["kind"], line["tag"]), ("restart_failed", ""))
        self.assertIn("cos start --manager", line["action"])

    def test_the_managers_fresh_start_after_a_refused_resume_gets_a_space_again(self) -> None:
        # its tab is its space's only one: closing it takes the space, so the fresh start makes it anew
        self.manager_running()
        self.herdr.labels[self.live(cos.hub.MANAGER_SPACE, "manager")] = {"cos": "1", "cos.session": "s-m"}
        real = self.herdr.do

        def do(command, args):
            out = real(command, args)
            if any(a.startswith("--resume") for a in args.get("argv") or []):
                self.herdr.shell.update(t["id"] for sp in self.herdr.spaces for t in sp["tabs"] if t["argv"])
            return out

        self.herdr.do = do
        self.assertEqual(self.cos.restart(None, []), 0)
        self.assertEqual([c for c, _ in self.herdr.calls].count("space.new"), 2)
        self.assertEqual(self.herdr.tabs(cos.hub.MANAGER_SPACE), ["manager"])
        self.assertEqual(self.opened()["task"], cos.MANAGER_TASK)
        self.assertNotIn("--resume=s-m", self.opened()["argv"])

    def test_a_session_from_before_the_label_is_found_from_its_hub_process(self) -> None:
        self.herdr.labels[self.im] = {"cos": "1"}                                 # no cos.session
        hub = ["python3", "/x/core/bin/cos-mcp.py", "--home", "/x"]
        self.process(101, hub, {"HC_TERMINAL_ID": self.im, "CLAUDE_CODE_SESSION_ID": "s-old"})
        self.process(102, ["zsh"], {"HC_TERMINAL_ID": self.im, "CLAUDE_CODE_SESSION_ID": "s-shell"})
        self.process(103, hub, {"HC_TERMINAL_ID": "t-other", "CLAUDE_CODE_SESSION_ID": "s-other"})
        self.process(104, hub, {"HC_TERMINAL_ID": self.im})                       # no session: skipped
        (self.proc / "self").mkdir()
        self.assertEqual(self.cos.restart("shop", []), 0)
        self.assertEqual(self.herdr.tab_argv("shop", "manager")[-1], "--resume=s-old")
        self.assertIn("its cos-mcp process says s-old", self.output())

    def test_two_sessions_in_one_terminal_are_not_guessed_between(self) -> None:
        self.herdr.labels[self.im] = {"cos": "1"}
        hub = ["python3", "/x/core/bin/cos-mcp.py"]
        self.process(101, hub, {"HC_TERMINAL_ID": self.im, "CLAUDE_CODE_SESSION_ID": "s-a"})
        self.process(102, hub, {"HC_TERMINAL_ID": self.im, "CLAUDE_CODE_SESSION_ID": "s-b"})
        self.assertEqual(self.cos.restart("shop", []), 0)                  # not guessed: its transcripts,
        self.assertIn("2 sessions (s-a, s-b)", self.output())             # or (none here) afresh
        self.assertIn("no earlier conversation of it", self.output())
        self.assertFalse(any(a.startswith("--resume") for a in self.herdr.tab_argv("shop", "manager")))

    def test_without_proc_the_lookup_says_so(self) -> None:
        self.herdr.labels[self.im] = {"cos": "1"}
        self.cos.proc = Path(self.tmp.name) / "no-proc"
        self.assertEqual(self.cos.restart("shop", []), 0)
        self.assertIn("has no", self.output())
        self.assertIn("starting it afresh", self.output())

    def test_not_running_with_a_session_resumes_it(self) -> None:
        self.cos.stop("shop", ["manager"])
        self.assertEqual(self.cos.restart("shop", [], session="s-9"), 0)
        self.assertEqual(self.herdr.tab_argv("shop", "manager")[-1], "--resume=s-9")

    def test_the_manager_itself(self) -> None:
        self.manager_running()
        self.herdr.labels[self.live(cos.hub.MANAGER_SPACE, "manager")] = {"cos": "1", "cos.session": "s-m"}
        self.assertEqual(self.cos.restart(None, []), 0)
        opened = self.opened()
        self.assertEqual((opened["name"], opened["tab"], opened["folder"]),
                         (cos.hub.MANAGER_SPACE, "manager", str(self.home)))
        self.assertEqual(opened["argv"][0], "claude")
        self.assertEqual(opened["argv"][-2:], [cos.hub.CHANNELS, "--resume=s-m"])

    def test_the_manager_with_no_tab_is_started_afresh_in_the_background(self) -> None:
        self.assertEqual(self.cos.restart(None, []), 0)
        self.assertIn("not running in the", self.output())
        self.assertEqual(self.herdr.calls, [])
        [(cmd, env, log)] = self.spawned
        self.assertEqual(cmd[2:], ["start", "--manager", "--detached"])
        self.assertEqual((env["MANAGER_HOME"], log.name), (str(self.home), "manager.log"))

    def test_only_the_manager_part(self) -> None:
        self.assertEqual(self.cos.restart("shop", ["term"]), 1)
        self.assertIn("only the word manager", self.output())

    def test_from_an_initiative_managers_shell_cos_finds_the_managers_home(self) -> None:
        self.assertEqual(cos.manager_home(self.home / "initiatives" / "shop"), self.home)
        self.assertEqual(cos.manager_home(self.home), self.home)


class ImLifecycle(StackBase):
    """One restart brings shop's initiative manager back from any state, on its last conversation."""

    TASK = "Load the initiative-manager skill."

    def setUp(self) -> None:
        super().setUp()
        self.manager_toml()
        notes = self.home / "initiatives" / "shop"
        (notes / ".claude").mkdir()
        (notes / ".claude" / "settings.json").write_text("{}")
        self.notes = notes
        self.write(f'folder = "FOLDER"\nlauncher = "sh"\n[parts]\nmanager = {{ task = "{self.TASK}" }}\n')
        self.claude = Path(self.tmp.name) / "claude"            # Claude Code's own folder, for this test
        env = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.claude)})
        env.start()
        self.addCleanup(env.stop)
        self.hub_dir = Path(self.tmp.name) / "hub"
        self.cos.place = self.cos.place._replace(hub_dir=self.hub_dir)
        self.cos.proc = Path(self.tmp.name) / "proc"
        self.cos.proc.mkdir()
        self.signals_dir = self.home / ".signals" / "inbox"

    def transcript(self, session: str, first: str, age: float = 0) -> None:
        """A conversation Claude Code kept for the shop folder, starting with `first`."""
        import claude_home
        where = claude_home.transcripts(self.folder, os.environ)
        where.mkdir(parents=True, exist_ok=True)
        path = where / f"{session}.jsonl"
        path.write_text(json.dumps({"type": "summary", "summary": "x"}) + "\n"
                        + json.dumps({"type": "user", "message": {"role": "user", "content": first}}) + "\n")
        stamp = 1_800_000_000 - age
        os.utime(path, (stamp, stamp))

    def started(self) -> str:
        self.assertEqual(self.cos.run("shop", ["manager"]), 0)
        snap = self.herdr.snapshot()
        return snap.live_terminals(snap.tab("shop", "manager"))[0]["terminal"]

    def argv(self) -> list:
        return self.herdr.tab_argv("shop", "manager")

    def trust_records(self) -> dict:
        path = self.claude / ".claude.json"
        return json.loads(path.read_text()).get("projects", {}) if path.is_file() else {}

    # Case 1. Never registered, or no tab at all; its last conversation, from its transcripts.

    OLD, LAST, WORKER = ("11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222",
                         "33333333-3333-3333-3333-333333333333")

    def test_a_manager_that_never_registered_comes_back_on_its_last_conversation(self) -> None:
        self.started()                                   # its tab runs, but its hub registered nothing
        self.transcript(self.OLD, self.TASK, age=300)
        self.transcript(self.LAST, self.TASK, age=100)
        self.transcript(self.WORKER, "Read .manager/briefs/x.md and follow it.", age=0)   # newer, a worker's
        self.out.truncate(0)
        self.assertEqual(self.cos.restart("shop", []), 0)
        self.assertEqual(self.argv()[-1], f"--resume={self.LAST}")
        self.assertIn(f"its last conversation, from its transcripts in {self.folder}: {self.LAST}", self.output())

    def test_with_no_tab_at_all_it_comes_back_on_its_last_conversation(self) -> None:
        self.transcript(self.LAST, self.TASK)
        self.assertEqual(self.cos.restart("shop", []), 0)
        self.assertEqual(self.herdr.tabs("shop"), ["manager"])
        self.assertEqual(self.argv()[-1], f"--resume={self.LAST}")

    def test_a_tab_holding_a_shell_reads_stopped_and_restart_reopens_it(self) -> None:
        # Cases 5 and 1. Its agent ended (or stopped at a prompt), and the tab's shell is left.
        term = self.started()
        self.herdr.labels[term] = {"cos": "1", "cos.role": "initiative-manager", "cos.initiative": "shop"}
        self.herdr.shell.add(self.herdr.snapshot().tab("shop", "manager")["id"])
        ini = self.load()
        state, why = self.cos.state(ini, ini.parts["manager"], self.herdr.snapshot())
        self.assertEqual(state, cos.STOPPED)
        self.assertIn("holds a shell (zsh), not its agent", why)
        cos.hub.save_session(self.hub_dir, term, self.OLD)             # what last ran in that terminal
        self.transcript(self.OLD, self.TASK, age=50)
        self.transcript(self.LAST, self.TASK, age=0)
        self.out.truncate(0)
        self.assertEqual(self.cos.restart("shop", []), 0)
        self.assertIn("holds a shell, not its agent", self.output())
        self.assertEqual(self.argv()[-1], f"--resume={self.OLD}")    # the terminal's own, over the newest
        self.assertNotEqual(self.herdr.snapshot().live_terminals(self.herdr.snapshot().tab("shop", "manager"))[0]
                            ["terminal"], term)

    def test_cos_run_on_a_tab_holding_a_shell_starts_it_again(self) -> None:
        self.started()
        self.herdr.shell.add(self.herdr.snapshot().tab("shop", "manager")["id"])
        self.herdr.calls.clear()
        self.assertEqual(self.cos.run("shop", ["manager"]), 0)
        self.assertEqual([c for c, _ in self.herdr.calls][:2], ["tab.close", "space.new"])   # its only tab
        self.assertIn("running", self.output())

    def test_the_hub_does_not_count_the_labels_an_ended_agent_left_on_its_shell(self) -> None:
        import subprocess
        term = self.started()
        ended = subprocess.Popen(["true"])
        ended.wait()                                              # its hub's process: gone
        self.herdr.labels[term] = {"cos": "1", "cos.role": "initiative-manager", "cos.initiative": "shop",
                                   "cos.pid": str(ended.pid)}
        self.assertIsNotNone(cos.hub.discover(self.herdr, self.home).initiative_manager("shop"))
        self.herdr.shell.add(self.herdr.snapshot().tab("shop", "manager")["id"])
        self.assertIsNone(cos.hub.discover(self.herdr, self.home).initiative_manager("shop"))
        self.herdr.labels[term]["cos.pid"] = str(os.getpid())   # a stand-in whose hub runs: kept
        self.assertIsNotNone(cos.hub.discover(self.herdr, self.home).initiative_manager("shop"))

    # Case 3. Folder trust.

    def test_a_start_records_claude_codes_trust_in_its_home_and_keeps_the_rest(self) -> None:
        self.claude.mkdir()
        (self.claude / ".claude.json").write_text(json.dumps({"theme": "dark", "projects": {"/x": {"a": 1}}}))
        self.started()
        records = self.trust_records()
        self.assertTrue(records[str(self.notes)]["hasTrustDialogAccepted"])
        self.assertEqual(records["/x"], {"a": 1})
        self.assertEqual(json.loads((self.claude / ".claude.json").read_text())["theme"], "dark")
        self.assertIn("recorded Claude Code's trust in its home", self.output())
        self.assertFalse(str(self.folder) in records)                     # the initiative's folder: the owner's
        self.out.truncate(0)
        self.cos.restart("shop", [])
        self.assertNotIn("recorded Claude Code's trust", self.output())   # once

    def test_cos_trust_records_every_home_and_check_says_which_lack_it(self) -> None:
        trust = importlib.import_module("commands.trust")
        args = mock.Mock(check=True, home=self.home)
        out = io.StringIO()
        self.assertEqual(trust.run(args, ROOT, self.home, out, err=io.StringIO()), 1)
        self.assertIn(f"untrusted: {self.notes}", out.getvalue())
        args.check = False
        self.assertEqual(trust.run(args, ROOT, self.home, io.StringIO(), err=io.StringIO()), 0)
        args.check = True
        self.assertEqual(trust.run(args, ROOT, self.home, io.StringIO(), err=io.StringIO()), 0)

    def test_the_add_dir_question_is_reported_not_answered(self) -> None:
        import herdr as herdr_lib
        self.herdr.screens["t9"] = "Adding a new directory:\n/x\n> No, start without it\n  Yes, add it"
        self.assertEqual(herdr_lib.pass_channels_warning(self.herdr, "t9", 5, self.clock.sleep, self.clock), "trust")
        self.assertEqual(self.herdr.keyed, [])

    def test_a_narrow_pane_that_wraps_the_startup_questions_still_gets_the_right_answer(self) -> None:
        import herdr as herdr_lib
        self.herdr.screens["t9"] = "  Adding a new\n  directory:\n  /x\n  > No, start\n  without it"
        self.assertEqual(herdr_lib.pass_channels_warning(self.herdr, "t9", 5, self.clock.sleep, self.clock), "trust")
        self.assertEqual(self.herdr.keyed, [])
        self.herdr.screens["t9"] = "  WARNING: Loading\n  development\n  channels\n\n  > 1. I am using"
        self.assertEqual(herdr_lib.pass_channels_warning(self.herdr, "t9", 5, self.clock.sleep, self.clock), "passed")
        self.assertEqual(self.herdr.keyed, [("t9", ("enter",))])

    # Case 4. Two spaces answer to the initiative's space.

    def test_two_spaces_and_only_the_first_runs_the_manager_go_on_naming_the_extra(self) -> None:
        self.started()
        self.herdr.spaces.append({"id": "shop", "name": "shop-2", "folder": None,
                                  "tabs": [self.herdr._tab("manager")]})        # a stack CLI's, by its id
        self.herdr.calls.clear()
        self.assertEqual(self.cos.run("shop", ["manager"]), 0)
        self.assertIn("2 spaces answer to 'shop'; using sp-shop", self.output())
        self.assertIn('space.close \'{"id": "shop"}\'', self.output())
        self.assertEqual(self.herdr.calls, [])

    def test_two_spaces_neither_clearly_the_initiatives_is_refused_saying_what_to_close(self) -> None:
        self.herdr.add_space("shop", "manager")                                # shells only
        self.herdr.spaces.append({"id": "shop", "name": "other", "folder": None,
                                  "tabs": [self.herdr._tab("manager")]})
        self.assertEqual(self.cos.run("shop", ["manager"]), 1)
        self.assertEqual(self.cos.restart("shop", []), 1)
        out = self.output()
        self.assertIn("2 spaces answer to 'shop'", out)
        self.assertIn("sp-shop (named 'shop'; tabs: manager; no manager agent in it)", out)
        self.assertIn("nothing done", out)
        self.assertNotIn("tab.new", [c for c, _ in self.herdr.calls])

    # Case 6. The window goes away under a restart.

    def test_a_window_that_goes_away_mid_restart_is_said_and_signalled(self) -> None:
        self.started()
        real = self.herdr.snapshot
        closed = []

        def snapshot():
            if closed:
                raise HerdrError("herdr-app ls: connection refused")
            return real()

        real_do = self.herdr.do

        def do(command, args):
            out = real_do(command, args)
            if command == "tab.close":
                closed.append(args)
            return out

        self.herdr.snapshot, self.herdr.do = snapshot, do
        self.out.truncate(0)
        self.assertEqual(self.cos.restart("shop", []), 1)
        self.assertIn("Herdr stopped answering mid-restart", self.output())
        [signal] = [json.loads(f.read_text()) for f in self.signals_dir.glob("*.json")]
        self.assertEqual(signal["kind"], "restart_failed")

    def test_a_window_hiccup_while_placing_the_tab_does_not_fail_the_restart(self) -> None:
        self.started()
        self.herdr.add_space("x")
        self.cos.keep_first = mock.Mock(side_effect=HerdrError("herdr-app ls: window hung up"))
        self.out.truncate(0)
        self.assertEqual(self.cos.restart("shop", []), 0)
        self.assertIn("could not be put back in place", self.output())

    # Case 7, and one start at a time.

    def test_an_off_manager_is_never_started_or_restarted(self) -> None:
        self.write('folder = "FOLDER"\nlauncher = "sh"\n[parts]\nmanager = { task = "x", off = true }\n'
                   '[profiles]\ndefault = ["manager"]\n')
        self.assertEqual(self.cos.run("shop", []), 0, self.output())
        self.assertEqual(self.cos.run("shop", ["manager"]), 0)
        self.assertEqual(self.herdr.calls, [])
        self.assertIn("off in initiative.toml", self.output())
        self.assertEqual(self.cos.restart("shop", []), 1)
        self.write('folder = "FOLDER"\nlauncher = "sh"\n[parts]\nmanager = { task = "x", off = "yes" }\n')
        self.assertTrue(any("off must be true or false" in p for p in self.load().problems))

    def test_a_running_manager_is_not_started_twice_and_restart_is_offered(self) -> None:
        self.started()
        self.herdr.calls.clear()
        self.out.truncate(0)
        self.assertEqual(self.cos.run("shop", ["manager"]), 0)
        self.assertEqual(self.herdr.calls, [])
        self.assertIn("already running", self.output())
        self.assertIn("cos restart shop", self.output())

    def test_a_second_start_waits_for_the_first_and_then_leaves_it(self) -> None:
        import fcntl
        lock = self.cos.starts.path("shop.manager", ".lock")
        lock.parent.mkdir(parents=True, exist_ok=True)
        with open(lock, "a+") as other:                       # another process is starting it
            fcntl.flock(other, fcntl.LOCK_EX)
            self.assertEqual(self.cos.run("shop", ["manager"]), 1)
        self.assertIn("another start of it is running; waiting for it", self.output())
        self.assertIn("still running after", self.output())
        self.assertEqual(self.herdr.calls, [])

    def test_while_its_launcher_runs_status_says_starting(self) -> None:
        ini = self.load()
        part = ini.parts["manager"]
        self.herdr.add_space("shop", "manager")                 # its launcher's shell, before the agent
        other = cos.lifecycle.Starts(self.cos.starts.folder, self.cos.starts.now)   # another process's
        with other.one(self.cos, "shop.manager", "shop manager"):
            self.assertEqual(self.cos.state(ini, part, self.herdr.snapshot()), (cos.RUNNING, "tab manager, starting"))
        self.assertEqual(self.cos.state(ini, part, self.herdr.snapshot())[0], cos.STOPPED)


class Cli(unittest.TestCase):
    def test_help_says_what_each_does(self) -> None:
        import subprocess
        out = subprocess.run([sys.executable, str(ROOT / "core" / "bin" / "cos.py"), "--help"],
                             capture_output=True, text=True).stdout
        for cmd in ("run", "stop", "restart", "status", "new", "check"):
            self.assertRegex(out, rf"\n\s+{cmd}\s+\w")


if __name__ == "__main__":
    unittest.main()
