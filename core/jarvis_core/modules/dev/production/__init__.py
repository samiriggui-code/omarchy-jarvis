"""Module « production » : manifeste (module.toml) et code de ses outils."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis_core.socle.registre.chargeur import Contexte


def setup(ctx: Contexte) -> None:
    """Les outils du module, donnés au registre (socle/registre/chargeur.py). Importés ici, au chargement.
    Fichiers partagés : ctx ne garde que les outils que module.toml range ici."""
    from jarvis_core.modules.dev.production.deployed_tools import DEPLOYED_TOOLS
    from jarvis_core.modules.dev.production.hostinger_tools import HOSTINGER_TOOLS
    from jarvis_core.modules.dev.projets.dev_tools import DEV_TOOLS
    from jarvis_core.modules.dev.projets.projets_tools import PROJETS_TOOLS

    ctx.outil(*DEPLOYED_TOOLS)
    ctx.outil(*HOSTINGER_TOOLS)
    ctx.outil(*DEV_TOOLS)
    ctx.outil(*PROJETS_TOOLS)
