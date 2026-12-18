"""Cache des sources : une lecture par fenêtre, et l'ancienne donnée (marquée périmée) si la source tombe.

Chaque résultat porte `source`, `maj` (heure de la donnée), `age_s`, `perime` et `erreur` :
le cerveau peut dire « d'après l'USGS, il y a 12 minutes » ou « l'USGS ne répond pas depuis 2 h ».
"""
from __future__ import annotations

import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable

_verrou = threading.Lock()
_memo: dict[str, tuple[float, Any]] = {}       # clé -> (heure de lecture, données brutes analysées)
_echecs: dict[str, tuple[float, str]] = {}     # clé -> (heure, raison) du dernier échec


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds")


def lire(cle: str, ttl_s: float, charger: Callable[[], Any], source: str) -> dict[str, Any]:
    """Données de `charger()` (appelé au plus une fois par `ttl_s`), enveloppées avec leur fraîcheur."""
    maintenant = time.time()
    with _verrou:
        memo = _memo.get(cle)
    if memo and maintenant - memo[0] < ttl_s:
        return _enveloppe(source, memo, maintenant, None)
    try:
        donnees = charger()
    except Exception as e:                       # réseau, format : on ne devine rien
        raison = f"{type(e).__name__}: {e}"[:200]
        with _verrou:
            _echecs[cle] = (maintenant, raison)
        return _enveloppe(source, memo, maintenant, raison)
    with _verrou:
        _memo[cle] = (maintenant, donnees)
        _echecs.pop(cle, None)
    return _enveloppe(source, (maintenant, donnees), maintenant, None)


def _enveloppe(source: str, memo: tuple[float, Any] | None, maintenant: float, erreur: str | None) -> dict[str, Any]:
    if memo is None:
        return {"source": source, "maj": None, "age_s": None, "perime": True, "erreur": erreur or "jamais lu", "donnees": None}
    return {"source": source, "maj": _iso(memo[0]), "age_s": int(maintenant - memo[0]),
            "perime": erreur is not None, "erreur": erreur, "donnees": memo[1]}


def vider() -> None:
    with _verrou:
        _memo.clear()
        _echecs.clear()
