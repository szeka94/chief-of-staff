"""Voice in the chat window: the owner talks instead of typing, and short replies are read aloud.

A Herdr mod can't use a microphone or a speaker, so `chat.py voice` (commands/voice.py) does it here:

    helper.py       one process per home, started with the window: keeps the key in memory, records
                    on `start`, and holds the state the window follows with `wait`
    server.py       how `chat.py voice` reaches the helper: a Unix socket in the private folder
    recorder.py     a recorder (pw-record, parecord, arecord or ffmpeg) piping sound into memory
    realtime.py     the sound to OpenAI's realtime transcription as it is recorded (ws.py, the socket)
    openai_api.py   a whole recording to text when the realtime session fails, a reply to speech
    speaker.py      a reply played here, until it ends or is hushed
    key.py          the key, from the owner's secrets manager only
    procs.py        the private folder, and the processes voice starts and no longer owns
    clock.py        the machine: the time and the runtime folder

Privacy: the microphone is open only between a press and its end; the sound is held in memory, never
written to disk, and goes nowhere but OpenAI's API, as it is recorded. Nothing heard or said is
logged. The key goes only into a request's header.
"""

from __future__ import annotations

KEY = "COS_VOICE_OPENAI_API_KEY"  # the dedicated key's name in the owner's secrets manager
MAX_SECONDS = 180  # a recording stops itself after this
SPEAK_MAX = 600  # characters: longer replies are not read aloud


class VoiceError(RuntimeError):
    """Something the owner should read, in plain words: never a key, never what was said."""


class KeyRefusedError(VoiceError):
    """OpenAI refused the key: it is fetched again next time."""
