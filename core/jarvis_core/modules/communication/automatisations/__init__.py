"""Module « automatisations » : manifeste (module.toml) ; le code de son outil est dans `jarvis_core/automatisation/`."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis_core.socle.registre.chargeur import Contexte


def setup(ctx: Contexte) -> None:
    """L'outil du module, donné au registre (socle/registre/chargeur.py). Le registre ne charge ce module que si le
    réglage veilleur.automatisations est allumé (`[module] reglage`)."""
    from jarvis_core.automatisation.outils import AUTOMATISATIONS_TOOLS

    ctx.outil(*AUTOMATISATIONS_TOOLS)
