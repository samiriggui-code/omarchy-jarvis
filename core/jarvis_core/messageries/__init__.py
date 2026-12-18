"""Les bots de messagerie de Jarvis : Telegram et Discord (3/11, repris de Cindy, `packages/lizi-im`).

Deux portes distantes vers Jarvis, ouvertes au seul propriétaire, et deux canaux de plus de la file d'accords unique
(`brain/accords.py`). Les règles communes sont dans `socle.py`, les transports dans `telegram.py` et `discord.py`.

Démarrage : `desktop_core.start_background` appelle `demarrer(tour)` ; chaque bot attend d'être configuré (jeton dans
le trousseau, identifiant du propriétaire dans les réglages), se connecte, et reprend seul après une coupure. Coller
un jeton dans la page Paramètres suffit : le bot se connecte dans la minute, sans redémarrer le Core.

`etat()` : l'état des canaux pour l'outil `messageries` (lecture seule) : actif, connecté, dernier échange, inconnus
ignorés. Jamais un identifiant, un jeton ni un message.

Léger à l'import (ni SDK de Claude ni websockets) : chargé au démarrage du Core.
"""
from __future__ import annotations

import logging
from typing import Any

from .socle import Canal, Tour

logger = logging.getLogger("jarvis.messageries")

_CANAUX: dict[str, Canal] = {}


def _classes() -> list[type[Canal]]:
    from .discord import Discord
    from .telegram import Telegram

    return [Telegram, Discord]


def demarrer(tour: Tour) -> list[Canal]:
    """Lance les bots (à appeler dans la boucle du Core). Un bot non configuré attend sans rien faire."""
    for cls in _classes():
        if cls.nom in _CANAUX:
            continue
        c = cls(tour)
        _CANAUX[cls.nom] = c
        c.demarrer()
    logger.info("messageries · %s", ", ".join(f"{c.nom} {'configuré' if c.configure() else 'en attente'}"
                                              for c in _CANAUX.values()))
    return list(_CANAUX.values())


async def arreter() -> None:
    for c in list(_CANAUX.values()):
        await c.arreter()
    _CANAUX.clear()


def canal(nom: str) -> Canal | None:
    return _CANAUX.get(nom)


def etat() -> list[dict[str, Any]]:
    """L'état de chaque canal (démarré ou non) : jamais d'identifiant, de jeton ni de contenu."""
    out = []
    for cls in _classes():
        c = _CANAUX.get(cls.nom)
        e = (c if c is not None else cls(None)).resume()
        e["demarre"] = c is not None
        out.append(e)
    return out


__all__ = ["demarrer", "arreter", "canal", "etat"]
