"""Feux actifs détectés par satellite (VIIRS) : fichiers CSV publics 24 h de NASA FIRMS, par région, sans clé.

OSIRIS : `src/app/api/fires/route.ts:16-19` (fichier mondial) ; ici la région Europe par défaut, bien plus léger.
"""
from __future__ import annotations

import csv
import io
from typing import Any

from .. import cache, geo, reseau
from . import reponse

BASE = "https://firms.modaps.eosdis.nasa.gov/data/active_fire/suomi-npp-viirs-c2/csv/SUOMI_VIIRS_C2_{}_24h.csv"
REGIONS = {"europe": "Europe", "monde": "Global"}
TTL_S = 3 * 3600
CONFIANCE = {"l": "faible", "n": "normale", "h": "haute"}


def analyser(brut: bytes) -> list[dict[str, Any]]:
    out = []
    for r in csv.DictReader(io.StringIO(brut.decode("utf-8", "replace"))):
        try:
            lat, lon = float(r["latitude"]), float(r["longitude"])
        except (KeyError, TypeError, ValueError):
            continue
        h = (r.get("acq_time") or "").zfill(4)
        out.append({"lat": lat, "lon": lon, "date": r.get("acq_date") or "", "heure_utc": f"{h[:2]}:{h[2:]}" if h.isdigit() else "",
                    "confiance": CONFIANCE.get((r.get("confidence") or "").lower(), r.get("confidence") or "?"),
                    "puissance_mw": float(r["frp"]) if (r.get("frp") or "").replace(".", "", 1).isdigit() else None,
                    "nuit": (r.get("daynight") or "").upper() == "N"})
    return out


def incendies(region: str = "europe", autour: tuple[float, float] | None = None, rayon_km: float | None = None,
              avec_faible_confiance: bool = False, limite: int = 30) -> dict[str, Any]:
    """Points chauds des dernières 24 h ; les plus proches d'abord si `autour` est donné, sinon les plus puissants."""
    url = BASE.format(REGIONS.get(region, "Europe"))
    env = cache.lire(url, TTL_S, lambda: analyser(reseau.lire(url, delai=30)), "NASA FIRMS (VIIRS)")
    liste = [dict(f) for f in env.get("donnees") or [] if avec_faible_confiance or f["confiance"] != "faible"]
    if autour and geo.valide(*autour):
        for f in liste:
            f["distance_km"] = round(geo.distance_km(autour[0], autour[1], f["lat"], f["lon"]), 1)
        if rayon_km:
            liste = [f for f in liste if f["distance_km"] <= rayon_km]
        liste.sort(key=lambda f: f["distance_km"])
    else:
        liste.sort(key=lambda f: f["puissance_mw"] or 0, reverse=True)
    return reponse(env, liste[:limite], len(liste), region=REGIONS.get(region, "Europe"))
