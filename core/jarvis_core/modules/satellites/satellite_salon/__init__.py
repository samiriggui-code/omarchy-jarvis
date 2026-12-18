"""Module « satellite_salon » : manifeste (module.toml) et code de ses outils."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis_core.socle.registre.chargeur import Contexte


def setup(ctx: Contexte) -> None:
    """Les outils du module, donnés au registre (socle/registre/chargeur.py). Importés ici, au chargement."""
    from jarvis_core.modules.satellites.satellite_salon.pi_tools import PI_TOOLS
    from jarvis_core.modules.satellites.satellite_salon.satellite_tools import SATELLITE_TOOLS

    ctx.outil(*PI_TOOLS)
    ctx.outil(*SATELLITE_TOOLS)
