"""Avions autour d'un point : API publique adsb.lol (sans clé), déjà utilisée par `surfaces/uiproxy.py:110`.

Différence avec le globe Flightline : ici on rend des DONNÉES (vol, altitude, vitesse) que le cerveau peut dire.
OSIRIS passait par adsb.fi avec des en-têtes falsifiés (`stealthFetch`) : on ne reprend pas ce choix.
"""
from __future__ import annotations

import json
from typing import Any

from .. import cache, geo, reseau
from . import iso_ms, reponse

URL = "https://api.adsb.lol/v2/point/{:.3f}/{:.3f}/{}"
TTL_S = 15
PIED_M, NOEUD_KMH = 0.3048, 1.852


def analyser(brut: bytes) -> dict[str, Any]:
    d = json.loads(brut)
    out = []
    for a in d.get("ac") or []:
        if a.get("lat") is None or a.get("lon") is None:
            continue
        alt = a.get("alt_baro")
        au_sol = alt == "ground"
        out.append({"hex": a.get("hex"), "vol": (a.get("flight") or "").strip() or None, "immat": a.get("r"),
                    "type": a.get("t"), "au_sol": au_sol,
                    "altitude_m": 0 if au_sol else round(alt * PIED_M) if isinstance(alt, (int, float)) else None,
                    "vitesse_kmh": round(a["gs"] * NOEUD_KMH) if isinstance(a.get("gs"), (int, float)) else None,
                    "cap": round(a["track"]) if isinstance(a.get("track"), (int, float)) else None,
                    "vario_m_min": round(a["baro_rate"] * PIED_M) if isinstance(a.get("baro_rate"), (int, float)) else None,
                    "lat": float(a["lat"]), "lon": float(a["lon"]),
                    "urgence": a.get("emergency") if a.get("emergency") not in (None, "none") else None})
    return {"donnee_a": iso_ms(d.get("now")), "avions": out}


def avions(lat: float, lon: float, rayon_km: float = 30, limite: int = 40) -> dict[str, Any]:
    """Avions dans un rayon (≤ 460 km) autour de (lat, lon), du plus proche au plus lointain."""
    if not geo.valide(lat, lon):
        raise ValueError("coordonnées invalides")
    nm = max(1, min(250, round(rayon_km / NOEUD_KMH)))
    url = URL.format(lat, lon, nm)
    env = cache.lire(url, TTL_S, lambda: analyser(reseau.lire(url, delai=8)), "adsb.lol")
    d = env.get("donnees") or {"avions": [], "donnee_a": None}
    liste = []
    for a in d["avions"]:
        a = dict(a, distance_km=round(geo.distance_km(lat, lon, a["lat"], a["lon"]), 1))
        if a["distance_km"] <= rayon_km:
            liste.append(a)
    liste.sort(key=lambda a: a["distance_km"])
    return reponse(env, liste[:limite], len(liste), donnee_a=d.get("donnee_a"))
