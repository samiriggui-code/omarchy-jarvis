"""Module « reseau » : manifeste (module.toml) et découverte du réseau local (decouverte.py)."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis_core.socle.registre.chargeur import Contexte


def setup(ctx: Contexte) -> None:
    """Les outils du module, donnés au registre (socle/registre/chargeur.py). Importés ici, au chargement.
    Fichiers partagés : ctx ne garde que les outils que module.toml range ici."""
    from jarvis_core.modules.bureau.mains.desktop_plus_tools import DESKTOP_PLUS_TOOLS

    ctx.outil(*DESKTOP_PLUS_TOOLS)
