"""Module « agenda » : manifeste (module.toml) et code de ses outils."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis_core.socle.registre.chargeur import Contexte


def setup(ctx: Contexte) -> None:
    """Les outils du module, donnés au registre (socle/registre/chargeur.py). Importés ici, au chargement.
    Fichiers partagés : ctx ne garde que les outils que module.toml range ici."""
    from jarvis_core.modules.communication.agenda.reminder_tools import REMINDER_TOOLS
    from jarvis_core.modules.communication.agenda.routines_tools import ROUTINES_TOOLS
    from jarvis_core.modules.communication.messages.mail_tools import MAIL_TOOLS

    ctx.outil(*REMINDER_TOOLS)
    ctx.outil(*ROUTINES_TOOLS)
    ctx.outil(*MAIL_TOOLS)
