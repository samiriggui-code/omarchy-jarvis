"""L'outil `evenements` (« qu'est-ce qui s'est passé ? ») : lit le bus `evenements.py`, à part pour que le bus reste
léger (sans le SDK de Claude) au démarrage du veilleur."""
from __future__ import annotations

import time
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.brain.evenements import historique


@tool(
    "evenements",
    "Ce qui s'est passé de lui-même dans la maison et sur les machines : les évènements signalés par les modules "
    "(nouvel appareil sur le réseau, serveur Plex tombé ou revenu, mission terminée, et demain caméras, imprimante 3D, "
    "voiture). Pour « qu'est-ce qui s'est passé ? », « des nouvelles pendant mon absence ? », « des alertes ? ». "
    "heures (24 par défaut), source (facultatif : reseau, plex, mission…). Résume à voix haute, du plus important au "
    "moins important, avec l'heure.",
    {"type": "object", "properties": {"heures": {"type": "number"}, "source": {"type": "string"}},
     "additionalProperties": False},
)
async def evenements(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.util._proc import _text

    try:
        heures = float(a.get("heures") or 24)
    except (TypeError, ValueError):
        heures = 24.0
    source = str(a.get("source") or "").strip().lower()
    evs = [e for e in historique(50, depuis_s=heures * 3600) if not source or e.source == source]
    if not evs:
        return _text(f"aucun évènement depuis {int(heures)} heure(s)" + (f" pour « {source} »" if source else ""))
    evs.sort(key=lambda e: (-e.priorite, -e.quand))
    return _text("\n".join(f"{time.strftime('%d/%m %H:%M', time.localtime(e.quand))} · {e.source} · p{e.priorite} · {e.texte}"
                           for e in evs[:20]))


EVENEMENTS_TOOLS = [evenements]

__all__ = ["EVENEMENTS_TOOLS"]
