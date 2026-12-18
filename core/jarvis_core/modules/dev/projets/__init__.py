"""Module « projets » : manifeste (module.toml) et code de ses outils."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis_core.socle.registre.chargeur import Contexte


def setup(ctx: Contexte) -> None:
    """Les outils du module, donnés au registre (socle/registre/chargeur.py). Importés ici, au chargement."""
    from jarvis_core.modules.dev.projets.atelier_tools import ATELIER_TOOLS
    from jarvis_core.modules.dev.projets.dev_protocol_tools import DEV_PROTOCOL_TOOLS
    from jarvis_core.modules.dev.projets.dev_tools import DEV_TOOLS
    from jarvis_core.modules.dev.projets.improve_tools import IMPROVE_TOOLS
    from jarvis_core.modules.dev.projets.projets_tools import PROJETS_TOOLS

    ctx.outil(*ATELIER_TOOLS)
    ctx.outil(*DEV_PROTOCOL_TOOLS)
    ctx.outil(*DEV_TOOLS)
    ctx.outil(*IMPROVE_TOOLS)
    ctx.outil(*PROJETS_TOOLS)
