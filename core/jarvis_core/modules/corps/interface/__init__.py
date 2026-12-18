"""Module « interface » : manifeste (module.toml) et code de ses outils."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis_core.socle.registre.chargeur import Contexte


def setup(ctx: Contexte) -> None:
    """Les outils du module, donnés au registre (socle/registre/chargeur.py). Importés ici, au chargement.
    Fichiers partagés : ctx ne garde que les outils que module.toml range ici."""
    from jarvis_core.modules.bureau.mains.desktop_plus_tools import DESKTOP_PLUS_TOOLS
    from jarvis_core.modules.bureau.systeme.apps_tools import APPS_TOOLS
    from jarvis_core.modules.corps.interface.affichage_tools import AFFICHAGE_TOOLS
    from jarvis_core.modules.corps.interface.artifact_tools import ARTIFACT_TOOLS
    from jarvis_core.modules.corps.interface.diagram_tools import DIAGRAM_TOOLS
    from jarvis_core.modules.corps.interface.display_tools import DISPLAY_TOOLS
    from jarvis_core.modules.corps.interface.documentary_tools import DOCUMENTARY_TOOLS
    from jarvis_core.modules.corps.interface.sentinelle_tools import SENTINELLE_TOOLS

    ctx.outil(*AFFICHAGE_TOOLS)
    ctx.outil(*ARTIFACT_TOOLS)
    ctx.outil(*DIAGRAM_TOOLS)
    ctx.outil(*DISPLAY_TOOLS)
    ctx.outil(*DOCUMENTARY_TOOLS)
    ctx.outil(*SENTINELLE_TOOLS)
    ctx.outil(*DESKTOP_PLUS_TOOLS)
    ctx.outil(*APPS_TOOLS)
