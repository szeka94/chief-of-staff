#!/usr/bin/env python3
"""Read a secret from the owner's secrets manager (manager.toml [secrets]; the details and the
providers are in core/lib/secret.py).

    secret.py get NAME [--path P] [--env E]    NAME's value on stdout, for the calling process only:
                                               VAR="$(python3 core/bin/secret.py get NAME)"
    secret.py run [--path P] [--env E] -- <command> [args…]
                                               runs the command with the secrets in its environment
                                               (infisical run / op run / doppler run)
    secret.py session                          exit 0 when there is a login session
    secret.py provider                         the provider manager.toml records; exit 1 if none is

Never print a value into chat, a log or a file. With no login session it drops a
`secrets_no_session` signal for the manager, says so on stderr, and exits 1.
The repo is found from this file's place (or $MANAGER_HOME), like core/bin/signals.py.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

HOME = Path(os.environ.get("MANAGER_HOME") or Path(os.path.abspath(__file__)).parents[2])
sys.path.insert(0, str(HOME / "core" / "lib"))

from secret import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(home=HOME))
