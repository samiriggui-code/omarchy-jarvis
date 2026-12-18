"""Module « cinema » : manifeste (module.toml) et code de ses outils."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis_core.socle.registre.chargeur import Contexte


def setup(ctx: Contexte) -> None:
    """Les outils du module, donnés au registre (socle/registre/chargeur.py). Importés ici, au chargement.
    Fichiers partagés : ctx ne garde que les outils que module.toml range ici."""
    from jarvis_core.modules.maison.cinema.freebox_tools import FREEBOX_TOOLS
    from jarvis_core.modules.maison.cinema.server_tools import SERVER_TOOLS
    from jarvis_core.modules.maison.cinema.streaming_tools import STREAMING_TOOLS
    from jarvis_core.modules.maison.cinema.tv_tools import TV_TOOLS
    from jarvis_core.modules.maison.home_assistant.house_tools import HOUSE_TOOLS

    ctx.outil(*FREEBOX_TOOLS)
    ctx.outil(*SERVER_TOOLS)
    ctx.outil(*STREAMING_TOOLS)
    ctx.outil(*TV_TOOLS)
    ctx.outil(*HOUSE_TOOLS)
