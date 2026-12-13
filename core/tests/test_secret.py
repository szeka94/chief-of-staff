"""Tests for core/lib/secret.py and core/bin/secret.py, against a fake `infisical` on PATH (no real
secrets are read). Run: python3 -m unittest discover -s core/tests"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core" / "lib"))

import secret  # noqa: E402

# Logs every call (argv and folder) to $FAKE_LOG; logged in while $FAKE_DIR/session exists.
FAKE = textwrap.dedent('''\
    #!{python}
    import json, os, sys
    fake = os.environ["FAKE_DIR"]
    args = sys.argv[1:]
    with open(os.path.join(fake, "log"), "a") as fh:
        fh.write(json.dumps({{"argv": args, "cwd": os.getcwd()}}) + "\\n")
    logged_in = os.path.exists(os.path.join(fake, "session"))
    if args[:2] == ["login", "status"]:
        print(json.dumps({{"sessions": [{{"status": "authenticated"}}] if logged_in else []}}))
        sys.exit(0)
    if args[:2] == ["secrets", "get"]:
        if not logged_in:
            print("error: you must be logged in", file=sys.stderr); sys.exit(1)
        name = args[2]
        if name == "MISSING":
            print("error: secret MISSING not found", file=sys.stderr); sys.exit(1)
        env = args[args.index("--env") + 1] if "--env" in args else "dev"
        print(f"value-of-{{name}}-{{env}}-{{args[args.index('--path') + 1]}}")
        sys.exit(0)
    if args[:1] == ["run"]:
        cmd = args[args.index("--") + 1:]
        os.execvpe(cmd[0], cmd, dict(os.environ, INJECTED="from-fake"))
    print("fake infisical: unexpected " + " ".join(args), file=sys.stderr)
    sys.exit(2)
''')


class SecretTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.home, self.fake, self.project = base / "repo", base / "fake", base / "project"
        for d in (self.home, self.fake / "bin", self.project):
            d.mkdir(parents=True)
        for rel in ("core/bin/secret.py", "core/lib/secret.py", "core/lib/flat_toml.py", "core/lib/watch.py",
                    "core/lib/instance.py", "core/lib/paths.py"):
            (self.home / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / rel, self.home / rel)
        tool = self.fake / "bin" / "infisical"
        tool.write_text(FAKE.format(python=sys.executable))
        tool.chmod(0o755)
        self.env = dict(os.environ, FAKE_DIR=str(self.fake), MANAGER_HOME=str(self.home),
                        PATH=f"{self.fake / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}")
        self.saved = dict(os.environ)
        os.environ.update(self.env)
        self.configure()

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self.saved)
        self.tmp.cleanup()

    def configure(self, **fields: str) -> None:
        values = {"provider": "infisical", "host": "https://secrets.example.com",
                  "project_dir": str(self.project), "env": "prod", "access": "owner-session",
                  "login": "infisical login --domain https://secrets.example.com"}
        values.update(fields)
        (self.home / "manager.toml").write_text(
            "[secrets]\n" + "".join(f'{k} = "{v}"\n' for k, v in values.items()))

    def log_in(self) -> None:
        (self.fake / "session").write_text("")

    def calls(self) -> list:
        log = self.fake / "log"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def inbox(self) -> list:
        return [json.loads(p.read_text()) for p in sorted((self.home / ".signals" / "inbox").glob("*.json"))]

    def cli(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(self.home / "core/bin/secret.py"), *args],
                              capture_output=True, text=True, timeout=30, env=self.env, cwd=self.fake)

    def test_get_prints_only_the_value(self) -> None:
        self.log_in()
        r = self.cli("get", "MAIL_PASSWORD")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "value-of-MAIL_PASSWORD-prod-/", ""))
        call = self.calls()[-1]
        self.assertEqual(call["argv"], ["secrets", "get", "MAIL_PASSWORD", "--plain", "--silent", "--path", "/",
                                        "--env", "prod", "--domain", "https://secrets.example.com"])
        self.assertEqual(os.path.realpath(call["cwd"]), os.path.realpath(self.project))
        r = self.cli("get", "API_KEY", "--path", "/mail", "--env", "dev")
        self.assertEqual(r.stdout, "value-of-API_KEY-dev-/mail")
        self.assertEqual(self.inbox(), [])
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), ["core", "manager.toml"])  # no files

    def test_importable_for_sources(self) -> None:
        self.log_in()
        self.assertEqual(secret.get("TOKEN", home=self.home), "value-of-TOKEN-prod-/")

    def test_no_session_tells_the_manager_once(self) -> None:
        r = self.cli("get", "MAIL_PASSWORD")
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("no infisical login session", r.stderr)
        self.assertIn("command-for-owner pane with `infisical login --domain https://secrets.example.com`", r.stderr)
        self.assertEqual(len(r.stderr.strip().splitlines()), 1)
        [line] = self.inbox()
        self.assertEqual((line["kind"], line["level"]), ("secrets_no_session", "important"))
        self.assertIn("MAIL_PASSWORD could not be read", line["text"])
        self.assertIn("infisical login", line["action"])
        with self.assertRaises(secret.NoSession):
            secret.get("OTHER", home=self.home)
        self.assertEqual(len(self.inbox()), 1)                 # one line per outage
        self.log_in()
        self.assertEqual(self.cli("get", "X").returncode, 0)   # a session works again...
        (self.fake / "session").unlink()
        self.cli("get", "X")
        self.assertEqual(len(self.inbox()), 2)                 # ...so the next outage is a new line

    def test_a_missing_secret_is_not_a_session_problem(self) -> None:
        self.log_in()
        r = self.cli("get", "MISSING")
        self.assertEqual(r.returncode, 1)
        self.assertIn("could not read MISSING (exit 1): error: secret MISSING not found", r.stderr)
        self.assertEqual(self.inbox(), [])

    def test_session(self) -> None:
        r = self.cli("session")
        self.assertEqual(r.returncode, 1)
        self.assertEqual([s["kind"] for s in self.inbox()], ["secrets_no_session"])
        self.log_in()
        r = self.cli("session")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("infisical session ok", r.stdout)
        self.assertEqual(self.calls()[-1]["argv"], ["login", "status", "--json", "--silent",
                                                    "--domain", "https://secrets.example.com"])

    def test_run_wraps_the_command(self) -> None:
        self.log_in()
        r = self.cli("run", "--env", "staging", "--", sys.executable, "-c",
                     "import os; print(os.environ['INJECTED'], os.getcwd())")
        self.assertEqual(r.returncode, 0, r.stderr)
        injected, cwd = r.stdout.split()
        self.assertEqual(injected, "from-fake")
        self.assertEqual(os.path.realpath(cwd), os.path.realpath(self.fake))   # the caller's folder
        argv = self.calls()[-1]["argv"]
        self.assertEqual(argv[:argv.index("--")], ["run", "--silent", "--path", "/", "--env", "staging",
                                                   "--project-config-dir", str(self.project),
                                                   "--domain", "https://secrets.example.com"])
        r = self.cli("run", "--", sys.executable, "-c", "import sys; sys.exit(7)")
        self.assertEqual(r.returncode, 7)                      # the command's own exit code

    def test_run_without_a_session(self) -> None:
        r = self.cli("run", "--", "touch", str(self.fake / "ran"))
        self.assertEqual(r.returncode, 1)
        self.assertFalse((self.fake / "ran").exists())
        self.assertEqual([s["kind"] for s in self.inbox()], ["secrets_no_session"])

    def test_provider_and_not_configured(self) -> None:
        self.assertEqual(self.cli("provider").stdout.strip(), "infisical")
        self.configure(provider="none")
        self.assertEqual(self.cli("provider").returncode, 0)   # "none" is an answer
        r = self.cli("get", "X")
        self.assertEqual(r.returncode, 1)
        self.assertIn("provider = none", r.stderr)
        self.configure(provider="vault")
        self.assertIn("provider must be one of", self.cli("provider").stderr)
        (self.home / "manager.toml").unlink()
        r = self.cli("provider")
        self.assertEqual(r.returncode, 1)
        self.assertIn("secrets-manager ask", r.stderr)
        self.assertEqual(self.inbox(), [])

    def test_the_other_providers_map_to_their_clis(self) -> None:
        cfg = {"provider": "doppler", "host": "", "project_dir": "/p", "env": "prd",
               "access": "owner-session", "login": "doppler login"}
        with self.assertRaises(secret.SecretError):            # /p doesn't exist
            secret.get_command(cfg, "A")
        cfg["project_dir"] = str(self.project)
        self.assertEqual(secret.get_command(cfg, "A")[0],
                         ["doppler", "secrets", "get", "A", "--plain", "--config", "prd", "--scope", str(self.project)])
        self.assertEqual(secret.run_command(cfg, ["make"]),
                         ["doppler", "run", "--config", "prd", "--scope", str(self.project), "--", "make"])
        op = dict(cfg, provider="1password", env="Work", host="my.1password.com")
        self.assertEqual(secret.get_command(op, "Mail")[0],
                         ["op", "read", "--no-newline", "op://Work/Mail/password", "--account", "my.1password.com"])
        self.assertEqual(secret.get_command(op, "op://V/I/f")[0][3], "op://V/I/f")
        self.assertEqual(secret.session_command(op)[0], ["op", "whoami", "--account", "my.1password.com"])
        bw = dict(cfg, provider="bitwarden")
        self.assertEqual(secret.get_command(bw, "Mail")[0], ["bw", "get", "password", "Mail"])
        with self.assertRaises(secret.SecretError):
            secret.run_command(bw, ["make"])

    def test_the_template_reads(self) -> None:
        text = (ROOT / "core" / "templates" / "manager.toml").read_text()
        filled = text.replace("{{provider}}", "infisical").replace("{{host}}", "")
        filled = filled.replace("{{project_dir}}", str(self.project)).replace("{{env}}", "prod")
        (self.home / "manager.toml").write_text(filled.replace("{{login}}", "infisical login"))
        cfg = secret.config(self.home)
        self.assertEqual((cfg["provider"], cfg["access"], cfg["login"]), ("infisical", "owner-session", "infisical login"))


if __name__ == "__main__":
    unittest.main()
