"""Où chercher : la maison (réglée à la main) ou un lieu nommé (géocodage Open-Meteo, déjà utilisé par la météo).

La position de la maison ne vient JAMAIS d'une géolocalisation par adresse IP (choix d'OSIRIS écarté à l'audit) :
elle est lue dans ~/.config/jarvis/monde.json, {"maison": {"lat": 48.85, "lon": 2.35, "nom": "la maison"}}, ou dans
JARVIS_MAISON="48.85,2.35". Une adresse postale suffit aussi, {"maison": {"adresse": "…"}} : elle est géocodée UNE
fois par la Base Adresse Nationale (api-adresse.data.gouv.fr, service public, sans clé) et la position est écrite à
côté dans le fichier ; ensuite plus aucun appel. Une ville seule suffit pour la météo, {"maison": {"ville": "Lyon"}} :
géocodée une fois par Open-Meteo, position écrite de même. Sans réglage, Jarvis le dit et propose un lieu nommé.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any
from urllib import parse

from . import cache, geo, reseau

REGLAGE = Path.home() / ".config/jarvis/monde.json"
GEOCODAGE = "https://geocoding-api.open-meteo.com/v1/search?"
BAN = "https://api-adresse.data.gouv.fr/search/?"
TTL_S = 30 * 24 * 3600          # une ville ne bouge pas


def maison() -> dict[str, Any] | None:
    """{"lat", "lon", "nom"} de la maison, ou None si elle n'est pas réglée."""
    brut = os.environ.get("JARVIS_MAISON", "").strip()
    if brut:
        try:
            lat, lon = (float(x) for x in brut.split(",")[:2])
            if geo.valide(lat, lon):
                return {"lat": lat, "lon": lon, "nom": "la maison"}
        except ValueError:
            pass
    try:
        reglage = json.loads(REGLAGE.read_text(encoding="utf-8"))
        m = reglage.get("maison") or {}
        if "lat" not in m and str(m.get("adresse") or "").strip():
            m = _geocoder_adresse(reglage, m)
        elif "lat" not in m and str(m.get("ville") or "").strip():
            m = _geocoder_ville(reglage, m)
        lat, lon = float(m["lat"]), float(m["lon"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError):
        return None
    return {"lat": lat, "lon": lon, "nom": str(m.get("nom") or "la maison")} if geo.valide(lat, lon) else None


def _geocoder_adresse(reglage: dict[str, Any], m: dict[str, Any]) -> dict[str, Any]:
    """Adresse → position par la BAN, une seule fois : la position est écrite dans monde.json (droits 600)."""
    url = BAN + parse.urlencode({"q": str(m["adresse"]).strip()[:200], "limit": 1})
    f = (json.loads(reseau.lire(url, delai=8)).get("features") or [None])[0]
    if not f or float((f.get("properties") or {}).get("score") or 0) < 0.5:
        raise RuntimeError("adresse introuvable dans la Base Adresse Nationale")
    lon, lat = f["geometry"]["coordinates"][:2]
    return _ecrire_position(reglage, m, float(lat), float(lon))


def _geocoder_ville(reglage: dict[str, Any], m: dict[str, Any]) -> dict[str, Any]:
    """Ville → position par Open-Meteo, une seule fois : la position est écrite dans monde.json (droits 600)."""
    trouve = lieu(str(m["ville"]))
    if not trouve:
        raise RuntimeError("ville introuvable dans le géocodage Open-Meteo")
    return _ecrire_position(reglage, dict(m, nom=m.get("nom") or str(m["ville"]).strip()), trouve["lat"], trouve["lon"])


def _ecrire_position(reglage: dict[str, Any], m: dict[str, Any], lat: float, lon: float) -> dict[str, Any]:
    m = dict(m, lat=round(lat, 5), lon=round(lon, 5))
    REGLAGE.write_text(json.dumps(dict(reglage, maison=m), ensure_ascii=False, indent=2), encoding="utf-8")
    os.chmod(REGLAGE, 0o600)
    return m


def analyser(brut: bytes) -> dict[str, Any] | None:
    r = (json.loads(brut).get("results") or [None])[0]
    if not r:
        return None
    return {"lat": float(r["latitude"]), "lon": float(r["longitude"]),
            "nom": ", ".join(x for x in (r.get("name"), r.get("admin1"), r.get("country")) if x)}


def lieu(nom: str) -> dict[str, Any] | None:
    """{"lat", "lon", "nom"} du lieu nommé, ou None s'il est inconnu. Lève une erreur si le géocodage ne répond pas."""
    nom = nom.strip()[:80]
    url = GEOCODAGE + parse.urlencode({"name": nom, "count": 1, "language": "fr"})
    env = cache.lire(url, TTL_S, lambda: analyser(reseau.lire(url, delai=8)), "Open-Meteo")
    if env["erreur"] and env["donnees"] is None:
        raise RuntimeError(f"géocodage indisponible : {env['erreur']}")
    return env["donnees"]


def ou(nom: str | None) -> dict[str, Any] | None:
    """Le lieu nommé, ou la maison si `nom` est vide (« chez moi », « la maison » comptent comme vide)."""
    if not nom or nom.strip().lower() in ("maison", "la maison", "chez moi", "chez nous", "ici"):
        return maison()
    return lieu(nom)
