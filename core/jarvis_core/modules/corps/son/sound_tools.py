"""Le son du PC : ce qui joue, le faire taire, le volume, le lecteur, la sortie.

Sources vues : la page de l'interface (vidéos YouTube, Plex), la bande-son de Mission
Dev (mpv), les lecteurs MPRIS (navigateur, Spotify…), et tout flux audio PipeWire.
« Arrête la musique » coupe tout ; « d'où vient la musique ? » dit qui joue.

Un seul outil `sound` depuis le 13/10 (CDC §5.5, doublons fusionnés) : il reprend les anciens `volume` (wpctl),
`media` (playerctl) et `audio` (sorties wpctl, bascule omarchy), avec leurs commandes inchangées. Le casque et le
salon restent à `audio_mode`.
"""
from __future__ import annotations

import asyncio
import json
import re
import shutil
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _run, _text

_NAMES = {
    "WebKitWebProcess": "l'interface Jarvis (une vidéo)",
    "mpv": "la bande-son de Mission Dev",
    "chromium": "le navigateur", "chrome": "le navigateur", "firefox": "le navigateur",
    "spotify": "Spotify", "vlc": "VLC", "pw-play": "la voix de Jarvis",
}


async def sources() -> list[str]:
    """Noms lisibles de ce qui produit du son en ce moment (sans la voix de Jarvis)."""
    found: list[str] = []
    code, out = await _run("pw-dump", timeout=8, limit=2_000_000)
    if code == 0:
        try:
            for o in json.loads(out):
                p = (o.get("info") or {}).get("props") or {}
                if p.get("media.class") != "Stream/Output/Audio":
                    continue
                binary = str(p.get("application.process.binary") or p.get("application.name") or "")
                name = next((v for k, v in _NAMES.items() if k.lower() in binary.lower()), binary or "une application")
                if name != "la voix de Jarvis" and name not in found:
                    found.append(name)
        except ValueError:
            pass
    code, out = await _run("playerctl", "-a", "metadata", "--format", "{{playerName}}|{{status}}|{{artist}} {{title}}", timeout=5)
    for line in out.splitlines() if code == 0 else []:
        player, _, rest = line.partition("|")
        status, _, title = rest.partition("|")
        if status == "Playing":
            label = f"{player} ({title.strip()})" if title.strip() else player
            if label not in found:
                found.append(label)
    return found


async def silence() -> list[str]:
    """Coupe tout ce qui joue sur le PC ; rend ce qui a été arrêté."""
    from jarvis_core.brain import mission_launch
    from jarvis_core.socle.util import ui_hook

    before = await sources()
    await mission_launch.music_stop()
    if ui_hook.emit is not None:
        ui_hook.emit({"t": "ui_cmd", "cmd": "silence"})
    await _run("playerctl", "-a", "pause", timeout=5)
    await asyncio.sleep(0.8)
    return before


# Actions de `sound`, par famille (le test _smoke_doublons vérifie que chaque action des anciens outils y est).
ACTIONS_SON = ("sources", "silence", "soundtrack")                           # l'ancien `sound`
ACTIONS_LECTEUR = ("play-pause", "play", "pause", "next", "previous", "status")   # l'ancien `media` (playerctl)
ACTIONS_SORTIE = ("outputs", "switch_output")                               # l'ancien `audio`
ACTIONS = (*ACTIONS_SON, "volume", *ACTIONS_LECTEUR, *ACTIONS_SORTIE)          # volume : l'ancien `volume`


async def _volume(a: dict[str, Any]) -> dict[str, Any]:
    """level = pourcentage absolu, delta = +/- points, mute = vrai/faux (plusieurs à la fois permis) ; rend le volume."""
    sink = "@DEFAULT_AUDIO_SINK@"
    if "mute" in a:
        await _run("wpctl", "set-mute", sink, "1" if a["mute"] else "0")
    if "level" in a:
        await _run("wpctl", "set-volume", sink, f"{int(a['level'])}%")
    elif "delta" in a:
        d = int(a["delta"])
        await _run("wpctl", "set-volume", "-l", "1.0", sink, f"{abs(d)}%{'+' if d >= 0 else '-'}")
    _, out = await _run("wpctl", "get-volume", sink)
    return _text(out.strip())


async def _lecteur(action: str) -> dict[str, Any]:
    if not shutil.which("playerctl"):
        return _text("playerctl n'est pas installé", error=True)
    if action == "status":
        _, out = await _run("playerctl", "metadata", "--format", "{{status}} · {{artist}} — {{title}}")
        return _text(out.strip() or "aucun lecteur actif")
    code, out = await _run("playerctl", action)
    return _text(out.strip() or "ok", error=code != 0)


async def _sortie(action: str) -> dict[str, Any]:
    if action == "outputs":
        _, out = await _run("wpctl", "status")
        block = out.split("Sinks:", 1)[-1].split("Sources:", 1)[0]
        sinks = [ln.strip(" │├└─*").strip() for ln in block.splitlines() if re.search(r"\d+\.", ln)]
        return _text("\n".join(sinks) or "aucune sortie audio")
    code, out = await _run("omarchy", "audio", "output", "switch")
    return _text(out.strip() or "ok", error=code != 0)


@tool(
    "sound",
    "Le son du PC. action sources = ce qui joue en ce moment (« d'où vient la musique ? », « c'est quoi ce son ? ») ; "
    "silence = tout couper (« arrête la musique », « coupe le son de la vidéo ») : vidéos de l'interface, bande-son de "
    "Mission Dev, navigateur, lecteurs. soundtrack = la bande-son de Mission Dev (« la musique d'Iron Man », « mets la "
    "bande-son ») : la piste de travail pendant un chantier, sinon le thème d'Iron Man — JAMAIS YouTube pour ça. "
    "volume = règle le volume de sortie : `level` pourcentage absolu (0-100), ou `delta` +/- points, et/ou `mute` "
    "true/false (« coupe le son » sans arrêter la lecture = mute true) ; rend le volume obtenu. "
    "play-pause, play, pause, next, previous, status = le lecteur multimédia actif (Spotify, VLC, navigateur…). "
    "outputs = liste les sorties audio ; switch_output = passe à la sortie suivante (ex. TV ↔ casque). Pour le casque "
    "ou les enceintes de Jarvis, préfère audio_mode. Jamais pour « mets-toi en veille » : c'est l'outil veille. "
    "La télé du salon se pilote à part (house_service / tv_app).",
    {"type": "object", "properties": {
        "action": {"type": "string", "enum": list(ACTIONS)},
        "level": {"type": "integer", "minimum": 0, "maximum": 100},
        "delta": {"type": "integer", "minimum": -100, "maximum": 100},
        "mute": {"type": "boolean"}},
     "required": ["action"], "additionalProperties": False},
)
async def sound(a: dict[str, Any]) -> dict[str, Any]:
    action = a["action"]
    if action == "volume":
        return await _volume(a)
    if action in ACTIONS_LECTEUR:
        return await _lecteur(action)
    if action in ACTIONS_SORTIE:
        return await _sortie(action)
    if action == "soundtrack":
        from jarvis_core.brain import mission_launch
        from jarvis_core.modules.dev.sessions import studio_tools

        kind = "work" if studio_tools._jobs else "launch"
        ok = await mission_launch.music_start(kind)
        return _text(("bande-son de travail lancée" if kind == "work" else "thème d'Iron Man lancé") if ok
                     else "piste introuvable (elle se télécharge pour la prochaine fois)", error=not ok)
    if action == "silence":
        from jarvis_core.brain.voix import cue

        cue("media_stopped")               # « J'arrête la lecture. »
        stopped = await silence()
        return _text(f"coupé : {', '.join(stopped)}" if stopped else "rien ne jouait sur le PC (peut-être la télé ?)")
    if action != "sources":
        return _text("action inconnue", error=True)
    now = await sources()
    return _text(f"en ce moment : {', '.join(now)}" if now else "rien ne joue sur le PC (peut-être la télé du salon)")


SOUND_TOOLS = [sound]

__all__ = ["ACTIONS", "SOUND_TOOLS", "sources", "silence"]
