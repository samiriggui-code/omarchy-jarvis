"""Module « graphe » : manifeste (module.toml), stockage (stockage.py), outil et clics de l'écran (graphe_tools.py)."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis_core.socle.registre.chargeur import Contexte


def setup(ctx: Contexte) -> None:
    """Les outils du module, donnés au registre (socle/registre/chargeur.py). Importés ici, au chargement."""
    from jarvis_core.modules.memoire.graphe.graphe_tools import GRAPHE_TOOLS

    ctx.outil(*GRAPHE_TOOLS)
