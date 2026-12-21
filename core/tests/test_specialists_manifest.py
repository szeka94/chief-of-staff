"""Read class files in isolation, without running their checks or tools."""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from specialists import manifest, store

_HEADER = """
name = "card"
schema = 1
summary = "Makes cards."
mode = "session"
lifetime = "standing"
mission = "prompts/card.md"
policy = "rules.json"
skills = ["write-card"]
harness = "pi"
model = "card-model"
folder = "/work/shop"
path = ["bin"]
owner_fields = ["company"]
outward = ["mcp__notes__send_draft"]
"""
_TABLES = """
[inputs.to]
kind = "text"
about = "The recipient."
[inputs.message]
kind = "file"
about = "The card message."
[inputs.assets]
kind = "folder"
about = "Optional art."
required = false
[inputs.reference]
kind = "url"
about = "An optional reference."
required = false
[mcp.notes]
access = "read"
required = false
tools = ["list"]
[mcp.archive]
access = "all"
[secrets]
names = ["card signing key"]
[interface]
required = ["brand/brand.toml"]
optional = ["docs/voice.md"]
check = "python3 check.py --sample"
check_timeout = 30
"""
_RULES = {
    "version": 1,
    "allow": ["Read(./**)", "mcp__notes__list"],
    "ask": ["mcp__*__send_*"],
    "deny": ["Write"],
    "may_grant": ["Bash(make-card *)"],
}


class ManifestTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.folder = store.class_dir(self.home, "card")
        self.put("prompts/card.md", "Write a card.\n")
        self.put("rules.json", json.dumps(_RULES))
        self.put("check.py", 'raise RuntimeError("must not run during load")\n')
        self.put("skills/write-card/SKILL.md", "Skill text.\n")
        self.put("skills/write-card/references/layout.txt", "Layout.\n")
        (self.folder / "bin").mkdir()
        self.configure(_HEADER + _TABLES)

    def put(self, name: str, text: str) -> Path:
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def configure(self, text: str) -> None:
        self.put("specialist.toml", text)

    def read(self) -> manifest.SpecialistClass:
        result = manifest.load(self.folder)
        self.assertEqual(result.problems, [])
        specialist = result.specialist
        assert specialist is not None
        return specialist

    def refused(self, reason: str) -> None:
        specialist, problems = manifest.load(self.folder)
        self.assertIsNone(specialist)
        self.assertIn(reason, "\n".join(problems))

    def test_session_fields_and_policy(self) -> None:
        cls = self.read()
        self.assertEqual((cls.name, cls.schema, cls.summary, cls.mode), ("card", 1, "Makes cards.", "session"))
        self.assertEqual(
            (cls.lifetime, cls.skills, cls.mission, cls.policy),
            (
                "standing",
                ("write-card",),
                "prompts/card.md",
                "rules.json",
            ),
        )
        self.assertEqual((cls.harness, cls.model, cls.folder, cls.path), ("pi", "card-model", "/work/shop", ("bin",)))
        self.assertEqual(
            (cls.owner_fields, cls.outward, cls.secrets),
            (
                ("company",),
                ("mcp__notes__send_draft",),
                ("card signing key",),
            ),
        )
        self.assertEqual(
            dict(cls.inputs),
            {
                "to": manifest.JobInput("text", "The recipient.", True),
                "message": manifest.JobInput("file", "The card message.", True),
                "assets": manifest.JobInput("folder", "Optional art.", False),
                "reference": manifest.JobInput("url", "An optional reference.", False),
            },
        )
        self.assertEqual(
            dict(cls.mcp),
            {
                "notes": manifest.McpSlot(False, "read", ("list",)),
                "archive": manifest.McpSlot(True, "all", ()),
            },
        )
        self.assertEqual(
            cls.interface,
            manifest.Interface(
                ("brand/brand.toml",),
                ("docs/voice.md",),
                "python3 check.py --sample",
                30,
            ),
        )
        self.assertEqual(
            cls.rules,
            manifest.ClassPolicy(
                1,
                ("Read(./**)", "mcp__notes__list"),
                ("mcp__*__send_*",),
                ("Write",),
                ("Bash(make-card *)",),
            ),
        )

    def test_skills_mode_and_defaults(self) -> None:
        self.put("check", "Not run.\n")
        self.configure("""
name = "card"
schema = 1
summary = "Makes cards."
mode = "skills"
skills = ["write-card"]
[interface]
check = "./check"
""")
        cls = self.read()
        self.assertEqual((cls.mode, cls.skills), ("skills", ("write-card",)))
        self.assertEqual((cls.lifetime, cls.mission, cls.policy, cls.rules, cls.inputs), ("", "", "", None, ()))
        self.assertEqual(cls.interface, manifest.Interface((), (), "./check", 60))
        self.assertRegex(cls.class_sha, r"^[a-f0-9]{64}$")

    def test_setup_names_a_skill_of_the_class(self) -> None:
        self.put("skills/set-up-card/SKILL.md", "Learn the home's brand.\n")
        self.configure(_HEADER + _TABLES + 'setup = "set-up-card"\n')
        cls = self.read()
        self.assertEqual(cls.interface.setup, "set-up-card")
        self.assertEqual(cls.skills, ("write-card",), "the setup skill is not a job skill unless listed")
        before = cls.class_sha
        self.put("skills/set-up-card/SKILL.md", "Learn the home's voice too.\n")
        self.assertNotEqual(self.read().class_sha, before, "the class approval covers its setup skill")
        for value, reason in (('"missing"', "skills/missing"), ('"../x"', "interface.setup"), ("1", "setup")):
            with self.subTest(value=value):
                self.configure(_HEADER + _TABLES + f"setup = {value}\n")
                self.refused(reason)

    def test_session_defaults(self) -> None:
        self.put("rules.json", '{"version": 1}')
        self.configure("""
name = "card"
schema = 1
summary = "Makes cards."
mode = "session"
lifetime = "on-demand"
mission = "prompts/card.md"
policy = "rules.json"
[interface]
check = "python3 check.py"
""")
        shutil.rmtree(self.folder / "skills")
        cls = self.read()
        self.assertEqual((cls.harness, cls.model, cls.folder, cls.path, cls.skills), ("", "", "", (), ()))
        self.assertEqual((cls.inputs, cls.mcp, cls.secrets, cls.outward, cls.owner_fields), ((), (), (), (), ()))
        self.assertEqual(cls.rules, manifest.ClassPolicy(1, (), (), (), ()))

    def test_manifest_refusals(self) -> None:
        cases = (
            ('name = "card"', 'name = "blog"', "folder name"),
            ('name = "card"', 'name = "../card"', "name: expected"),
            ("schema = 1", "schema = 2", "schema: expected 1"),
            ("schema = 1", "schema = true", "positive integer"),
            ('summary = "Makes cards."', "", "summary: expected text"),
            ('summary = "Makes cards."', 'summary = ""', "non-empty text"),
            ('mode = "session"', 'mode = "worker"', "mode: expected one of"),
            ('mode = "session"', 'mode = "skills"', "not allowed in skills mode"),
            ('lifetime = "standing"', 'lifetime = "forever"', "lifetime: expected one of"),
            ('harness = "pi"', 'harness = "other"', "harness: expected one of"),
            ('harness = "pi"', 'harness = "claude"', "model:"),
            ('mission = "prompts/card.md"', 'mission = "../card.md"', "mission: expected a relative path"),
            ('policy = "rules.json"', 'policy = "/work/rules.json"', "policy: expected a relative path"),
            ('skills = ["write-card"]', 'skills = ["write-card", "write-card"]', "duplicate entry"),
            ('skills = ["write-card"]', 'skills = ["a/b"]', "skills: expected a name"),
            ('path = ["bin"]', 'path = "bin"', "expected a list"),
            ('path = ["bin"]', 'path = ["bin/../tools"]', "path: expected a relative path"),
            ('owner_fields = ["company"]', "owner_fields = [1]", "owner_fields: expected a list"),
            ('outward = ["mcp__notes__send_draft"]', 'outward = ["draft"]', "outward: bad rule"),
            ('folder = "/work/shop"', 'unknown = "shop"', "unknown field unknown"),
            ('model = "card-model"', 'model = "bad\\u0000"', "model: expected text"),
        )
        self.refuse_replacements(cases)

    def test_table_refusals(self) -> None:
        cases = (
            ('kind = "text"', 'kind = "number"', "kind: expected one of"),
            ('about = "The recipient."', "about = false", "about: expected text"),
            ("[inputs.to]", '[inputs."../to"]', "inputs: expected a name"),
            ("[mcp.notes]", '[mcp."notes/*"]', "mcp: expected a name"),
            ('access = "read"', 'access = "write"', "access: expected one of"),
            ('access = "read"', 'access = "all"', "only read access takes a tool list"),
            ('tools = ["list"]', 'tools = ["*"]', "tools: expected a name"),
            ('tools = ["list"]', "tools = []", "read access needs exact tool names"),
            ("required = false", 'required = "false"', "required: expected true or false"),
            ('names = ["card signing key"]', 'values = ["card signing key"]', "secrets: unknown field values"),
            ('names = ["card signing key"]', 'names = [""]', "names: expected a list"),
            ("[secrets]", "[secrets]\nkey = 1", "secrets: unknown field key"),
            ('optional = ["docs/voice.md"]', 'optional = ["brand/brand.toml"]', "both required and optional"),
            ('optional = ["docs/voice.md"]', 'optional = ["../voice.md"]', "expected a relative path"),
            ("check_timeout = 30", "check_timeout = 0", "expected a positive integer"),
            ('check = "python3 check.py --sample"', 'check = "python3 ../check.py"', "interface.check"),
            ('check = "python3 check.py --sample"', "", "interface.check"),
            ("[inputs.to]", "interface = false\n[inputs.to]", "already a value, not a table"),
            ("[inputs.to]", "inputs = false\n[inputs.to]", "already a value, not a table"),
        )
        self.refuse_replacements(cases)

    def refuse_replacements(self, cases: tuple[tuple[str, str, str], ...]) -> None:
        for old, new, reason in cases:
            with self.subTest(new=new, old=old):
                self.configure((_HEADER + _TABLES).replace(old, new, 1))
                self.refused(reason)

    def test_policy_refusals(self) -> None:
        cases = (
            ("[]", "expected a table or object"),
            ("{", "Expecting property name"),
            ('{"version": 1, "version": 1}', "duplicate field version"),
            ('{"version": 2}', "policy.version: expected 1"),
            ('{"version": true}', "policy.version: expected a positive integer"),
            ('{"version": 1, "grants": []}', "policy: unknown field grants"),
            ('{"version": 1, "allow": "Read"}', "policy.allow: expected a list"),
            ('{"version": 1, "ask": ["BadTool"]}', "policy.ask: bad rule"),
            ('{"version": 1, "ask": ["mcp__notes__send_other"]}', "covered by an ask or deny rule"),
            ('{"version": 1, "allow": ["mcp__notes__send_draft"]}', "covered by an ask or deny rule"),
        )
        for text, reason in cases:
            with self.subTest(text=text):
                self.put("rules.json", text)
                self.refused(reason)

    def test_outward_can_be_denied_and_broad_reads_do_not_grant_writes(self) -> None:
        self.put("rules.json", json.dumps({"version": 1, "deny": ["mcp__notes__send_draft"], "allow": ["Read"]}))
        self.read()
        for rule in ("Write", "Write(./**)", "Edit(./**)"):
            with self.subTest(rule=rule):
                self.put("rules.json", json.dumps(_RULES | {"allow": [rule]}))
                self.refused("must not grant writes to the third-party folder")
        self.configure((_HEADER + _TABLES).replace('folder = "/work/shop"', 'folder = ""'))
        self.read()

    def test_ambiguous_mcp_patterns_do_not_prove_outward_coverage(self) -> None:
        self.configure((_HEADER + _TABLES).replace("notes__send_draft", "notes__send__draft"))
        for barrier in ("Bash", "mcp__*__draft"):
            with self.subTest(barrier=barrier):
                self.put("rules.json", json.dumps(_RULES | {"ask": [barrier]}))
                self.refused("covered by an ask or deny rule")
        self.put("rules.json", json.dumps(_RULES | {"ask": ["mcp__*__*"]}))
        self.read()

    def test_file_refusals(self) -> None:
        for name in ("specialist.toml", "prompts/card.md", "rules.json", "check.py", "skills/write-card/SKILL.md"):
            with self.subTest(name=name):
                path = self.folder / name
                original = path.read_bytes()
                path.unlink()
                self.refused(name)
                path.write_bytes(original)
        self.put("specialist.toml", "not toml\n")
        self.refused("line 1")
        (self.folder / "specialist.toml").write_bytes(b"\xff")
        self.refused("codec can't decode")

    def test_links_are_not_read(self) -> None:
        outside = self.home / "outside"
        outside.write_text("Outside the class.\n")
        path = self.folder / "prompts/card.md"
        path.unlink()
        path.symlink_to(outside)
        self.refused("expected a regular file")
        path.unlink()
        self.put("prompts/card.md", "Write a card.\n")
        (self.folder / "skills/write-card/link").symlink_to(outside)
        self.refused("skills must not contain links")
        link = self.home / "card"
        link.symlink_to(self.folder, target_is_directory=True)
        self.assertIn("not a link", manifest.load(link).problems[0])

    def test_hash_covers_named_files_and_nested_skill_tree(self) -> None:
        original = self.read().class_sha
        for name in (
            "specialist.toml",
            "prompts/card.md",
            "rules.json",
            "check.py",
            "skills/write-card/SKILL.md",
            "skills/write-card/references/layout.txt",
        ):
            with self.subTest(name=name):
                path = self.folder / name
                before = path.read_bytes()
                path.write_bytes(before + b"\n")
                self.assertNotEqual(self.read().class_sha, original)
                path.write_bytes(before)
        entry = self.folder / "skills/write-card/references/layout.txt"
        entry.rename(entry.with_name("card-layout.txt"))
        self.assertNotEqual(self.read().class_sha, original)
        entry.with_name("card-layout.txt").rename(entry)
        extra = self.put("skills/write-card/references/extra.txt", "Card tips.\n")
        self.assertNotEqual(self.read().class_sha, original)
        extra.unlink()
        self.assertEqual(self.read().class_sha, original)

    def test_hash_is_location_independent_and_ignores_home_state(self) -> None:
        original = self.read().class_sha
        self.put("onboarding.json", "{}")
        self.put("interface/sample/brand/brand.toml", 'name = "shop"\n')
        other = store.class_dir(self.home / "other", "card")
        shutil.copytree(self.folder, other)
        loaded, problems = manifest.load(other)
        self.assertEqual(problems, [])
        assert loaded is not None
        self.assertEqual(loaded.class_sha, original)
