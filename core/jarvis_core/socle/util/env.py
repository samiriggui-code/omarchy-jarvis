"""Lecture typée d'un réglage d'environnement, écrite une seule fois (avant l'étape 5B : `_env_float` ×6, `_env_int` ×2).

Un réglage absent, vide ou illisible donne la valeur par défaut, jamais une exception. Les noms lus ici doivent être
déclarés dans le schéma de `socle/config/config.py` (vérifié par `tests/socle/test_reglages_declares.py`).
"""

from __future__ import annotations

import os
from pathlib import Path

_VRAI = frozenset({"1", "true", "vrai", "oui", "yes", "on"})
_FAUX = frozenset({"0", "false", "faux", "non", "no", "off"})


def lire_float(nom: str, defaut: float) -> float:
    """Le réglage en nombre décimal ; absent, vide ou illisible : `defaut`."""
    try:
        return float(os.environ.get(nom) or defaut)
    except ValueError:
        return defaut


def lire_entier(nom: str, defaut: int) -> int:
    """Le réglage en nombre entier ; absent, vide ou illisible (« 2.5 », « abc ») : `defaut`."""
    try:
        return int(os.environ.get(nom) or defaut)
    except ValueError:
        return defaut


def lire_bool(nom: str, defaut: bool) -> bool:
    """Le réglage en oui/non (« 1 », « true », « oui », « on » / « 0 », « false », « non », « off ») ; sinon `defaut`."""
    brut = (os.environ.get(nom) or "").strip().lower()
    if brut in _VRAI:
        return True
    if brut in _FAUX:
        return False
    return defaut


def dossier_etat() -> Path:
    """L'état de Jarvis (brief en cours, consommation, chantier…). Les tests en prennent un autre (JARVIS_ETAT) : le 22/12,
    ils laissaient un faux « brief en pause » et de fausses lignes de consommation chez le vrai Jarvis."""
    return Path(os.environ.get("JARVIS_ETAT") or Path.home() / ".local/state/jarvis")
