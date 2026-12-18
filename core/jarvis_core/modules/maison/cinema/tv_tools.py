"""Les applis des télés (Netflix, Prime Video, Plex, YouTube…), en une seule commande.

Les télés sont décrites dans ~/.config/jarvis/foyer.json (« televisions » : pièce →
type, entités Home Assistant). Android TV (Freebox Player…) : remote.turn_on avec
le paquet Android de l'appli ; Apple TV : media_player.select_source avec le nom de
l'appli. La box décroche parfois de Home Assistant : on réessaie, puis on VÉRIFIE
quelle appli tourne avant de dire que c'est fait.
"""
from __future__ import annotations

import asyncio
import json
import os
from typing import Any
from urllib import request

import logging

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _text
from jarvis_core.socle.util.texte import plier as _fold

# nom dit → (nom affiché, paquet Android TV, nom de l'appli sur Apple TV)
logger = logging.getLogger("jarvis.tv")

APPS: dict[str, tuple[str, str, str]] = {
    "netflix": ("Netflix", "com.netflix.ninja", "Netflix"),
    "prime": ("Prime Video", "com.amazon.amazonvideo.livingroom", "Prime Video"),
    "amazon": ("Prime Video", "com.amazon.amazonvideo.livingroom", "Prime Video"),
    "plex": ("Plex", "com.plexapp.android", "Plex"),
    "youtube": ("YouTube", "com.google.android.youtube.tv", "YouTube"),
    "disney": ("Disney+", "com.disney.disneyplus", "Disney+"),
    "max": ("HBO Max", "com.wbd.stream", "HBO Max"),
    "hbo": ("HBO Max", "com.wbd.stream", "HBO Max"),
    "canal": ("CANAL+", "com.canal.android.canal", "CANAL+"),
    "oqee": ("OQEE", "net.oqee.androidtv", "Free TV"),
    "free": ("OQEE", "net.oqee.androidtv", "Free TV"),
    "arte": ("ARTE", "tv.arte.plus7", "ARTE"),
    "france": ("france.tv", "fr.francetv.pluzz", "france•tv"),
    "molotov": ("Molotov", "tv.molotov.app", "Molotov"),
    "spotify": ("Spotify", "com.spotify.tv.android", "Spotify"),
    "twitch": ("Twitch", "tv.twitch.android.app", "Twitch"),
}


# Liens web que la box sait ouvrir (mesuré le 12/10) — repli quand ADB n'est pas joignable.
LIENS = {"com.netflix.ninja": "https://www.netflix.com/browse", "com.google.android.youtube.tv": "https://www.youtube.com",
         "com.plexapp.android": "plex://"}


def find_app(said: str) -> tuple[str, str, str] | None:
    f = _fold(said)
    return next((v for k, v in APPS.items() if k in f), None)


def _tvs() -> dict[str, dict[str, str]]:
    from jarvis_core.socle.config import foyer

    return foyer.load().get("televisions") or {}


def _ha(method: str, path: str, data: dict | None = None) -> Any:
    base = os.environ.get("JARVIS_HASS_URL", "").rstrip("/")
    tok = os.environ.get("JARVIS_HASS_TOKEN", "")
    req = request.Request(base + path, data=json.dumps(data).encode() if data is not None else None, method=method,
                          headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"})
    with request.urlopen(req, timeout=15) as r:
        return json.loads(r.read() or b"null")


def _state(entity: str) -> tuple[str, str]:
    st = _ha("GET", f"/api/states/{entity}")
    a = st.get("attributes") or {}
    return st.get("state", ""), str(a.get("app_id") or a.get("app_name") or a.get("source") or "")


async def launch(app_said: str, room: str = "salon") -> tuple[bool, str]:
    app = find_app(app_said)
    if app is None:
        return False, f"je ne connais pas l'appli « {app_said} »"
    name, pkg, apple = app
    tvs = _tvs()
    if not tvs:
        return False, "aucune télé décrite dans foyer.json (« televisions »)"
    tv = tvs.get(room)
    if tv is None:
        return False, f"je ne connais pas de télé « {room} » (télés : {', '.join(tvs)})"
    player = tv["player"]
    for _ in range(3):                       # la box décroche parfois de Home Assistant
        state, _ = await asyncio.to_thread(_state, player)
        if state not in ("unavailable", "unknown", ""):
            break
        await asyncio.sleep(2)
    else:
        return False, f"la télé du {room} ne répond pas à Home Assistant (connexion perdue)"
    if state in ("off", "standby"):                # en veille : on la réveille AVANT, la vérification suit
        await asyncio.to_thread(_ha, "POST", "/api/services/remote/turn_on", {"entity_id": tv["remote"]})
        await asyncio.sleep(4)
    from jarvis_core.modules.maison.cinema import tv_verif

    envoye = False
    if tv.get("kind") == "androidtv":
        # 12/10 : la box IGNORE le nom technique d'une appli envoyé à la télécommande (« net.oqee.androidtv ») et la forme
        # market:// — sans erreur, d'où des « envoyé » qui ne faisaient rien. Ce qui marche : l'ouvrir par ADB (Free TV
        # par son accueil), sinon son lien web.
        try:
            from jarvis_core.modules.maison.cinema.plex import PLAYERS
            from jarvis_core.modules.maison.cinema.plex_android import adb_par_home_assistant
            from jarvis_core.modules.maison.cinema.freebox_tools import ouvrir_free_tv

            adb = adb_par_home_assistant(PLAYERS["salon"].target)
            if pkg == "net.oqee.androidtv":
                await ouvrir_free_tv(adb)
            else:
                await adb(f"monkey -p {pkg} -c android.intent.category.LEANBACK_LAUNCHER 1")
            envoye = True
        except Exception as exc:  # noqa: BLE001 — repli : le lien web de l'appli
            logger.info("tv_app · ADB : %s", type(exc).__name__)
    methods = ([] if envoye else [("remote", "turn_on", {"entity_id": tv["remote"], "activity": LIENS[pkg]})] if pkg in LIENS else []) \
        if tv.get("kind") == "androidtv" else [("media_player", "select_source", {"entity_id": player, "source": apple})]
    for dom, svc, data in methods:
        try:
            await asyncio.to_thread(_ha, "POST", f"/api/services/{dom}/{svc}", data)
            envoye = True
            break
        except Exception:  # noqa: BLE001
            continue
    if not envoye:
        return False, f"Home Assistant a refusé l'ordre d'ouvrir {name} sur la télé du {room}"
    # Preuve : l'appli demandée au premier plan (fenêtre de vérification à l'écran), au plus 20 s.
    statut, raison = await tv_verif.verifier(room, "app", name, applis=(pkg, apple, name),
                                             relance={"outil": "tv_app", "args": {"app": app_said, "room": room}})
    if statut == "confirme":
        return True, f"{name} est lancé sur la télé du {room} (vu au premier plan)"
    return False, f"NON CONFIRMÉ : j'ai envoyé l'ordre d'ouvrir {name} sur la télé du {room}, mais {raison}"


@tool(
    "tv_app",
    "Ouvre une appli sur une télé : Netflix, Prime Video (Amazon), Plex, YouTube, Disney+, CANAL+, OQEE (Free), ARTE, "
    "france.tv, Molotov, Spotify, Twitch. `room` = salon ou chambre. Allume la télé si besoin, réessaie si la box a "
    "décroché, vérifie l'appli réellement ouverte. Pour un film ou un épisode précis de Plex : plex_play (il gère "
    "« saison 1 épisode 1 »), pas besoin d'ouvrir l'appli Plex avant.",
    {"type": "object", "properties": {"app": {"type": "string"}, "room": {"type": "string"}},
     "required": ["app"], "additionalProperties": False},
)
async def tv_app(a: dict[str, Any]) -> dict[str, Any]:
    try:
        ok, msg = await launch(str(a.get("app") or ""), str(a.get("room") or "salon").lower())
    except Exception as exc:  # noqa: BLE001
        return _text(f"télé : {str(exc)[:200]}", error=True)
    return _text(msg, error=not ok)


TV_TOOLS = [tv_app]

__all__ = ["TV_TOOLS", "launch", "find_app"]
