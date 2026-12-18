"""Module « monde » : manifeste (module.toml) et code de ses outils."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis_core.socle.registre.chargeur import Contexte


def setup(ctx: Contexte) -> None:
    """Les outils du module, donnés au registre (socle/registre/chargeur.py). Importés ici, au chargement."""
    from jarvis_core.modules.monde.monde.actus_tools import ACTUS_TOOLS
    from jarvis_core.modules.monde.monde.monde_tools import MONDE_TOOLS
    from jarvis_core.modules.monde.monde.watch_tools import WATCH_TOOLS

    ctx.outil(*ACTUS_TOOLS)
    ctx.outil(*MONDE_TOOLS)
    ctx.outil(*WATCH_TOOLS)
