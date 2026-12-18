"""Module « scène » : manifeste (module.toml) et code de son outil."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis_core.socle.registre.chargeur import Contexte


def setup(ctx: Contexte) -> None:
    """L'outil du module, donné au registre (socle/registre/chargeur.py). Importé ici, au chargement."""
    from jarvis_core.modules.corps.scene.scene_tools import SCENE_TOOLS

    ctx.outil(*SCENE_TOOLS)
