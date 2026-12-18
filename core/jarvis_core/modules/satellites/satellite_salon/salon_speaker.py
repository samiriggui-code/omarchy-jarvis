"""Pousse le TTS vers le satellite salon (Pi) — enceintes jack.

Le Core reste en loopback WS ; le Pi n'a pas besoin de se connecter en WebSocket.
Après chaque `tts_audio` diffusé, on POST le WAV vers `JARVIS_SALON_SPEAKER_URL`
si défini. Échec = log, jamais bloquant (le salon ne doit pas casser le Core).
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
from typing import Any
from urllib import error, request

logger = logging.getLogger("jarvis.salon_speaker")

DEFAULT_TIMEOUT_S = 8.0       # en plus de la durée de la phrase : le Pi ne répond qu'APRÈS l'avoir jouée


def _delai(payload: dict[str, Any]) -> float:
    """Le Pi répond à la fin de la lecture : attendre la durée du son (WAV 16 bits ≈ 32 à 48 ko/s) + une marge.
    Avec 8 s fixes, toute phrase de plus de 8 s finissait en « salon lecture échouée · timed out » alors qu'elle
    avait été dite (relevé par le diagnostic le 14/10)."""
    try:
        octets = int(payload.get("bytes") or len(base64.b64decode(payload.get("audio_b64") or "")))
    except (TypeError, ValueError):
        octets = 0
    return DEFAULT_TIMEOUT_S + min(120.0, octets / 32000)


def salon_speaker_url() -> str | None:
    raw = (os.environ.get("JARVIS_SALON_SPEAKER_URL") or "").strip().rstrip("/")
    return raw or None


def _base(device_id: str | None) -> str | None:
    """La bouche du satellite : d'abord ce que le registre sait de cet appareil (routage par pièce, 14/10), sinon
    l'ancienne configuration du salon."""
    if device_id:
        try:
            from jarvis_core.modules.satellites.registre import routage

            reg = routage.registre()
            dev = reg.get_device(device_id) if reg is not None else None
            if dev is not None and (u := routage.url(dev, "audio.output")):
                return u
        except Exception:  # noqa: BLE001
            logger.debug("routage de la bouche indisponible", exc_info=True)
    return salon_speaker_url()


async def push_tts_to_salon(payload: dict[str, Any], device_id: str | None = None) -> bool:
    """Envoie `audio_b64` au satellite `device_id` (le Pi du salon par défaut). True si HTTP 2xx."""
    from jarvis_core.modules.satellites.android import tablette

    if tablette.connectee(device_id):              # la tablette murale : la voix part sur son WebSocket
        return await tablette.envoyer_voix(str(device_id), payload) if payload.get("type") == "tts_audio" else False
    base = _base(device_id)
    if not base:
        return False
    if payload.get("type") != "tts_audio":
        return False
    b64 = payload.get("audio_b64")
    if not b64:
        return False

    url = f"{base}/v1/play.json"
    body = json.dumps({"audio_b64": b64, "text": payload.get("text") or ""}).encode("utf-8")

    headers = {"Content-Type": "application/json"}
    token = (os.environ.get("JARVIS_SALON_TOKEN") or "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"

    def _post() -> bool:
        req = request.Request(
            url,
            data=body,
            method="POST",
            headers=headers,
        )
        try:
            with request.urlopen(req, timeout=_delai(payload)) as resp:
                ok = 200 <= getattr(resp, "status", 200) < 300
                if ok:
                    logger.info("salon · WAV poussé (%s o)", payload.get("bytes") or "?")
                return ok
        except error.URLError as exc:
            logger.warning("salon injoignable · %s — %s", url, exc)
            return False
        except Exception as exc:  # noqa: BLE001
            logger.warning("salon lecture échouée · %s", exc)
            return False

    return await asyncio.to_thread(_post)
