"""Module « veille » : manifeste, stockage, sources, tri, outil et clics de l'écran."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis_core.socle.registre.chargeur import Contexte


def setup(ctx: Contexte) -> None:
    """Les outils du module, donnés au registre. Importés ici, au chargement."""
    from jarvis_core.modules.monde.veille.veille_tools import VEILLE_TOOLS

    ctx.outil(*VEILLE_TOOLS)
