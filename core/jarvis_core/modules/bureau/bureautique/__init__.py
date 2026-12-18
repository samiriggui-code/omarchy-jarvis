"""Module « bureautique » : manifeste (module.toml) et code de ses outils."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis_core.socle.registre.chargeur import Contexte


def setup(ctx: Contexte) -> None:
    """Les outils du module, donnés au registre (socle/registre/chargeur.py). Importés ici, au chargement."""
    from jarvis_core.modules.bureau.bureautique.fichiers_tools import FICHIERS_TOOLS
    from jarvis_core.modules.bureau.bureautique.office_tools import OFFICE_TOOLS

    ctx.outil(*FICHIERS_TOOLS)
    ctx.outil(*OFFICE_TOOLS)
