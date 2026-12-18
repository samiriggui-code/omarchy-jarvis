"""Module « messages » : manifeste (module.toml) et code de ses outils."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis_core.socle.registre.chargeur import Contexte


def setup(ctx: Contexte) -> None:
    """Les outils du module, donnés au registre (socle/registre/chargeur.py). Importés ici, au chargement."""
    from jarvis_core.modules.communication.messages.contacts_tools import CONTACTS_TOOLS
    from jarvis_core.modules.communication.messages.dialogue_tools import DIALOGUE_TOOLS
    from jarvis_core.modules.communication.messages.mail_tools import MAIL_TOOLS
    from jarvis_core.modules.communication.messages.messageries_tools import MESSAGERIES_TOOLS
    from jarvis_core.modules.communication.messages.ntfy_tools import NTFY_TOOLS
    from jarvis_core.modules.communication.messages.social_tools import SOCIAL_TOOLS
    from jarvis_core.modules.communication.messages.whatsapp_tools import WHATSAPP_TOOLS

    ctx.outil(*CONTACTS_TOOLS)
    ctx.outil(*DIALOGUE_TOOLS)
    ctx.outil(*MAIL_TOOLS)
    ctx.outil(*MESSAGERIES_TOOLS)
    ctx.outil(*NTFY_TOOLS)
    ctx.outil(*SOCIAL_TOOLS)
    ctx.outil(*WHATSAPP_TOOLS)
