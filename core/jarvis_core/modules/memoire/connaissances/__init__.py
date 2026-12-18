"""Module « connaissances » : manifeste (module.toml) ; le code de ses outils est dans `jarvis_core/memoire/connaissances/`."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis_core.socle.registre.chargeur import Contexte


def setup(ctx: Contexte) -> None:
    """Les outils du module, donnés au registre (socle/registre/chargeur.py). Le registre ne charge ce module que si le
    réglage connaissances.actif est allumé (`[module] reglage`). Aucun fil n'est lancé ici (le registre charge aussi
    les modules coupés pour les vérifier) : la file d'indexation part au premier usage."""
    from jarvis_core.memoire.connaissances.outils import CONNAISSANCES_TOOLS

    ctx.outil(*CONNAISSANCES_TOOLS)
