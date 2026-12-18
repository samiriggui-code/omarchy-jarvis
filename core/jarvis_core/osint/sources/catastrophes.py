"""Catastrophes naturelles en cours : flux RSS du GDACS (ONU / Commission européenne, domaine public).

OSIRIS : `src/app/api/weather/route.ts:106-150` et `src/app/api/gdelt/route.ts:29` (qui lit en fait GDACS).
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from typing import Any

from .. import cache, geo, reseau
from . import reponse

URL = "https://www.gdacs.org/xml/rss.xml"
TTL_S = 30 * 60
NS = {"gdacs": "http://www.gdacs.org", "geo": "http://www.w3.org/2003/01/geo/wgs84_pos#"}
TYPES = {"EQ": "séisme", "TC": "cyclone", "FL": "inondation", "VO": "volcan", "DR": "sécheresse", "WF": "feu de forêt",
         "TS": "tsunami"}
NIVEAUX = {"green": "vert", "orange": "orange", "red": "rouge"}
ORDRE = {"vert": 0, "orange": 1, "rouge": 2}


def _date(txt: str | None) -> str | None:
    try:
        return parsedate_to_datetime(txt).isoformat(timespec="seconds") if txt else None
    except (TypeError, ValueError):
        return None


def analyser(brut: bytes) -> list[dict[str, Any]]:
    racine = ET.fromstring(brut.lstrip(b"\xef\xbb\xbf").strip())
    out = []
    for it in racine.iter("item"):
        t = lambda chemin: (it.findtext(chemin, default="", namespaces=NS) or "").strip()   # noqa: E731
        try:
            lat, lon = float(t("geo:Point/geo:lat")), float(t("geo:Point/geo:long"))
        except ValueError:
            continue
        code = t("gdacs:eventtype")
        out.append({"id": f"{code}{t('gdacs:eventid')}", "type": TYPES.get(code, code.lower() or "?"),
                    "niveau": NIVEAUX.get(t("gdacs:alertlevel").lower(), "?"), "titre": t("title"),
                    "pays": t("gdacs:country"), "debut": _date(t("gdacs:fromdate")), "fin": _date(t("gdacs:todate")),
                    "en_cours": t("gdacs:iscurrent").lower() == "true", "lat": lat, "lon": lon, "lien": t("link")})
    return out


def catastrophes(niveau_min: str = "orange", types: list[str] | None = None, en_cours: bool = True,
                 autour: tuple[float, float] | None = None, rayon_km: float | None = None, limite: int = 20) -> dict[str, Any]:
    """Alertes GDACS de niveau ≥ `niveau_min` (vert, orange, rouge), les plus graves puis les plus récentes."""
    env = cache.lire(URL, TTL_S, lambda: analyser(reseau.lire(URL)), "GDACS")
    seuil = ORDRE.get(niveau_min, 1)
    liste = [dict(c) for c in env.get("donnees") or []
             if ORDRE.get(c["niveau"], -1) >= seuil and (not en_cours or c["en_cours"]) and (not types or c["type"] in types)]
    if autour and geo.valide(*autour):
        for c in liste:
            c["distance_km"] = round(geo.distance_km(autour[0], autour[1], c["lat"], c["lon"]))
        if rayon_km:
            liste = [c for c in liste if c["distance_km"] <= rayon_km]
    liste.sort(key=lambda c: (ORDRE.get(c["niveau"], -1), c["debut"] or ""), reverse=True)
    return reponse(env, liste[:limite], len(liste))
