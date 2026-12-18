"""L'identifiant du tour en cours (brique B17 de docs/FEUILLE-DE-ROUTE-MOTEUR.md) : de quoi relier les journaux.

Trois journaux décrivent le même tour sans se connaître : le fil (`brain/fil.py` : la demande, la réponse, les outils),
la consommation (`claude-usage.jsonl` : le modèle, la durée, le coût) et la latence (`latence.jsonl`). Un identifiant
est tiré à l'ENTRÉE de chaque tour (`garde.fixer_origine`, là où l'origine est déjà fixée) ; chaque journal l'écrit
dans sa ligne (`etiquette()`), et `mesure/traces.py` s'en sert pour les relier sans deviner.

Tirer l'identifiant ne change rien. L'écrire dans les journaux est un réglage, coupé par défaut (`memoire.traces`,
JARVIS_TRACES) : coupé, les lignes des journaux sont exactement celles d'avant, et les traces se relient par l'heure.
"""

from __future__ import annotations

import secrets
import time

from jarvis_core.socle.util.env import lire_bool

_courant = ""
_provenance = ""


def nouveau(provenance: str = "") -> str:
    """Un tour commence : son identifiant (« 261121-181502-3fa9 » : le jour, l'heure, quatre signes au hasard).
    `provenance` : l'origine que la garde vient de fixer (voix, local, appareil, distant…), notée avec lui."""
    global _courant, _provenance
    _courant = f"{time.strftime('%y%m%d-%H%M%S')}-{secrets.token_hex(2)}"
    _provenance = provenance
    return _courant


def courant() -> str:
    """L'identifiant du tour en cours ; « » avant le premier tour."""
    return _courant


def actif() -> bool:
    return lire_bool("JARVIS_TRACES", False)


def etiquette() -> dict[str, str]:
    """Ce qu'un journal ajoute à sa ligne quand le réglage est allumé : `{"tour": …, "provenance": …}` ; sinon rien."""
    if not _courant or not actif():
        return {}
    return {"tour": _courant, **({"provenance": _provenance} if _provenance else {})}


def reset() -> None:
    """Remise à zéro (tests)."""
    global _courant, _provenance
    _courant = _provenance = ""
