"""Une Sentinelle de Matrix en 3D dans l'interface (scène « sentinelle », rendue par Sentinelle.tsx en three.js).

Modèle procédural animé : tête métallique segmentée, grappe d'yeux rouges, mandibules, seize tentacules articulés
qui ondulent, devant une pluie de code Matrix ; la caméra se balance lentement devant elle.
"""
from __future__ import annotations

from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _text


@tool(
    "sentinelle",
    "Affiche dans l'interface une Sentinelle de Matrix (la machine-calamar aux yeux rouges) en 3D animée : "
    "action montrer pour l'ouvrir, fermer pour la retirer. Tu la commentes ensuite à ta façon "
    "(ce qu'on voit : la grappe d'yeux, les tentacules, la pluie de code), sans réciter.",
    {"type": "object", "properties": {"action": {"type": "string", "enum": ["montrer", "fermer"]}},
     "required": ["action"], "additionalProperties": False},
)
async def sentinelle(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.util import ui_hook

    if a.get("action") == "fermer":
        ui_hook.show("ui_layout", op="fermer", id="md-sentinelle")
        return _text("Sentinelle retirée de l'écran")
    if ui_hook.emit is not None:
        ui_hook.emit({"t": "ui_cmd", "cmd": "open"})
    ui_hook.show("sentinelle")
    return _text("Sentinelle affichée à droite : modèle 3D animé (tête segmentée, onze yeux rouges, seize tentacules "
                 "articulés, quatre mandibules) devant une pluie de code Matrix ; la caméra se balance devant elle.")


SENTINELLE_TOOLS = [sentinelle]

__all__ = ["SENTINELLE_TOOLS"]
