"""OpenAI's audio API, over HTTPS only: a recording to text, a reply to speech.

The key goes only into the request's Authorization header. A refused key's message from OpenAI is
never shown (it quotes part of the key), and anything that looks like a key is cut from the others.
"""

from __future__ import annotations

import http.client
import json
import re
import uuid

from chat.voice import KEY, KeyRefusedError, VoiceError

HOST = "api.openai.com"
TRANSCRIBE = "/v1/audio/transcriptions"
SPEECH = "/v1/audio/speech"
TRANSCRIBE_MODEL = "gpt-4o-transcribe"
SPEECH_MODEL = "gpt-4o-mini-tts"
SPEECH_VOICE = "alloy"
TIMEOUT = 60  # seconds for one call
KEY_REFUSED = (401, 403)
TOO_MANY = 429
SERVER = 500
REDIRECT = 300
_SECRET = re.compile(r"sk-[A-Za-z0-9_\-*.]+")


def scrub(text: str, limit: int = 200) -> str:
    """Text with anything that looks like an OpenAI key cut out, and shortened."""
    return _SECRET.sub("sk-…", text)[:limit]


def refused(status: int, body: bytes) -> VoiceError:
    """What a refusal means, in plain words."""
    if status in KEY_REFUSED:
        return KeyRefusedError(f"OpenAI refused the voice key (HTTP {status}): check {KEY} in your secrets manager")
    if status == TOO_MANY:
        return VoiceError("OpenAI says too many requests, or the key's account is out of credit (HTTP 429)")
    if status >= SERVER:
        return VoiceError(f"OpenAI's API is down (HTTP {status}): try again in a moment")
    try:
        message = str(json.loads(body.decode("utf-8", "replace"))["error"]["message"])
    except (ValueError, KeyError, TypeError):
        message = ""
    return VoiceError(f"OpenAI refused the request (HTTP {status})" + (f": {scrub(message)}" if message else ""))


def post(path: str, key: str, body: bytes, content_type: str) -> bytes:
    """POST to OpenAI's API; the answer's body, or a VoiceError."""
    conn = http.client.HTTPSConnection(HOST, timeout=TIMEOUT)
    try:
        conn.request("POST", path, body=body, headers={"Authorization": f"Bearer {key}", "Content-Type": content_type})
        response = conn.getresponse()
        data = response.read()
    except (OSError, http.client.HTTPException) as exc:
        raise VoiceError(f"OpenAI's API can't be reached: {scrub(str(exc) or type(exc).__name__, 160)}") from None
    finally:
        conn.close()
    if response.status >= REDIRECT:
        raise refused(response.status, data)
    return data


def _multipart(fields: dict[str, str], filename: str, data: bytes, mime: str) -> tuple[bytes, str]:
    boundary = f"cos-voice-{uuid.uuid4().hex}"
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items()
    ]
    head = f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
    head += f"Content-Type: {mime}\r\n\r\n"
    parts.append(head.encode() + data + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def transcribe(audio: bytes, key: str) -> str:
    """The words in a WAV, in the language spoken (no language is named: it is detected)."""
    body, content_type = _multipart(
        {"model": TRANSCRIBE_MODEL, "response_format": "json"}, "audio.wav", audio, "audio/wav"
    )
    raw = post(TRANSCRIBE, key, body, content_type)
    try:
        return str(json.loads(raw.decode("utf-8"))["text"]).strip()
    except (ValueError, KeyError, TypeError):
        raise VoiceError("OpenAI's answer had no text in it") from None


def speech(text: str, key: str) -> bytes:
    """A WAV of `text` read aloud."""
    body = json.dumps({"model": SPEECH_MODEL, "voice": SPEECH_VOICE, "input": text, "response_format": "wav"})
    return post(SPEECH, key, body.encode("utf-8"), "application/json")
