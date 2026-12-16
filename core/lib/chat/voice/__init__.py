"""Voice in the chat window: the owner talks instead of typing, and short replies are read aloud.

A Herdr mod can't use a microphone or a speaker, so `chat.py voice` (commands/voice.py) does it here:

    recorder.py     a recorder (pw-record, parecord, arecord or ffmpeg) writes to a private folder
                    until the window ends it; a reaper started with it ends it at MAX_SECONDS
    openai_api.py   the audio to OpenAI's transcription (the language detected), a reply to speech
    speaker.py      a reply played here, until it ends or is hushed
    key.py          the key, from the owner's secrets manager only
    procs.py        the private folder, and the processes voice starts and no longer owns
    clock.py        the machine: the time and the runtime folder

Privacy: audio lives only in a folder of the owner's runtime directory (mode 0700), deleted as soon
as it is read, and on every error; nothing goes anywhere but OpenAI's API, and nothing heard or said
is logged. The key goes only into the request's header.
"""

from __future__ import annotations

KEY = "COS_VOICE_OPENAI_API_KEY"  # the dedicated key's name in the owner's secrets manager
MAX_SECONDS = 180  # a recording stops itself after this
GRACE = 120  # …and is deleted this long after, if nobody collected it
SPEAK_MAX = 600  # characters: longer replies are not read aloud


class VoiceError(RuntimeError):
    """Something the owner should read, in plain words: never a key, never what was said."""


class KeyRefusedError(VoiceError):
    """OpenAI refused the key: it is fetched again next time."""
