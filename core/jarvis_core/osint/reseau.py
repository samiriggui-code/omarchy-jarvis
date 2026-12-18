"""Le seul chemin vers Internet du paquet osint : liste blanche, HTTPS, en-têtes honnêtes.

Contrairement à OSIRIS (`src/lib/stealthFetch.ts`), on ne falsifie ni `X-Forwarded-For` ni le User-Agent :
les fournisseurs savent qui les appelle, et on respecte leurs quotas grâce au cache (`cache.py`).
"""
from __future__ import annotations

import time
from collections import deque
from typing import Callable
from urllib import parse, request

# Hôtes autorisés : rien d'autre ne sort (OSINT_INTEGRATION §6).
HOTES = frozenset({
    "earthquake.usgs.gov",          # séismes
    "www.gdacs.org",                # catastrophes
    "firms.modaps.eosdis.nasa.gov",  # feux
    "api.adsb.lol",                 # avions (déjà utilisé par surfaces/uiproxy.py)
    "geocoding-api.open-meteo.com",  # nom de lieu → position (déjà utilisé par brain/weather_tools.py)
    "api-adresse.data.gouv.fr",     # adresse de la maison → position, une seule fois (osint/lieux.py)
})
UA = "jarvis-os/1.0 (assistant local)"
TAILLE_MAX = 30 * 1024 * 1024
DELAI_S = 15

# Derniers appels (hôte, chemin, statut) pour le diagnostic et les tests ; jamais de paramètre privé.
JOURNAL: deque[tuple[float, str, str, str]] = deque(maxlen=200)


class Refuse(ValueError):
    """Adresse hors liste blanche ou non HTTPS."""


def _ouvrir(req: request.Request, delai: float) -> bytes:
    with request.urlopen(req, timeout=delai) as r:
        data = r.read(TAILLE_MAX + 1)
    if len(data) > TAILLE_MAX:
        raise ValueError("réponse trop grosse")
    return data


ouvrir: Callable[[request.Request, float], bytes] = _ouvrir   # remplacé par les tests


def verifier(url: str) -> parse.SplitResult:
    u = parse.urlsplit(url)
    if u.scheme != "https":
        raise Refuse(f"HTTPS obligatoire : {u.scheme}://{u.hostname}")
    if u.hostname not in HOTES or u.username or u.password or (u.port not in (None, 443)):
        raise Refuse(f"hôte non autorisé : {u.hostname}")
    return u


def lire(url: str, delai: float = DELAI_S) -> bytes:
    u = verifier(url)
    req = request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "identity"})
    try:
        data = ouvrir(req, delai)
    except Exception as e:
        JOURNAL.append((time.time(), u.hostname or "", u.path, type(e).__name__))
        raise
    JOURNAL.append((time.time(), u.hostname or "", u.path, "ok"))
    return data
