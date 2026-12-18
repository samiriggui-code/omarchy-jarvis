"""Module « memoire » : manifeste (module.toml) et code de ses outils."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis_core.socle.registre.chargeur import Contexte


def setup(ctx: Contexte) -> None:
    """Les outils du module, donnés au registre (socle/registre/chargeur.py). Importés ici, au chargement."""
    from jarvis_core.modules.memoire.memoire.memoire_tools import MEMOIRE_TOOLS
    from jarvis_core.modules.memoire.memoire.notes_tools import NOTES_TOOLS

    ctx.outil(*MEMOIRE_TOOLS)
    ctx.outil(*NOTES_TOOLS)
