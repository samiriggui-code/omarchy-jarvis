"""Outil serveur exposé à l'agent : le ProLiant (Plex) via son iLO (Redfish).

Variables : JARVIS_ILO_URL (adresse de l'iLO, dans .env), JARVIS_ILO_USER,
JARVIS_ILO_PASSWORD. Certificat iLO auto-signé : pas de vérification TLS,
limité à cette adresse du LAN.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import ssl
from typing import Any
from urllib import error, request

from claude_agent_sdk import tool

from jarvis_core.socle.securite import critique
from jarvis_core.socle.securite import owner_gate  # noqa: F401  (owner_gate : jeton commun, voir critique.exiger)

logger = logging.getLogger("jarvis.brain.server")

_SYSTEM = "/redfish/v1/Systems/1/"
_RESET = "/redfish/v1/Systems/1/Actions/ComputerSystem.Reset/"
_THERMAL = "/redfish/v1/Chassis/1/Thermal/"

# Actions vocales → ResetType Redfish (iLO 4). « off » = appui court sur le
# bouton : l'OS s'éteint proprement, jamais de coupure sèche.
_RESET_TYPES = {"on": "On", "off": "PushPowerButton", "restart": "ForceRestart"}


def _text(msg: str, *, error_: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {"content": [{"type": "text", "text": msg}]}
    if error_:
        out["is_error"] = True
    return out


def _call(method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    user = os.environ.get("JARVIS_ILO_USER", "")
    password = os.environ.get("JARVIS_ILO_PASSWORD", "")
    if not (user and password):
        raise RuntimeError("identifiants iLO absents (JARVIS_ILO_USER / JARVIS_ILO_PASSWORD)")
    base = os.environ.get("JARVIS_ILO_URL", "").rstrip("/")
    auth = base64.b64encode(f"{user}:{password}".encode()).decode()
    req = request.Request(
        base + path,
        data=json.dumps(body).encode() if body is not None else None,
        method=method,
        headers={"Authorization": f"Basic {auth}", "Content-Type": "application/json"},
    )
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with request.urlopen(req, timeout=15, context=ctx) as resp:
        raw = resp.read()
    return json.loads(raw) if raw else {}


async def _redfish(method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    try:
        return await asyncio.to_thread(_call, method, path, body)
    except error.HTTPError as exc:
        if exc.code == 401:
            raise RuntimeError("iLO : identifiant ou mot de passe refusé") from exc
        raise RuntimeError(f"iLO : HTTP {exc.code}") from exc
    except error.URLError as exc:
        raise RuntimeError(f"iLO injoignable : {exc.reason}") from exc


_ORDRE = {"on": "l'allumage du serveur Plex (ProLiant, par l'iLO)", "off": "l'extinction du serveur Plex",
          "restart": "le redémarrage forcé du serveur Plex"}


@tool(
    "plex_server",
    "Serveur ProLiant qui héberge Plex, via son iLO. action : status (alimentation, "
    "santé, températures, ventilateurs), on (démarrer), off (extinction propre), "
    "restart (redémarrage forcé). on, off et restart sont critiques : le Core exige le visage du propriétaire "
    "reconnu à la caméra puis son accord (le 1er appel dit quoi faire) ; rappelle ensuite avec les mêmes paramètres.",
    {
        "type": "object",
        "properties": {"action": {"type": "string", "enum": ["status", "on", "off", "restart"]}},
        "required": ["action"],
        "additionalProperties": False,
    },
)
async def plex_server(a: dict[str, Any]) -> dict[str, Any]:
    action = a["action"]
    from jarvis_core.socle.util._proc import _child

    if _child() and action in ("on", "off", "restart"):
        return _text("c'est un enfant qui parle : allumer ou éteindre le serveur attendra papa ou maman.", error_=True)
    try:
        system = await _redfish("GET", _SYSTEM)
        power = system.get("PowerState", "?")
        if action == "status":
            thermal = await _redfish("GET", _THERMAL)
            temps = [
                f"{t.get('Name')} {t.get('ReadingCelsius', t.get('CurrentReading'))}°C"
                for t in thermal.get("Temperatures", [])
                if t.get("ReadingCelsius", t.get("CurrentReading")) and t.get("Status", {}).get("State") == "Enabled"
            ]
            fans = [
                f"{f.get('FanName', f.get('Name'))} {f.get('Reading', f.get('CurrentReading'))}%"
                for f in thermal.get("Fans", [])
            ]
            return _text(json.dumps({
                "modèle": system.get("Model"),
                "alimentation": power,
                "santé": system.get("Status", {}).get("Health"),
                "températures": temps[:8],
                "ventilateurs": fans,
            }, ensure_ascii=False))
        if action == "on" and power == "On":
            return _text("le serveur est déjà allumé")
        if action in ("off", "restart") and power == "Off":
            return _text("le serveur est déjà éteint")
        # Alimentation d'une machine = action critique (§5.3) : visage du propriétaire + son accord, jamais à distance.
        if refus := critique.exiger("plex_server", action, what=_ORDRE.get(action, f"l'ordre « {action} » au serveur Plex")):
            return _text(refus)
        await _redfish("POST", _RESET, {"ResetType": _RESET_TYPES[action]})
    except RuntimeError as exc:
        return _text(str(exc), error_=True)
    logger.info("serveur Plex · %s (était %s)", action, power)
    return _text(f"ordre « {action} » envoyé au serveur (alimentation avant : {power})")


SERVER_TOOLS = [plex_server]

__all__ = ["SERVER_TOOLS"]
