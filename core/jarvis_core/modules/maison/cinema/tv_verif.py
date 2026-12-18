"""Vérification RÉELLE d'une lecture ou d'une appli lancée sur une télé — Jarvis ne dit plus « c'est lancé » sans preuve.

Le 11/10, « ok » était répondu alors que la box du salon était restée sur OQEE : Home Assistant affichait même l'entité
Cast en « playing », position figée à 0:00, quand Plex ne voyait AUCUNE session (le flux n'avait jamais été tiré).

La preuve, par ordre de solidité :
  - lecture Plex : une session Plex du BON titre (rating_key) dont la position AVANCE d'une mesure à l'autre, et, s'il est
    connu, l'appli attendue au premier plan (salon : récepteur Cast ; chambre : Plex) ;
  - appli : l'appli demandée au premier plan (Home Assistant : app_id / activité de la télécommande).
Verdict : « confirme » (vert) · « attente » (orange, pendant la vérification) · « non_confirme » (rouge, au bout de
DELAI_S, avec la raison : « la box est restée sur OQEE », « Plex ne voit aucune lecture »…).

Pendant la vérification seulement, une mesure toutes les PERIODE_S ; chaque mesure part à l'interface (ui_hook.show
« tv_verif », fenêtre TvPip) — sans adresse ni jeton (mode tournage) : les URL de flux ne sortent jamais d'ici.
"""
from __future__ import annotations

import asyncio
import itertools
import json
import logging
import os
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable
from urllib import request

logger = logging.getLogger("jarvis.tv_verif")

PERIODE_S = 2.5
DELAI_S = 20.0
PROGRES_MIN_MS = 1500          # la position doit avoir avancé d'au moins 1,5 s entre deux mesures

# Noms affichables des applis (paquet Android / appli tvOS → nom dit à voix haute)
NOMS_APPLIS = {
    "net.oqee.androidtv": "OQEE", "com.google.android.apps.mediashell": "le récepteur Cast",
    "com.plexapp.android": "Plex", "com.netflix.ninja": "Netflix", "com.amazon.amazonvideo.livingroom": "Prime Video",
    "com.google.android.youtube.tv": "YouTube", "com.disney.disneyplus": "Disney+", "com.canal.android.canal": "CANAL+",
    "tv.arte.plus7": "ARTE", "fr.francetv.pluzz": "france.tv", "tv.molotov.app": "Molotov", "com.spotify.tv.android": "Spotify",
    "tv.twitch.android.app": "Twitch", "com.google.android.tvlauncher": "l'écran d'accueil",
    "com.google.android.apps.tv.launcherx": "l'écran d'accueil",
}


def nom_appli(app: str) -> str:
    a = (app or "").strip()
    return NOMS_APPLIS.get(a, a or "une appli inconnue")


@dataclass
class Mesure:
    t: float                       # secondes depuis le début de la vérification
    tv: str = ""                   # « on » / « off » / « unavailable »… (état de la télé ou de sa télécommande)
    appli: str = ""                # appli au premier plan (paquet ou nom), « » si inconnu
    lecture: dict[str, Any] | None = None   # session Plex du titre attendu : {state, offset_ms, duration_ms, title}


@dataclass
class Verification:
    id: str
    piece: str                     # salon / chambre
    genre: str                     # « plex » (lecture d'un titre) ou « app » (ouverture d'une appli)
    titre: str                     # ce qu'on montre : « Farscape saison 1 épisode 3 », « Netflix »
    cle: str = ""                  # rating_key Plex attendu (genre plex)
    applis: tuple[str, ...] = ()   # applis acceptées au premier plan (vide = pas de contrôle d'appli)
    relance: dict[str, Any] = field(default_factory=dict)   # de quoi « Réessayer » (outil + arguments)
    mesures: list[Mesure] = field(default_factory=list)
    debut: float = field(default_factory=time.monotonic)


def _appli_ok(v: Verification, appli: str) -> bool | None:
    if not v.applis or not appli:
        return None                # inconnu : ni preuve ni contre-preuve
    a = appli.lower()
    return any(x.lower() in a or a in x.lower() for x in v.applis)


def _titre_ok(v: Verification, titre: str) -> bool:
    """Infuse : le titre affiché par l'Apple TV contient chaque repère attendu (« farscape|s1|e1 »)."""
    import re

    from jarvis_core.socle.util.texte import plier_nfd

    t = plier_nfd(titre or "")
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return all(re.search(rf"\b{re.escape(r)}\b", t) for r in (x.strip() for x in v.cle.lower().split("|")) if r)


def evaluer(v: Verification, delai_s: float = DELAI_S) -> tuple[str, str]:
    """(statut, raison) d'après les mesures : « confirme », « attente » ou « non_confirme ». Logique pure (testée)."""
    if not v.mesures:
        return "attente", "vérification en cours"
    m = v.mesures[-1]
    app_ok = _appli_ok(v, m.appli)
    if v.genre == "infuse":
        # Deux mesures de suite : Infuse au premier plan, en lecture, sur le BON titre (Plex ne voit pas Infuse).
        ls = [x.lecture for x in v.mesures[-2:] if x.lecture]
        if len(ls) == 2 and all(x.get("state") == "playing" for x in ls) and app_ok is not False and _titre_ok(v, ls[-1].get("title") or ""):
            return "confirme", "Infuse lit le bon titre"
        if m.t < delai_s:
            return "attente", "vérification en cours"
        if m.tv in ("off", "standby", "unavailable", "unknown", ""):
            return "non_confirme", f"l'Apple TV de la {v.piece} ne répond pas ou est éteinte"
        if app_ok is False:
            return "non_confirme", f"l'Apple TV est restée sur {nom_appli(m.appli)}, Infuse ne s'est pas ouvert"
        der = next((x.lecture for x in reversed(v.mesures) if x.lecture), None)
        if not der:
            return "non_confirme", "Infuse ne lit rien"
        if not _titre_ok(v, der.get("title") or ""):
            return "non_confirme", f"Infuse lit autre chose (« {der.get('title')} »)"
        return "non_confirme", f"Infuse est en {'pause' if der.get('state') == 'paused' else 'attente'}, la lecture n'a pas démarré"
    if v.genre == "app":
        if app_ok:
            return "confirme", f"{v.titre} est au premier plan"
    else:
        lectures = [x.lecture for x in v.mesures if x.lecture]
        avance = len(lectures) >= 2 and lectures[-1].get("state") == "playing" and \
            int(lectures[-1].get("offset_ms") or 0) - int(lectures[-2].get("offset_ms") or 0) >= PROGRES_MIN_MS
        if avance and app_ok is not False:
            return "confirme", "la lecture tourne et avance"
    if m.t < delai_s:
        return "attente", "vérification en cours"
    # Délai écoulé : la raison la plus parlante
    if m.tv in ("off", "standby"):
        return "non_confirme", f"la télé du {v.piece} est restée éteinte"
    if m.tv in ("unavailable", "unknown", ""):
        return "non_confirme", f"la télé du {v.piece} ne répond plus à Home Assistant"
    if app_ok is False:
        return "non_confirme", f"la box est restée sur {nom_appli(m.appli)}"
    if v.genre == "app":
        return "non_confirme", f"{v.titre} ne s'est pas affiché au premier plan"
    lectures = [x.lecture for x in v.mesures if x.lecture]
    if not lectures:
        return "non_confirme", "Plex ne voit aucune lecture : le flux n'a jamais été tiré"
    der = lectures[-1]
    if der.get("state") != "playing":
        return "non_confirme", f"la lecture est en {'pause' if der.get('state') == 'paused' else 'attente'}, elle n'a pas démarré"
    return "non_confirme", f"la lecture ne progresse pas (bloquée à {_hms(int(der.get('offset_ms') or 0))})"


def _hms(ms: int) -> str:
    s = max(0, ms // 1000)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


# ── Mesures réelles (Home Assistant + Plex) ──────────────────────────────────────────────────────────────────────

def _ha_get(entity: str) -> dict[str, Any]:
    base = (os.environ.get("JARVIS_HASS_URL") or "").rstrip("/")
    if not base:
        from jarvis_core.gateway import hass_default_url

        base = hass_default_url()
    req = request.Request(f"{base}/api/states/{entity}", headers={"Authorization": f"Bearer {os.environ.get('JARVIS_HASS_TOKEN', '')}"})
    with request.urlopen(req, timeout=8) as r:
        return json.loads(r.read() or b"{}")


def _tele(piece: str) -> dict[str, str]:
    from jarvis_core.socle.config import foyer

    return (foyer.load().get("televisions") or {}).get(piece) or {}


async def mesurer(v: Verification) -> Mesure:
    """Une mesure : état de la télé, appli au premier plan (HA), session Plex du titre attendu. Aucune URL gardée."""
    tv = _tele(v.piece)
    m = Mesure(t=time.monotonic() - v.debut)
    for ent in (tv.get("remote"), tv.get("player")):
        if not ent:
            continue
        try:
            st = await asyncio.to_thread(_ha_get, ent)
        except Exception:  # noqa: BLE001
            continue
        a = st.get("attributes") or {}
        if not m.tv or m.tv in ("unavailable", "unknown"):
            m.tv = str(st.get("state") or "")
        m.appli = m.appli or str(a.get("current_activity") or a.get("app_id") or a.get("app_name") or a.get("source") or "")
    if v.genre == "infuse" and tv.get("player"):
        try:
            etat = await asyncio.to_thread(_ha_get, tv["player"])
            a, st = etat.get("attributes") or {}, etat.get("state")
            if str(a.get("app_name") or "").lower() == "infuse":
                m.lecture = {"state": str(st or ""), "offset_ms": int(float(a.get("media_position") or 0) * 1000),
                             "duration_ms": int(float(a.get("media_duration") or 0) * 1000), "title": str(a.get("media_title") or "")}
        except Exception:  # noqa: BLE001
            pass
    if v.genre == "plex":
        try:
            from jarvis_core.modules.maison.home_assistant.house_tools import _px

            for s in await _px().sessions():
                if s.get("rating_key") == v.cle:
                    m.lecture = {k: s.get(k) for k in ("state", "offset_ms", "duration_ms", "title")}
                    break
        except Exception as exc:  # noqa: BLE001
            logger.info("tv_verif · Plex injoignable : %s", type(exc).__name__)
    return m


def vue(v: Verification, statut: str, raison: str) -> dict[str, Any]:
    """Ce que voit la fenêtre (TvPip) — jamais d'adresse, de jeton ni d'URL de flux."""
    m = v.mesures[-1] if v.mesures else Mesure(t=0)
    lect = m.lecture or next((x.lecture for x in reversed(v.mesures) if x.lecture), None) or {}
    return {"id": v.id, "piece": v.piece, "genre": v.genre, "titre": v.titre, "cle": v.cle, "statut": statut, "raison": raison,
            "tv": m.tv, "appli": nom_appli(m.appli) if m.appli else "", "appli_ok": _appli_ok(v, m.appli),
            "attendue": nom_appli(v.applis[0]) if v.applis else "",
            "lecture": lect.get("state") or "", "position_ms": int(lect.get("offset_ms") or 0),
            "duree_ms": int(lect.get("duration_ms") or 0), "ecoule_s": round(m.t, 1), "delai_s": DELAI_S}


_seq = itertools.count(1)
_verifs: dict[str, Verification] = {}


async def verifier(piece: str, genre: str, titre: str, *, cle: str = "", applis: tuple[str, ...] = (),
                   relance: dict[str, Any] | None = None, montrer: Callable[[dict[str, Any]], Any] | None = None,
                   mesure: Callable[[Verification], Awaitable[Mesure]] | None = None,
                   periode_s: float = PERIODE_S, delai_s: float = DELAI_S) -> tuple[str, str]:
    """Mesure toutes les `periode_s` jusqu'au verdict (au plus `delai_s`), en montrant chaque étape. → (statut, raison)."""
    v = Verification(id=f"tv{next(_seq)}", piece=piece, genre=genre, titre=titre, cle=cle, applis=applis, relance=relance or {})
    _verifs[v.id] = v
    montrer = montrer or _montrer
    mesure = mesure or mesurer
    statut, raison = "attente", "vérification en cours"
    montrer(vue(v, statut, raison))
    while True:
        v.mesures.append(await mesure(v))
        statut, raison = evaluer(v, delai_s)
        montrer(vue(v, statut, raison))
        if statut != "attente":
            break
        await asyncio.sleep(periode_s)
    logger.info("tv_verif · %s %s « %s » → %s (%s)", v.piece, v.genre, v.titre[:50], statut, raison)
    return statut, raison


def _montrer(d: dict[str, Any]) -> None:
    from jarvis_core.socle.util import ui_hook

    if ui_hook.emit is not None and not d.get("ecoule_s"):
        ui_hook.emit({"t": "ui_cmd", "cmd": "open"})      # première mesure : l'interface s'affiche, la fenêtre apparaît
    ui_hook.show("tv_verif", **d)


async def reessayer(vid: str) -> str:
    """Bouton « Réessayer » de la fenêtre : relance la même commande (et sa vérification). → phrase du résultat."""
    v = _verifs.get(vid)
    if v is None or not v.relance:
        return "plus rien à réessayer"
    outil, args = v.relance.get("outil"), dict(v.relance.get("args") or {})
    if outil == "plex_play":
        from jarvis_core.modules.maison.home_assistant.house_tools import plex_play

        r = await plex_play.handler(args)
    elif outil == "tv_app":
        from jarvis_core.modules.maison.cinema.tv_tools import tv_app

        r = await tv_app.handler(args)
    else:
        return "commande inconnue"
    return "".join(c.get("text", "") for c in r.get("content", []))


__all__ = ["evaluer", "verifier", "reessayer", "Verification", "Mesure", "nom_appli", "vue"]
