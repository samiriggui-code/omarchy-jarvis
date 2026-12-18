"""Outil `audio_mode` : bascule du son de Jarvis entre le salon (micro de la caméra, enceintes) et le casque Bluetooth.

Le travail est fait par `omarchy/bin/jarvis-audio` (PipeWire/PulseAudio, bluetoothctl) : modes salon, casque (micro et
écouteurs du casque, profil mains libres), casque-ecoute (casque en sortie haute qualité, micro de la caméra), bascule, status,
test. Le micro de Jarvis suit à chaud, sans redémarrage du Core.
"""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _text

_SCRIPT = Path(__file__).resolve().parents[5] / "omarchy/bin/jarvis-audio"


async def _cli(*args: str, timeout: float = 90.0) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(str(_SCRIPT), *args, stdin=asyncio.subprocess.DEVNULL,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        return 124, "le changement de mode audio a dépassé 90 s"
    return proc.returncode or 0, out.decode(errors="replace").strip()[-1500:]


@tool(
    "audio_mode",
    "Le SON de la maison : bascule entre le SALON (micro de la caméra sans écho + enceintes) et le CASQUE Bluetooth. "
    "action casque = micro ET écouteurs du casque (son plus étroit : c'est le profil mains libres) ; casque-ecoute = casque en "
    "sortie seulement (haute qualité), micro de la caméra ; salon = micro de la caméra et enceintes ; bascule = l'autre des deux ; "
    "status = mode actuel, casque connecté ou non, son micro ; test = écoute 2 s le micro (niveau seul, rien n'est enregistré). "
    "Ton propre micro suit tout seul, sans redémarrage. Dis en une phrase le mode obtenu ; au casque, préviens que ta voix "
    "est un peu plus étroite si c'est le mode mains libres.",
    {"type": "object", "properties": {"action": {"type": "string", "enum": ["status", "salon", "casque", "casque-ecoute", "bascule", "test"]}},
     "required": ["action"], "additionalProperties": False},
)
async def audio_mode(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.brain.voix import cue

    action = str(a["action"])
    if action in ("casque", "casque-ecoute"):
        cue("device_connecting")           # « Connexion à l'appareil en cours. »
    elif action == "test":
        cue("mic_test_start")              # « Test du microphone. Parlez normalement. »
        await asyncio.sleep(2.5)           # (la réplique se termine avant la mesure)
    code, out = await _cli(action)
    if action in ("casque", "casque-ecoute"):
        cue("device_connected" if code == 0 else "device_unavailable")
    elif action == "test":
        cue("mic_failed" if code != 0 else "mic_too_low" if "silencieux" in out else "mic_test_ok")
    return _text(out or "terminé", error=code != 0)


AUDIO_TOOLS = [audio_mode]

__all__ = ["AUDIO_TOOLS"]
