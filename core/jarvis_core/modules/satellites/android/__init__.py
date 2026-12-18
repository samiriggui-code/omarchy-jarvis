"""Module « android » : manifeste (module.toml) et code de ses outils."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis_core.socle.registre.chargeur import Contexte


def setup(ctx: Contexte) -> None:
    """Les outils du module, donnés au registre (socle/registre/chargeur.py). Importés ici, au chargement."""
    from jarvis_core.modules.satellites.android.android_tools import ANDROID_TOOLS
    from jarvis_core.modules.satellites.android.tablettes_tools import TABLETTES_TOOLS

    ctx.outil(*ANDROID_TOOLS)
    ctx.outil(*TABLETTES_TOOLS)
