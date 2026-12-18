"""Module « registre » : manifeste (module.toml) et l'outil satellites (le registre des satellites, son diagnostic)."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis_core.socle.registre.chargeur import Contexte


def setup(ctx: Contexte) -> None:
    """Les outils du module, donnés au registre (socle/registre/chargeur.py). Importés ici, au chargement."""
    from jarvis_core.modules.satellites.registre.satellites_tools import REGISTRE_TOOLS

    ctx.outil(*REGISTRE_TOOLS)
