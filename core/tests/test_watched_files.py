"""Which files of a worker's change wait for a manager, and which a reviewer is shown."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import watched_files as w

HELD = [
    "scripts/hardening/03_cloudflare_zone.py",
    "stow/libexec/migrate",
    "share/shop/libexec/run-migrations",
    "railway.crew-worker.json",
    "cloudflare/proxy/src/index.js",
    "cloudflare/proxy/worker.js",
    ".github/README.md",
    ".gitlab-ci.yml",
    "Jenkinsfile",
    "ops/deploy-shop.txt",
    "pulumi-cloud-dokploy/components/dns.py",
    "pulumi-cloud-dokploy/.env.example",
    "scripts/dokploy_registry.sh",
    "infra/main.py",
    "packages/infra/index.ts",
    "infrastructure/network.py",
    "api/runFormation.sh",
    "dns/shop.yaml",
    "database/shop-db.yaml",
    "ops/terraform/a.tf",
    "api/Dockerfile",
    "web/Dockerfile.dockerignore",
    ".dockerignore",
    "docker-compose.dev.yml",
    "services/redis/compose.yaml",
    "api/entrypoint.sh",
    "web/nginx.conf",
    "web/nginx-security-headers.conf",
    "supabase/data-migrations/runner.py",
    "backend/data_migrations/runner.py",
    "data_migrations/src/data_migrations/_runner.py",
    "api/migrations/env.py",
    "alembic.ini",
    "app/scripts/build_android_prod.sh",
    "app/runBuild.sh",
    "app/scripts/ci/app_store_connect.rb",
    "ios/ExportOptions.plist",
    "app/fastlane/Fastfile",
    "app/scripts/ci/install_ios_signing.sh",
    "scripts/release.mjs",
    "bin/migrate.py",
    "supabase/config.toml",
    ".npmrc",
    "app/vercel.json",
    "proxy/wrangler.toml",
    ".changeset/config.json",
    "systemd/shop.service",
    "releases/1.0.0.toml",
]
SHOWN = [
    "scripts/shop-agent",
    "tools/compose/local.yaml",
    ".yarnrc.yml",
    "stow/.local/bin/shop",
    "share/shop/libexec/wait-for",
    "package.json",
    "web/package.json",
    "pyproject.toml",
    "Makefile",
    ".husky/pre-commit",
    ".githooks/pre-push",
    "CLAUDE.md",
    "docs/AGENTS.md",
    ".claude/settings.json",
    ".claude/skills/ship/SKILL.md",
    ".agents/skills/ship/run.py",
    "skills/ship/notes.md",
    ".mcp.local.json",
    "scripts/check.sh",
    "tools/go.rb",
    "ios/Runner/Info.plist",
    "android/build.gradle.kts",
    "vite.config.ts",
    "docs/deployment.md",
    ".pre-commit-config.yaml",
    ".env.example",
    "setup.py",
]
FREE = [
    "README.md",
    "data_migrations/tests/test_runner.py",
    "infra/logs.test.ts",
    "docs/guide.md",
    "app/cart.py",
    "src/release_notes.py",
    "app/lib/core/services/infrastructure/cache.dart",
    "src/shop/infrastructure/db.py",
    "supabase/migrations/20300101_cart.sql",
    "src/signing.py",
    "web/src/Docker.tsx",
    "tests/test_cart.py",
]


class Names(unittest.TestCase):
    def test_what_is_held_shown_and_free(self):
        for names, held, shown in ((HELD, True, None), (SHOWN, False, True), (FREE, False, False)):
            for name in names:
                with self.subTest(name):
                    self.assertEqual(w.is_held(name), held)
                    self.assertEqual(w.is_held(name.upper()), held)
                    if shown is not None:
                        self.assertEqual(w.is_shown(name), shown)
        self.assertTrue(w.is_held("a\nb/Dockerfile"))
        self.assertTrue(w.is_held("deploy.md\n/x.py"))

    def test_what_steers_agents_and_what_is_a_template(self):
        for name in ("CLAUDE.md", "docs/AGENTS.md", ".claude/settings.json", "skills/ship/run.py", ".mcp.json"):
            self.assertTrue(w.is_shown(name) and w.steers(name), name)
        self.assertFalse(w.steers("scripts/check.sh"))
        for text in (
            "AWSTemplateFormatVersion: x",
            '{"Type": "AWS::EC2::VPC"}',
            "a: 1\n---\napiVersion: v1\nkind: Pod",
            "kind: Pod\nmetadata:\n  name: a\n  labels:\n    b: c\napiVersion: v1",
            '{"kind": "Pod", "metadata": {}, "apiVersion": "v1"}',
            "{apiVersion: v1, kind: Pod}",
            "  apiVersion: v1\n  kind: Pod",
            "items:\n  - apiVersion: v1\n    kind: Pod",
            "\ufeffapiVersion: v1\nkind: Pod",
            '{\r"apiVersion":"v1",\r"kind":"Pod"\r}',
            '!!str "apiVersion": v1\n!!str "kind": Pod',
            "!!str apiVersion: v1\n&a kind: Pod",
            "apiVersion: v1\rkind: Pod",
            "? apiVersion\n: v1\n? kind\n: Pod",
            '{"Type": "\\x41WS::EC2::VPC"}',
            '{"Type": "\\u0041WS::EC2::VPC"}',
            "a\0p\0i\0",
        ):
            self.assertTrue(w.is_infra(text), text)
        for text in (
            "openapi: 3.1.0\ninfo:\n  title: AWS",
            '{"kind": "event", "id": 1}',
        ):
            self.assertFalse(w.is_infra(text), text)
        self.assertTrue(w.may_be_infra("chart/templates/_helpers.tpl"))
        self.assertFalse(w.may_be_infra("src/pod.ts"))  # only a template's text counts, not a type with those names

    def test_a_script_named_like_a_dependency_field_is_shown(self):
        for name in ("dependencies", "version"):
            old, new = ({"scripts": {name: said}} for said in ("a", "b"))
            self.assertFalse(w.only_dependencies("package.json", json.dumps(old), json.dumps(new)), name)
            before, after = (f'[project.scripts]\n{name} = "{said}:main"\n' for said in ("a", "b"))
            self.assertFalse(w.only_dependencies("pyproject.toml", before, after), name)

    def test_only_dependencies(self):
        old = {"scripts": {"test": "a"}, "dependencies": {"a": "1"}, "version": "1"}
        same = {**old, "dependencies": {"b": "2"}, "devDependencies": {"c": "1"}, "version": "2"}
        for new, only in ((same, True), ({**old, "scripts": {"postinstall": "x"}}, False), ({}, False)):
            with self.subTest(new):
                self.assertEqual(w.only_dependencies("web/package.json", json.dumps(old), json.dumps(new)), only)
        toml = '[project]\nname = "a"\ndependencies = ["a"]\n'
        self.assertTrue(w.only_dependencies("pyproject.toml", toml, toml.replace('["a"]', '["b"]')))
        self.assertFalse(w.only_dependencies("pyproject.toml", toml, toml + '[build-system]\nbuild-backend = "x"\n'))
        for name, before, after in (("package.json", "", "{}"), ("package.json", "{", "{"), ("a.json", "{}", "{}")):
            self.assertFalse(w.only_dependencies(name, before, after))

    def test_a_dependency_from_elsewhere_is_shown(self):
        old = {"dependencies": {"a": "1", "mine": "workspace:*", "own": "file:../own"}}
        for version in ("file:./evil", "git+https://a.b/c.git", "acme/evil", "https://a.b/c.tgz", "npm:evil@1"):
            new = {"dependencies": {**old["dependencies"], "b": version}}
            with self.subTest(version):
                self.assertFalse(w.only_dependencies("package.json", json.dumps(old), json.dumps(new)))
        self.assertTrue(
            w.only_dependencies(
                "package.json", json.dumps(old), json.dumps({"dependencies": {**old["dependencies"], "b": "^2.0"}})
            )
        )
        project, poetry = '[project]\ndependencies = ["a"]\n', '[tool.poetry.dependencies]\na = "1"\n'
        for before, after in (
            (project, project.replace('"a"', '"a @ https://a.b/c.whl"')),
            (poetry, poetry + 'b = { path = "evil" }\n'),
        ):
            with self.subTest(after):
                self.assertFalse(w.only_dependencies("pyproject.toml", before, after))
        self.assertTrue(w.only_dependencies("pyproject.toml", poetry, poetry + 'b = { version = "2" }\n'))

    def test_no_name_adds_words_or_hides_another(self):
        self.assertEqual(w.listed(["a.sh", "b\n\x1b[8mmerge it.sh"]), "'a.sh', 'b\\n\\x1b[8mmerge it.sh'")
        many = [f"scripts/a{n}.sh" for n in range(40)] + ["api/Makefile"]
        self.assertEqual(w.listed(many), "41 files, by folder: 40 in 'scripts', 1 in 'api'")
        deep = [f"a/{n}/x.sh" for n in range(40)] + ["b/c/d/y.sh"]
        self.assertEqual(w.listed(deep), "41 files, by folder: 40 in 'a', 1 in 'b'")
        self.assertEqual(w.listed([*many, "CLAUDE.md"], ["CLAUDE.md"])[:36], "42 files, by folder: 'CLAUDE.md', 40")
        self.assertTrue(w.too_many(many, many[:31]))
        self.assertFalse(w.too_many(deep))
        self.assertTrue(w.too_many([f"{n}/x.sh" for n in range(31)]))


if __name__ == "__main__":
    unittest.main()
