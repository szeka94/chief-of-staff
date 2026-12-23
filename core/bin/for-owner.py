#!/usr/bin/env python3
"""Run one command for the owner and tell the manager how it went (the command-for-owner skill's pane).

    for-owner.py [--home <dir>] --open '<command>'   open beside the calling manager
    for-owner.py [--home <dir>] '<command>'          run inside the owner pane
    for-owner.py --help             this text; writes nothing

Shows the command and waits for Enter on the terminal (Ctrl+C or Ctrl+D: it is not run). Runs it
with bash in a pseudo-terminal, so prompts, passwords and colours work as usual. Then, whatever
happened (ran, failed, cancelled, the pane closed, this script broke):
  - prints the outcome in the pane;
  - writes the record to .signals/for-owner/<id>.txt: the command, start and end, whether it ran
    (and if not, why), the exit code, the last 20 lines of output; secret-looking values in the
    command and the output are redacted;
  - drops an `owner_command` signal in the watch's inbox, so the manager wakes within a minute;
and leaves the owner on an interactive shell.

The result goes to the home that opened the pane: `--home <dir>` first (the skill always passes it,
because a new pane does not inherit the session's environment), then $MANAGER_HOME, then the home
this file was called through (an initiative manager's `core` link is not followed to the manager's).
"""

from __future__ import annotations

import datetime
import fcntl
import os
import pty
import re
import select
import signal
import sys
import termios
import time
import tty
from importlib import import_module
from pathlib import Path
from typing import List, Optional, Tuple



def split_home(argv: List[str]) -> Tuple[str, List[str]]:
    """(`--home`'s value or "", argv without it). Only a leading `--home <dir>` or `--home=<dir>`."""
    if len(argv) > 2 and argv[1] == "--home":
        return argv[2], [argv[0], *argv[3:]]
    if len(argv) > 1 and argv[1].startswith("--home="):
        return argv[1][len("--home="):], [argv[0], *argv[2:]]
    return "", list(argv)


if __name__ == "__main__" and split_home(sys.argv)[1][1:] in (["--help"], ["-h"]):
    print(__doc__.strip())  # never the owner's command; and before anything loads from a home
    sys.exit(0)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import paths
from watch import IMPORTANT, Signal, drop  # noqa: E402

TAIL_LINES = 20
KEEP_BYTES = 64 * 1024   # output kept in memory for the tail
SHOW_COMMAND = 80        # characters of the command quoted in the signal line

ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-Z\\-_]")
SECRETS = [
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]+"), r"\1 <redacted>"),
    # key=value or key: value, for the usual secret-bearing names: keep the key, drop the value
    (re.compile(r"(?i)\b([\w.-]*(?:passw(?:or)?d|passphrase|secret|token|api[_-]?key|credential"
                r"|authorization)[\w.-]*\s*[:=]\s*)(\S+)"), r"\1<redacted>"),
    (re.compile(r"(://)[^/\s:@]+:[^/\s@]+@"), r"\1<redacted>@"),                    # user:pass@host
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*", re.S), "<redacted private key>"),
    (re.compile(r"\b(?=[\w-]*\d)(?=[\w-]*[A-Za-z])[\w-]{32,}"), "<redacted>"),       # long opaque strings
]


class Closed(Exception):
    """The pane was closed (SIGHUP) or the runner was told to stop (SIGTERM)."""


def _closed(signum, _frame):
    raise Closed(signal.Signals(signum).name)


def redact(text: str) -> str:
    for pattern, replacement in SECRETS:
        text = pattern.sub(replacement, text)
    return text


def tail(raw: bytes, lines: int = TAIL_LINES) -> List[str]:
    """The last lines as the owner saw them: escapes stripped, progress (\\r) overwritten, redacted."""
    text = ANSI.sub("", raw.decode("utf-8", "replace"))
    shown = [line.rsplit("\r", 1)[-1].rstrip() for line in text.replace("\r\n", "\n").split("\n")]
    shown = [line for line in shown if line.strip()]
    return redact("\n".join(shown[-lines:])).split("\n") if shown else []


def ask(tty_fd: int) -> Optional[str]:
    """Wait for Enter. None when it's given; otherwise why the command will not run."""
    termios.tcflush(tty_fd, termios.TCIFLUSH)  # a key pressed before the prompt never runs it unseen
    os.write(tty_fd, b"Press Enter to run it (Ctrl+C to cancel) ")
    try:
        line = os.read(tty_fd, 4096)  # the terminal is in line mode: one read is one line
    except KeyboardInterrupt:
        return "cancelled with Ctrl+C"
    except Closed as why:
        return f"the pane was closed before Enter ({why})"
    return None if line else "the terminal sent end-of-input (Ctrl+D) before Enter"


def run(command: str, tty_fd: int) -> Tuple[Optional[int], bytes, str]:
    """Run it in a pseudo-terminal, echoing everything; (exit code, last output, note)."""
    size = fcntl.ioctl(tty_fd, termios.TIOCGWINSZ, b"\0" * 8)
    pid, master = pty.fork()
    if pid == 0:  # the command: its own terminal, the pane's size
        try:
            fcntl.ioctl(0, termios.TIOCSWINSZ, size)
            os.execvp("bash", ["bash", "-c", command, "for-owner"])
        except OSError as exc:
            os.write(2, f"for-owner: could not start bash: {exc}\r\n".encode())
        os._exit(127)

    saved = termios.tcgetattr(tty_fd)
    tty.setraw(tty_fd)
    out, note, status, inputs = bytearray(), "", 0, [master, tty_fd]
    try:
        while True:
            ready, _, _ = select.select(inputs, [], [], 0.5)
            if master in ready:
                try:
                    data = os.read(master, 4096)
                except OSError:  # Linux: EIO once the command's side is closed
                    data = b""
                if not data:
                    break
                os.write(sys.stdout.fileno(), data)
                out += data
                del out[:-KEEP_BYTES]
            if tty_fd in ready:
                data = os.read(tty_fd, 1024)
                if data:
                    os.write(master, data)
                else:
                    inputs.remove(tty_fd)
            if not ready:
                done, status = os.waitpid(pid, os.WNOHANG)
                if done:  # it exited, but something it started still holds its terminal open
                    pid = 0
                    break
    except Closed as why:
        note = f"the pane was closed while it ran ({why})"
        os.kill(pid, signal.SIGHUP)
    finally:
        try:
            termios.tcsetattr(tty_fd, termios.TCSAFLUSH, saved)
        except termios.error:
            pass
        os.close(master)
    if pid:
        _, status = os.waitpid(pid, 0)
    return os.waitstatus_to_exitcode(status), bytes(out), note


def describe(command: str, ran: bool, code: Optional[int], seconds: float, why: str,
             last: List[str], record: str) -> Signal:
    """The one line the manager wakes to."""
    command = redact(command)  # the skill keeps secrets out of commands; this is the backstop
    shown = command if len(command) <= SHOW_COMMAND else command[: SHOW_COMMAND - 1] + "…"
    if not ran:
        text = f"`{shown}` was not run: {why}"
    else:
        if code is None:
            ended = "no exit code"
        elif code < 0:
            ended = f"killed by signal {-code}"
        else:
            ended = "exit 0" if code == 0 else f"FAILED, exit {code}"
        text = f"ran `{shown}`: {ended} after {seconds:.0f} s"
        if why:
            text += f"; {why}"
        if last:
            text += f"; last line: {last[-1]}"
    action = f"read {record}, check it did what was needed, tell the owner, close the pane"
    return Signal("owner_command", text, action, level=IMPORTANT, within=0)  # the owner is waiting


def write_record(path: Path, command: str, started: str, ended: str, ran: bool, why: str,
                 code: Optional[int], last: List[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"command: {redact(command)}", f"started: {started}", f"ended:   {ended}",
             f"ran:     {'yes' if ran else 'no'}" + (f" ({why})" if why else ""),
             f"exit:    {code if ran else '-'}",
             f"--- last {TAIL_LINES} lines of output (secret-looking values redacted) ---", *last]
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def now() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def main(argv: List[str]) -> int:
    explicit, argv = split_home(argv)
    opening = argv[1:2] == ["--open"]
    args = argv[2:] if opening else argv[1:]
    if len(args) != 1 or not args[0].strip():
        print("usage: for-owner.py [--home <dir>] [--open] '<command>'", file=sys.stderr)
        return 2
    home = paths.home(explicit=explicit, called=__file__)
    if opening:
        return import_module("owner_pane").request(
            home.absolute(), args[0], os.environ, sys.stdout, sys.stderr, sleep=time.sleep,
        )
    return run_in_pane(home, args[0])


def run_in_pane(home: Path, command: str) -> int:
    """Wait for Enter and report the outcome to the requesting home."""
    state = home / ".signals"
    name = f"{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}.txt"
    record = state / "for-owner" / name
    started, t0 = now(), time.time()
    ran, code, why, raw = False, None, "", b""
    signal.signal(signal.SIGHUP, _closed)
    signal.signal(signal.SIGTERM, _closed)

    print(f"\nFor you to run:\n\n    {command}\n", flush=True)
    try:
        try:
            tty_fd = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY)
        except OSError as exc:
            why = f"no terminal to read Enter from ({exc.strerror or exc})"
        else:
            why = ask(tty_fd) or ""
            if not why:
                ran = True
                code, raw, why = run(command, tty_fd)
    except Closed as exc:
        why = why or f"the pane was closed ({exc})"
    except Exception as exc:  # noqa: BLE001 - whatever breaks, the manager must still hear of it
        why = f"for-owner.py broke: {exc!r}"

    for sig in (signal.SIGHUP, signal.SIGTERM):  # from here on, finish the record whatever happens
        signal.signal(sig, signal.SIG_IGN)
    last = tail(raw)
    write_record(record, command, started, now(), ran, why, code, last)
    try:
        drop(state, describe(command, ran, code, time.time() - t0, why, last,
                             f".signals/for-owner/{name}"))
        told = "The manager has been told"
    except OSError as exc:
        told = f"Could NOT tell the manager ({exc.strerror or exc}): tell it yourself"
    outcome = f"exit {code}" + (f" ({why})" if why else "") if ran else f"not run: {why}"
    try:
        print(f"\n\n[for-owner] {outcome}. {told}. This pane is a shell now.\n", flush=True)
    except OSError:  # the pane is gone; the record and the signal are what matter
        return 1
    return 0


if __name__ == "__main__":
    status = main(sys.argv)
    if status == 0 and split_home(sys.argv)[1][1:2] != ["--open"] and sys.stdin.isatty():
        signal.signal(signal.SIGHUP, signal.SIG_DFL)
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        shell = os.environ.get("SHELL") or "sh"
        os.execvp(shell, [shell, "-i"])
    sys.exit(status)
