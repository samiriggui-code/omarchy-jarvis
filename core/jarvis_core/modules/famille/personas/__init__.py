"""Module « personas » : manifeste (module.toml) et code de ses outils."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis_core.socle.registre.chargeur import Contexte


def setup(ctx: Contexte) -> None:
    """Les outils du module, donnés au registre (socle/registre/chargeur.py). Importés ici, au chargement."""
    from jarvis_core.modules.famille.personas.minuteur_tools import MINUTEUR_TOOLS
    from jarvis_core.modules.famille.personas.persona_tools import PERSONA_TOOLS
    from jarvis_core.modules.famille.personas.recette_tools import RECETTE_TOOLS
    from jarvis_core.modules.famille.personas.seance_tools import SEANCE_TOOLS

    ctx.outil(*MINUTEUR_TOOLS)
    ctx.outil(*PERSONA_TOOLS)
    ctx.outil(*RECETTE_TOOLS)
    ctx.outil(*SEANCE_TOOLS)
