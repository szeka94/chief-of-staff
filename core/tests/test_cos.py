"""Tests for cos: core/lib/toml_lite.py, core/lib/initiative.py and core/bin/cos.py, with a stand-in
for Herdr (the real one is never touched). Run: python3 -m unittest discover -s core/tests"""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core" / "lib"))

import initiative  # noqa: E402
import toml_lite  # noqa: E402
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
    `working` names tabs whose agent is working. `calls` records every do()."""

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

    def available(self) -> bool:
        return True

    def _tab(self, name, argv=None):
        self.n += 1
        return {"id": f"tb{self.n}", "name": name, "argv": argv,
                "terminals": [{"terminal": f"t{self.n}", "status": None}]}

    def add_space(self, name, *tabs, folder=None):
        self.spaces.append({"id": f"sp-{name}", "name": name, "folder": folder,
                            "tabs": [self._tab(t) for t in tabs]})

    def snapshot(self) -> Snapshot:
        live = {}
        for s in self.spaces:
            for t in s["tabs"]:
                for term in t["terminals"]:
                    term["status"] = "working" if t["name"] in self.working else "idle"
                    if t["id"] not in self.dead and t["name"] not in self.never:
                        live[term["terminal"]] = {"address": term["terminal"], "state": "live"}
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
        elif command == "tab.move":
            for s in self.spaces:
                tab = next((t for t in s["tabs"] if t["id"] == args["id"]), None)
                if tab:
                    s["tabs"].remove(tab)
                    s["tabs"].insert(args["index"] - 1, tab)
        return {"ok": True}

    def read(self, address, lines=0):
        return self.screens.get(address, "")

    def keys(self, address, *keys):
        self.keyed.append((address, keys))
        return {"ok": True}

    def send(self, address, text):
        if address in self.blocked:
            raise HerdrError(f"hc send {address}: blocked")
        self.sent.append((address, text))
        return {"ok": True}

    def label(self, address, labels):
        mine = self.labels.setdefault(address, {})
        for k, v in labels.items():
            if v:
                mine[k] = v
            else:
                mine.pop(k, None)
        return {"ok": True}

    def labeled(self):
        live = self.snapshot().live
        return {a: dict(l) for a, l in self.labels.items() if l.get("cos") == "1" and a in live}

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
        self.home = Path(self.tmp.name) / "home"
        self.folder = Path(self.tmp.name) / "shop"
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
            "[parts]": "no parts yet",
            "[parts\n": "initiative.toml: line 1",
            '[parts]\na = { run = "x", env = { "1A" = "x" } }': "variable name",
        }
        for text, why in cases.items():
            with self.subTest(text=text):
                self.assertIn(why, self.problems(text))

    def test_mcp_from_the_folders_mcp_json(self) -> None:
        (self.folder / ".mcp.json").write_text(json.dumps({"mcpServers": {"db": {"command": "x"}}}))
        self.assertEqual(self.problems('folder = "FOLDER"\n[parts]\na = { launcher = "sh", mcp = ["db"] }'), "")

    def test_manager_with_an_initiative_manager(self) -> None:
        self.manager_toml()
        self.assertEqual(self.problems('[parts]\nmanager = { launcher = "sh" }'), "")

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

    def test_a_space_on_another_folder_is_no_twin(self) -> None:
        self.stack()
        self.herdr.add_space("blog", "term", folder=str(self.home))
        self.assertEqual(self.cos.run("shop", ["worker"]), 0)
        self.assertEqual(sorted(s["name"] for s in self.herdr.spaces), ["blog", "shop"])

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
        self.assertIn("other tabs (not parts; cos leaves them alone): aside", out)
        self.out.truncate(0)
        self.out.seek(0)
        self.assertEqual(self.cos.status(None), 0)
        self.assertIn("broken  1 problem(s)", self.output())
        self.assertIn("shop    2/3 running (services, worker) · space open", self.output())

    def test_check(self) -> None:
        self.stack()
        self.assertEqual(self.cos.check("shop"), 0)
        self.assertIn("shop: ok · parts: services, worker, agent · default: worker agent", self.output())
        self.write('[parts]\na = { run = "x", bogus = 1 }', name="broken")
        self.assertEqual(self.cos.check(None), 1)
        self.assertIn("broken: 1 problem(s)", self.output())

    def test_new(self) -> None:
        self.assertEqual(self.cos.new("acme", str(self.folder)), 0)
        notes = self.home / "initiatives" / "acme"
        self.assertEqual(sorted(p.name for p in notes.iterdir()), ["charter.md", "initiative.toml", "state.md"])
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


class Cli(unittest.TestCase):
    def test_help_says_what_each_does(self) -> None:
        import subprocess
        out = subprocess.run([sys.executable, str(ROOT / "core" / "bin" / "cos.py"), "--help"],
                             capture_output=True, text=True).stdout
        for cmd in ("run", "stop", "status", "new", "check"):
            self.assertRegex(out, rf"\n\s+{cmd}\s+\w")


if __name__ == "__main__":
    unittest.main()
