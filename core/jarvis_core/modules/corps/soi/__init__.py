"""Module « soi » : manifeste (module.toml) et code de ses outils."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis_core.socle.registre.chargeur import Contexte


def setup(ctx: Contexte) -> None:
    """Les outils du module, donnés au registre (socle/registre/chargeur.py). Importés ici, au chargement.
    Fichiers partagés : ctx ne garde que les outils que module.toml range ici."""
    from jarvis_core.modules.bureau.mains.desktop_plus_tools import DESKTOP_PLUS_TOOLS
    from jarvis_core.modules.corps.soi.accords_tools import ACCORDS_TOOLS
    from jarvis_core.modules.corps.soi.brief_tools import BRIEF_TOOLS
    from jarvis_core.modules.corps.soi.evenements_tools import EVENEMENTS_TOOLS
    from jarvis_core.modules.corps.soi.journee_tools import JOURNEE_TOOLS
    from jarvis_core.modules.corps.soi.parametres_tools import PARAMETRES_TOOLS
    from jarvis_core.modules.corps.soi.presentation import PRESENTATION_TOOLS
    from jarvis_core.modules.corps.soi.self_tools import SELF_TOOLS
    from jarvis_core.modules.dev.sessions.studio_tools import STUDIO_TOOLS

    ctx.outil(*ACCORDS_TOOLS)
    ctx.outil(*BRIEF_TOOLS)
    ctx.outil(*EVENEMENTS_TOOLS)
    ctx.outil(*JOURNEE_TOOLS)
    ctx.outil(*PARAMETRES_TOOLS)
    ctx.outil(*PRESENTATION_TOOLS)
    ctx.outil(*SELF_TOOLS)
    ctx.outil(*DESKTOP_PLUS_TOOLS)
    ctx.outil(*STUDIO_TOOLS)
