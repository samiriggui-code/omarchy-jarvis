"""Transcription ElevenLabs (Scribe) — WAV 16 kHz mono → texte."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import urllib.request
import uuid

logger = logging.getLogger("jarvis.desktop.stt")

_URL = "https://api.elevenlabs.io/v1/speech-to-text"


def _multipart(fields: dict[str, str], file_bytes: bytes, filename: str) -> tuple[bytes, str]:
    boundary = f"----jarvis{uuid.uuid4().hex}"
    parts: list[bytes] = []
    for k, v in fields.items():
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
        )
    parts.append(
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            "Content-Type: audio/wav\r\n\r\n"
        ).encode()
        + file_bytes
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def _post(wav: bytes, key: str, language: str | None) -> str:
    fields = {"model_id": os.environ.get("JARVIS_STT_MODEL", "scribe_v1"), "tag_audio_events": "false"}
    if language:
        fields["language_code"] = language
    body, ctype = _multipart(fields, wav, "utterance.wav")
    req = urllib.request.Request(
        _URL, data=body, method="POST", headers={"xi-api-key": key, "Content-Type": ctype}
    )
    with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
        data = json.loads(resp.read().decode())
    return str(data.get("text") or "").strip()


async def transcribe(wav: bytes, language: str | None = "fr") -> str:
    from ..connexions.elevenlabs.client import _read_key

    key = _read_key()
    if not key:
        raise RuntimeError("ELEVENLABS_API_KEY absent")
    from jarvis_core.socle.langue.lang import english

    if english():
        language = None            # Friday : on parle anglais (ou français) — langue détectée automatiquement
    return await asyncio.to_thread(_post, wav, key, language)
