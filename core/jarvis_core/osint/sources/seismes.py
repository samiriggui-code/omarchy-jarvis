"""Séismes : flux GeoJSON publics de l'USGS (sans clé, domaine public).

OSIRIS : `src/app/api/earthquakes/route.ts:12` (flux M2.5 sur 24 h).
"""
from __future__ import annotations

import json
from typing import Any

from .. import cache, geo, reseau
from . import iso_ms, reponse

BASE = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/"
PERIODES = {"heure": "hour", "jour": "day", "semaine": "week"}
TTL_S = 10 * 60


def _flux(min_magnitude: float, periode: str) -> str:
    seuil = "4.5" if min_magnitude >= 4.5 else "2.5" if min_magnitude >= 2.5 else "all"
    return f"{BASE}{seuil}_{PERIODES.get(periode, 'day')}.geojson"


def analyser(brut: bytes) -> dict[str, Any]:
    d = json.loads(brut)
    out = []
    for f in d.get("features") or []:
        p, g = f.get("properties") or {}, (f.get("geometry") or {}).get("coordinates") or []
        if len(g) < 2 or p.get("mag") is None:
            continue
        out.append({"id": f.get("id"), "magnitude": round(float(p["mag"]), 1), "lieu": p.get("place") or "",
                    "heure": iso_ms(p.get("time")), "lat": float(g[1]), "lon": float(g[0]),
                    "profondeur_km": round(float(g[2]), 1) if len(g) > 2 and g[2] is not None else None,
                    "tsunami": bool(p.get("tsunami")), "alerte": p.get("alert"), "url": p.get("url")})
    return {"genere": iso_ms((d.get("metadata") or {}).get("generated")), "seismes": out}


def seismes(min_magnitude: float = 4.5, periode: str = "jour", autour: tuple[float, float] | None = None,
            rayon_km: float | None = None, limite: int = 20) -> dict[str, Any]:
    """Séismes de magnitude ≥ `min_magnitude` sur la `periode` (heure, jour, semaine), du plus récent au plus ancien.

    `autour` = (lat, lon) et `rayon_km` filtrent autour d'un point, et ajoutent `distance_km`."""
    url = _flux(min_magnitude, periode)
    env = cache.lire(url, TTL_S, lambda: analyser(reseau.lire(url)), "USGS")
    d = env.get("donnees") or {"seismes": [], "genere": None}
    liste = [dict(s) for s in d["seismes"] if s["magnitude"] >= min_magnitude]
    if autour and geo.valide(*autour):
        for s in liste:
            s["distance_km"] = round(geo.distance_km(autour[0], autour[1], s["lat"], s["lon"]))
        if rayon_km:
            liste = [s for s in liste if s["distance_km"] <= rayon_km]
    liste.sort(key=lambda s: s["heure"] or "", reverse=True)
    return reponse(env, liste[:limite], len(liste), donnee_a=d.get("genere"))
