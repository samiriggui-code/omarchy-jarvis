"""Module « ecole » : manifeste (module.toml) et code de ses outils."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis_core.socle.registre.chargeur import Contexte


def setup(ctx: Contexte) -> None:
    """Les outils du module, donnés au registre (socle/registre/chargeur.py). Importés ici, au chargement. Le réglage
    famille.programme_scolaire (coupé par défaut) ajoute à revision l'action `programme` (programme.py)."""
    from jarvis_core.modules.famille.ecole.programme import outils
    from jarvis_core.modules.famille.ecole.school_tools import SCHOOL_TOOLS

    ctx.outil(*outils(SCHOOL_TOOLS))
