"""Module « appareils » : manifeste (module.toml), bibliothèque des fiches et inventaire de la maison."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis_core.socle.registre.chargeur import Contexte


def setup(ctx: Contexte) -> None:
    """Les outils du module, donnés au registre (socle/registre/chargeur.py). Importés ici, au chargement."""
    from jarvis_core.modules.maison.appareils.maison_tools import MAISON_TOOLS

    ctx.outil(*MAISON_TOOLS)
