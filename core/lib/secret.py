"""Secrets for the manager and its agents, read from the owner's secrets manager.

Which one, and how, is recorded in the fork's `manager.toml` (git-tracked, value-free; the template
is core/templates/manager.toml):

    [secrets]
    provider    = "infisical"        # infisical | 1password | doppler | bitwarden | none
    host        = ""                 # a self-hosted or regional server; "" for the provider's cloud
    project_dir = "~/somewhere"      # the folder the provider's CLI is linked from
    env         = "prod"             # the environment read by default (1password: the vault)
    access      = "owner-session"    # or "machine-identity" (a token in the environment)
    login       = "infisical login"  # what the owner runs when there is no session

The CLI is core/bin/secret.py (`get`, `run`, `session`, `provider`). From a source or another
script, with core/lib on sys.path (a source has it):

    from secret import get
    password = get("MAIL_PASSWORD")             # raises NoSession, NotConfigured or SecretError

The rules, for every caller:
  - A value goes only to the calling process: `VAR="$(python3 core/bin/secret.py get NAME)"`, or
    `secret.py run -- <cmd>`. Never print it, log it, write it to a file, or put it in a signal.
    This module never does: nothing it writes or logs contains a value.
  - With no login session it drops a `secrets_no_session` signal in the watch's inbox at once (one
    per outage, repeated after an hour), so the manager opens a login pane for the owner (the
    ask-owner skill), instead of a source failing three polls before anyone hears.

Providers. Infisical is the tested one: `infisical secrets get NAME --plain --env E --path P`, run
from project_dir (where its `.infisical.json` is), `--domain host` for a self-hosted server,
`infisical run --project-config-dir project_dir`, and `infisical login status --json` for the
session. The others are a reasonable mapping of their CLIs, LESS TESTED:
  - 1password (`op`): NAME is an `op://vault/item/field` reference, or an item in the vault named
    by env, field `password` (or --path FIELD); `op read`, `op run`, `op whoami`; host = --account.
  - doppler: `doppler secrets get NAME --plain --config env --scope project_dir` (--path P picks
    the Doppler project), `doppler run`, `doppler me`; host = --api-host.
  - bitwarden (`bw`): `bw get password NAME` with BW_SESSION from the environment; `bw status`
    must say unlocked; no `run` (Bitwarden's CLI has none). host is set once with `bw config server`.

Python 3.9+, standard library only.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Optional, Tuple

from flat_toml import loads
from watch import IMPORTANT, Signal, drop

PROVIDERS = ("infisical", "1password", "doppler", "bitwarden", "none")
LOGIN = {"infisical": "infisical login", "1password": "op signin", "doppler": "doppler login",
         "bitwarden": "bw login"}
READ_TIMEOUT = 30         # seconds for one read
SESSION_TIMEOUT = 20
REPEAT_AFTER = 3600       # seconds before a second secrets_no_session line for the same outage
MARK = "secrets-no-session"   # in .signals/: when the last secrets_no_session line was dropped


class SecretError(RuntimeError):
    """A secret could not be read (the message never holds a value)."""


class NotConfigured(SecretError):
    """manager.toml has no [secrets] provider (or says none)."""


class NoSession(SecretError):
    """The provider has no login session; the manager has been told."""


def default_home() -> Path:
    return Path(os.environ.get("MANAGER_HOME") or Path(os.path.abspath(__file__)).parents[2])


def config(home: Optional[Path] = None) -> dict:
    """manager.toml's [secrets], with defaults filled; raises NotConfigured when there is none."""
    path = (home or default_home()) / "manager.toml"
    if not path.exists():
        raise NotConfigured(f"no {path.name}: the secrets manager isn't recorded yet "
                            "(the secrets-manager ask; template: core/templates/manager.toml)")
    try:
        secrets = loads(path.read_text(encoding="utf-8")).get("secrets")
    except ValueError as exc:
        raise NotConfigured(f"{path.name}: {exc}") from None
    if not isinstance(secrets, dict) or not str(secrets.get("provider", "")).strip():
        raise NotConfigured(f"{path.name} has no [secrets] provider")
    cfg = {key: str(secrets.get(key, "") or "").strip()
           for key in ("provider", "host", "project_dir", "env", "access", "login")}
    if cfg["provider"] not in PROVIDERS:
        raise NotConfigured(f"{path.name}: provider must be one of {', '.join(PROVIDERS)}, "
                            f"not {cfg['provider']!r}")
    cfg["access"] = cfg["access"] or "owner-session"
    cfg["login"] = cfg["login"] or LOGIN.get(cfg["provider"], "")
    cfg["project_dir"] = os.path.expanduser(cfg["project_dir"]) if cfg["project_dir"] else ""
    return cfg


# --- what each provider's CLI is asked -----------------------------------------------------------
def _usable(cfg: dict) -> None:
    if cfg["provider"] == "none":
        raise NotConfigured("manager.toml says provider = none: there is no secrets manager to read from")
    if cfg["project_dir"] and not os.path.isdir(cfg["project_dir"]):
        raise SecretError(f"manager.toml's project_dir {cfg['project_dir']} is not a folder")


def get_command(cfg: dict, name: str, path: Optional[str] = None,
                env: Optional[str] = None) -> Tuple[List[str], Optional[str]]:
    """(argv, the folder to run it in) that prints NAME's value."""
    _usable(cfg)
    env = cfg["env"] if env is None else env
    cwd = cfg["project_dir"] or None
    p, host = cfg["provider"], cfg["host"]
    if p == "infisical":
        argv = ["infisical", "secrets", "get", name, "--plain", "--silent", "--path", path or "/"]
        argv += ["--env", env] if env else []
        return argv + (["--domain", host] if host else []), cwd
    if p == "1password":
        ref = name if name.startswith("op://") else f"op://{env}/{name}/{(path or '').strip('/') or 'password'}"
        if not name.startswith("op://") and not env:
            raise SecretError("1password: give an op:// reference, or set env (the vault) in manager.toml")
        return ["op", "read", "--no-newline", ref] + (["--account", host] if host else []), cwd
    if p == "doppler":
        argv = ["doppler", "secrets", "get", name, "--plain"]
        argv += ["--config", env] if env else []
        argv += ["--project", path.strip("/")] if path and path.strip("/") else []
        argv += ["--scope", cfg["project_dir"]] if cfg["project_dir"] else []
        return argv + (["--api-host", host] if host else []), cwd
    if p == "bitwarden":
        if path:
            raise SecretError("bitwarden: --path is not supported; NAME is the item's name or id")
        return ["bw", "get", "password", name], cwd
    raise NotConfigured(f"unknown provider {p!r}")


def run_command(cfg: dict, command: List[str], path: Optional[str] = None,
                env: Optional[str] = None) -> List[str]:
    """argv that runs `command` with the secrets in its environment (in the caller's folder)."""
    _usable(cfg)
    if not command:
        raise SecretError("nothing to run: secret.py run -- <command>")
    env = cfg["env"] if env is None else env
    p, host = cfg["provider"], cfg["host"]
    if p == "infisical":
        argv = ["infisical", "run", "--silent", "--path", path or "/"]
        argv += ["--env", env] if env else []
        argv += ["--project-config-dir", cfg["project_dir"]] if cfg["project_dir"] else []
        argv += ["--domain", host] if host else []
    elif p == "1password":
        argv = ["op", "run"] + (["--account", host] if host else [])
    elif p == "doppler":
        argv = ["doppler", "run"] + (["--config", env] if env else [])
        argv += ["--project", path.strip("/")] if path and path.strip("/") else []
        argv += ["--scope", cfg["project_dir"]] if cfg["project_dir"] else []
        argv += ["--api-host", host] if host else []
    else:
        raise SecretError(f"{p}: `run` is not supported; read each value with `get` instead")
    return argv + ["--", *command]


def session_command(cfg: dict) -> Tuple[List[str], Optional[str]]:
    _usable(cfg)
    p, host = cfg["provider"], cfg["host"]
    if p == "infisical":
        return ["infisical", "login", "status", "--json", "--silent"] + (["--domain", host] if host else []), None
    if p == "1password":
        return ["op", "whoami"] + (["--account", host] if host else []), None
    if p == "doppler":
        return ["doppler", "me"] + (["--scope", cfg["project_dir"]] if cfg["project_dir"] else []), None
    return ["bw", "status"], None


def session_ok(cfg: dict) -> bool:
    """True when the provider has a working login (its output, which may name the account, is
    read here and never shown)."""
    argv, cwd = session_command(cfg)
    try:
        r = subprocess.run(argv, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=SESSION_TIMEOUT)
    except FileNotFoundError:
        raise SecretError(f"{argv[0]} is not installed (manager.toml says provider = {cfg['provider']})") from None
    except subprocess.TimeoutExpired:
        return False
    if cfg["provider"] in ("infisical", "bitwarden"):
        try:
            data = json.loads(r.stdout)
        except ValueError:
            return r.returncode == 0 and cfg["provider"] == "infisical"
        if cfg["provider"] == "bitwarden":
            return isinstance(data, dict) and data.get("status") == "unlocked"
        sessions = data.get("sessions", []) if isinstance(data, dict) else []
        return any(isinstance(s, dict) and s.get("status") == "authenticated" for s in sessions)
    return r.returncode == 0


# --- no session: tell the manager at once --------------------------------------------------------
def no_session(cfg: dict, need: str, home: Optional[Path] = None) -> NoSession:
    """Drop one secrets_no_session line (unless one went out in the last hour); the error to raise."""
    home = home or default_home()
    state = home / ".signals"
    mark = state / MARK
    login = cfg["login"] or "the provider's login"
    told = "the manager has been told"
    try:
        if not mark.exists() or time.time() - mark.stat().st_mtime > REPEAT_AFTER:
            how = ("its machine-identity token is missing or expired"
                   if cfg["access"] == "machine-identity" else "no login session")
            drop(state, Signal(
                "secrets_no_session", f"{cfg['provider']}: {how}; {need} could not be read",
                f"open a command-for-owner pane with `{login}` (the ask-owner skill), then retry",
                level=IMPORTANT))
            state.mkdir(parents=True, exist_ok=True)
            mark.write_text(f"{time.time():.0f}\n", encoding="utf-8")
    except OSError as exc:
        told = f"the manager could NOT be told ({exc.strerror or exc})"
    return NoSession(f"no {cfg['provider']} login session ({told}). Manager: open a "
                     f"command-for-owner pane with `{login}` for the owner.")


def _session_works(home: Optional[Path]) -> None:
    try:
        ((home or default_home()) / ".signals" / MARK).unlink()
    except FileNotFoundError:
        pass


# --- the calls -----------------------------------------------------------------------------------
def get(name: str, path: Optional[str] = None, env: Optional[str] = None,
        home: Optional[Path] = None) -> str:
    """NAME's value. Raises NotConfigured, NoSession (after telling the manager) or SecretError."""
    cfg = config(home)
    argv, cwd = get_command(cfg, name, path, env)
    try:
        r = subprocess.run(argv, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=READ_TIMEOUT)
    except FileNotFoundError:
        raise SecretError(f"{argv[0]} is not installed (manager.toml says provider = {cfg['provider']})") from None
    except subprocess.TimeoutExpired:
        raise SecretError(f"{argv[0]} took over {READ_TIMEOUT} s to read {name}") from None
    if r.returncode == 0:
        _session_works(home)
        return r.stdout[:-1] if r.stdout.endswith("\n") else r.stdout
    if not session_ok(cfg):
        raise no_session(cfg, name, home)
    why = next((line.strip() for line in reversed(r.stderr.splitlines()) if line.strip()), "")
    raise SecretError(f"{cfg['provider']} could not read {name} (exit {r.returncode})"
                      + (f": {why[:200]}" if why else ""))


def ensure_session(need: str, home: Optional[Path] = None) -> dict:
    """The config, once there is a working session; raises NoSession (after telling the manager)."""
    cfg = config(home)
    _usable(cfg)
    if not session_ok(cfg):
        raise no_session(cfg, need, home)
    _session_works(home)
    return cfg


def main(argv: Optional[List[str]] = None, home: Optional[Path] = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="secret.py", description="Read a secret from the owner's secrets manager.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("get", help="print NAME's value, for $(…)")
    g.add_argument("name")
    g.add_argument("--path")
    g.add_argument("--env")
    r = sub.add_parser("run", help="run a command with the secrets in its environment")
    r.add_argument("--path")
    r.add_argument("--env")
    r.add_argument("command", nargs=argparse.REMAINDER)
    sub.add_parser("session", help="exit 0 when there is a login session")
    sub.add_parser("provider", help="the provider manager.toml records; exit 1 if none is")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "get":
            sys.stdout.write(get(args.name, args.path, args.env, home))
            sys.stdout.flush()
        elif args.cmd == "run":
            command = args.command[1:] if args.command[:1] == ["--"] else args.command
            cfg = ensure_session(f"`run {' '.join(command)[:60]}`", home)
            full = run_command(cfg, command, args.path, args.env)
            try:
                os.execvp(full[0], full)
            except FileNotFoundError:
                raise SecretError(f"{full[0]} is not installed") from None
        elif args.cmd == "session":
            cfg = ensure_session("a session check", home)
            print(f"secret: {cfg['provider']} session ok ({cfg['access']})")
        elif args.cmd == "provider":
            print(config(home)["provider"])
    except SecretError as exc:
        print(f"secret: {exc}", file=sys.stderr)
        return 1
    return 0
