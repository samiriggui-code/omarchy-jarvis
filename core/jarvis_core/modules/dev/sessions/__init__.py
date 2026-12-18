"""Module « sessions » : manifeste (module.toml) et code de ses outils."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis_core.socle.registre.chargeur import Contexte


def setup(ctx: Contexte) -> None:
    """Les outils du module, donnés au registre (socle/registre/chargeur.py). Importés ici, au chargement.
    Fichiers partagés : ctx ne garde que les outils que module.toml range ici."""
    from jarvis_core.modules.dev.sessions.agents_tools import AGENTS_TOOLS
    from jarvis_core.modules.dev.sessions.autark_tools import AUTARK_TOOLS
    from jarvis_core.modules.dev.sessions.forge_tools import FORGE_TOOLS
    from jarvis_core.modules.dev.sessions.hermes_tools import HERMES_TOOLS
    from jarvis_core.modules.dev.sessions.missions_tools import MISSIONS_TOOLS
    from jarvis_core.modules.dev.sessions.orchestrateur_tools import ORCHESTRATEUR_TOOLS
    from jarvis_core.modules.dev.sessions.sandbox_tools import SANDBOX_TOOLS
    from jarvis_core.modules.dev.sessions.studio_tools import STUDIO_TOOLS
    from jarvis_core.modules.memoire.memoire.notes_tools import NOTES_TOOLS

    ctx.outil(*AGENTS_TOOLS)
    ctx.outil(*AUTARK_TOOLS)
    ctx.outil(*FORGE_TOOLS)
    ctx.outil(*HERMES_TOOLS)
    ctx.outil(*MISSIONS_TOOLS)
    ctx.outil(*ORCHESTRATEUR_TOOLS)
    ctx.outil(*SANDBOX_TOOLS)
    ctx.outil(*STUDIO_TOOLS)
    ctx.outil(*NOTES_TOOLS)
