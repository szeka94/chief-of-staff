"""The voice key, from the owner's secrets manager only: never an argument, a file or a log line."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import secret
from chat.voice import KEY, VoiceError

Read = Callable[..., str]  # secret.get, or a test's stand-in


def _where(name: str) -> tuple[str, str]:
    folder, _, leaf = name.rpartition("/")
    return leaf, folder or "/"


def read(home: Path, key_path: str = "/", fallback: str = "", get: Read | None = None) -> str:
    """KEY in the folder `key_path`, else `fallback` ("/folder/NAME") when one is set."""
    get = get or secret.get
    tries = [(KEY, key_path or "/")] + ([_where(fallback)] if fallback else [])
    why = ""
    for name, folder in tries:
        try:
            value = get(name, path=folder, home=home).strip()
        except secret.NoSession:
            raise VoiceError(
                "the secrets manager needs you to log in first: the manager has been told and will hand you the command"
            ) from None
        except secret.NotConfigured as exc:
            raise VoiceError(f"no secrets manager is set up for the voice key ({exc})") from None
        except secret.SecretError as exc:
            why = str(exc)
            continue
        if value:
            return value
        why = f"{name} is empty"
    raise VoiceError(
        f"no voice key: create {KEY} (an OpenAI API key) in your secrets manager, folder "
        f"{key_path or '/'}" + (f" ({why[:160]})" if why else "")
    )
