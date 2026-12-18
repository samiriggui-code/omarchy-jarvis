"""Module « home_assistant » : manifeste (module.toml) et lecture du registre de Home Assistant (registre.py)."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis_core.socle.registre.chargeur import Contexte


def setup(ctx: Contexte) -> None:
    """Les outils du module, donnés au registre (socle/registre/chargeur.py). Importés ici, au chargement."""
    from jarvis_core.modules.maison.home_assistant.house_tools import HOUSE_TOOLS

    ctx.outil(*HOUSE_TOOLS)
