"""Outil `tablette` (4/11) : les tablettes connectées à Jarvis par leur application (tablette.py), pas par ADB.

L'application de la tablette envoie la liste de ses applications au Core quand elle se connecte ; Jarvis peut en
ouvrir une sur la tablette qui lui parle (« ouvre YouTube »). Rien n'est installé ni désinstallé, aucun réglage de la
tablette n'est touché : l'application demande seulement à Android d'ouvrir une appli déjà installée.
"""
from __future__ import annotations

import json
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _text

ACTIONS = ("applis", "ouvrir", "plex", "etat", "recharger")
PLEX = "com.plexapp.android"


@tool(
    "tablette",
    "Les tablettes connectées à Jarvis par son application (la tablette murale, la tablette de test). Une demande "
    "faite DEPUIS une tablette vise celle-ci par défaut. action applis : ses applications installées (nom, paquet) ; "
    "action ouvrir (`appli` : son nom comme « YouTube » ou son paquet) : l'ouvre sur la tablette. action plex "
    "(`titre` : un film ou une série de la bibliothèque Plex, comme « Stargate ») : l'ouvre sur sa fiche dans l'appli "
    "Plex DE LA TABLETTE (une série : l'épisode où on s'est arrêté), pas sur la télé. action etat : le diagnostic des "
    "tablettes appairées (connectée ou non, depuis quand, dernier signe de vie, micro, applications). action "
    "recharger : relance l'application Jarvis de la tablette (elle se reconnecte ; Android n'est pas redémarré). "
    "`tablette` : l'identifiant (tablette-3…) si plusieurs sont connectées. Rien n'est installé ni désinstallé.",
    {"type": "object", "properties": {
        "action": {"type": "string", "enum": list(ACTIONS)},
        "appli": {"type": "string"}, "titre": {"type": "string"}, "tablette": {"type": "string"}},
     "required": ["action"], "additionalProperties": False},
)
async def tablette(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.modules.satellites.android import tablette as T

    action = a["action"]
    if action not in ACTIONS:
        return _text(f"action inconnue : {action}", error=True)
    if action == "etat":                             # même sans tablette connectée : dit lesquelles manquent
        voulue = str(a.get("tablette") or "").strip()
        liste = [e for e in T.etat_tablettes() if not voulue or e["tablette"] == voulue]
        if not liste:
            return _text("aucune tablette n'est appairée à Jarvis", error=True)
        return _text(json.dumps({"tablettes": liste, "note": "durées en secondes"}, ensure_ascii=False))
    dev = T.choisir(str(a.get("tablette") or "").strip())
    if dev is None:
        return _text("aucune tablette connectée à Jarvis en ce moment (action etat : le diagnostic)", error=True)
    if action == "recharger":
        if not await T.recharger(dev):
            return _text(f"{dev} ne répond pas", error=True)
        return _text(f"L'application Jarvis de {dev} se relance : elle revient dans quelques secondes. Dis-le en quelques mots.")
    if action == "applis":
        liste = T.applis(dev)
        if not liste:
            return _text(f"{dev} n'a pas encore envoyé la liste de ses applications", error=True)
        return _text(json.dumps({"tablette": dev, "applis": liste}, ensure_ascii=False)[:6000])
    if action == "plex":
        return await _plex(dev, str(a.get("titre") or "").strip())
    appli = str(a.get("appli") or "").strip()
    if not appli:
        return _text("appli attendue (son nom ou son paquet)", error=True)
    trouvee = T.trouver_appli(dev, appli)
    if trouvee is None:
        noms = ", ".join(x["nom"] for x in T.applis(dev)[:40])
        return _text(f"pas d'application « {appli} » sur {dev}. Elle a : {noms}", error=True)
    if not await T.ouvrir_appli(dev, trouvee["paquet"]):
        return _text(f"{dev} ne répond pas", error=True)
    return _text(f"{trouvee['nom']} s'ouvre sur la tablette. Dis-le en quelques mots.")


async def _plex(dev: str, titre: str) -> dict[str, Any]:
    """Le titre cherché dans la bibliothèque Plex, ouvert sur sa fiche par le lien universel de Plex : l'appli Plex de
    la tablette le prend (sinon le navigateur, le lecteur web de Plex)."""
    from urllib.parse import quote

    from jarvis_core.modules.satellites.android import tablette as T
    from jarvis_core.modules.maison.cinema.plex import PlexAdapter, PlexUnavailable

    if not titre:
        return _text("titre attendu (un film ou une série de la bibliothèque Plex)", error=True)
    px = PlexAdapter()
    try:
        trouves = await px.search(titre)
        serveur = await px.server_id() if trouves else ""
    except PlexUnavailable as exc:
        return _text(f"Plex ne répond pas : {exc}", error=True)
    if not trouves:
        return _text(f"rien qui s'appelle « {titre} » dans la bibliothèque Plex", error=True)
    it = trouves[0]
    url = (f"https://app.plex.tv/desktop/#!/server/{serveur}/details?key="
           + quote(f"/library/metadata/{it.rating_key}", safe=""))
    paquet = PLEX if any(x["paquet"] == PLEX for x in T.applis(dev)) else ""
    if not await T.ouvrir_url(dev, url, paquet):
        return _text(f"{dev} ne répond pas", error=True)
    ou = "l'appli Plex de la tablette" if paquet else "le navigateur de la tablette (Plex n'y est pas installé)"
    return _text(f"« {it.label} » s'ouvre dans {ou}. Dis-le en quelques mots.")


TABLETTES_TOOLS = [tablette]
