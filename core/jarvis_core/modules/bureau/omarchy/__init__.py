"""Module « omarchy » : manifeste (module.toml) et code de ses outils."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis_core.socle.registre.chargeur import Contexte


def setup(ctx: Contexte) -> None:
    """Les outils du module, donnés au registre (socle/registre/chargeur.py). Importés ici, au chargement.
    Fichiers partagés : ctx ne garde que les outils que module.toml range ici."""
    from jarvis_core.brain.omarchy_tools import list_apps, notify, open_app, open_url
    from jarvis_core.modules.bureau.mains.desktop_plus_tools import DESKTOP_PLUS_TOOLS
    from jarvis_core.modules.bureau.omarchy.applis_tools import APPLIS_TOOLS
    from jarvis_core.modules.bureau.omarchy.computer_tools import COMPUTER_TOOLS
    from jarvis_core.modules.dev.projets.dev_protocol_tools import DEV_PROTOCOL_TOOLS

    ctx.outil(list_apps, open_app, open_url, notify)
    ctx.outil(*APPLIS_TOOLS)
    ctx.outil(*COMPUTER_TOOLS)
    ctx.outil(*DESKTOP_PLUS_TOOLS)
    ctx.outil(*DEV_PROTOCOL_TOOLS)
