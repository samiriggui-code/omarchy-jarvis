"""L'outil `veille` et les clics de la page (`veille etat`, `veille traiter <id>`).

Réservé au propriétaire, sur place. La page ne décide pas : elle demande l'état, et le Core le renvoie.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _text

from . import sources, stockage

ACTIONS = ("etat", "montrer", "relever", "traiter")
VIDE = {"compteurs": {"lus": 0, "ecartes": 0, "relies": 0, "ouvertes": 0}, "menaces": [], "journal": []}
Message = tuple[str, dict[str, Any]]


def acces_refuse(*, page: bool = False) -> str:
    """Vide si on est devant le PC et que ce n'est pas un enfant reconnu ; sinon la raison. `page` : un clic sur l'écran du PC."""
    from jarvis_core.agents import roles
    from jarvis_core.socle.securite import garde

    if roles.role_courant() == roles.ENFANT:             # 22/12 : même règle que le graphe et le check, ni visage ni voix demandés
        return "la veille n'est pas ouverte aux enfants"
    if not page and garde.origine_courante()[0] not in garde.SUR_PLACE:
        return "la veille ne s'affiche que sur l'écran du PC, devant le propriétaire"
    return ""


def _montrer(*, ouvrir: bool) -> bool:
    from jarvis_core.socle.util import ui_hook

    if ui_hook.emit is None:
        return False
    if ouvrir:
        ui_hook.emit({"t": "ui_cmd", "cmd": "open"})
    return ui_hook.show("veille_etat", ouvrir=ouvrir, **stockage.etat())


# Texte NEUF lu par le modèle (21/12).
@tool(
    "menaces",
    "La veille du propriétaire : menaces sur ses domaines, ses adresses et son réseau, dans la vue Veille. "
    "action etat : les menaces déjà relevées. action montrer : ouvre la vue. action relever : relit les sources "
    "maintenant (lecture seule, rien n'est bloqué). action traiter : `id` d'une menace qu'il a décidé de clore. "
    "N'invente pas de menace.",
    {"type": "object", "properties": {"action": {"type": "string", "enum": list(ACTIONS)}, "id": {"type": "string"}},
     "required": ["action"], "additionalProperties": False},
)
async def veille(a: dict[str, Any]) -> dict[str, Any]:
    refus = acces_refuse()
    if refus:
        return _text(refus, error=True)
    action = str(a.get("action") or "")
    if action == "etat":
        return _text(json.dumps(await asyncio.to_thread(stockage.etat), ensure_ascii=False))
    if action == "traiter":
        if not await asyncio.to_thread(stockage.traiter, str(a.get("id") or "")):
            return _text("menace inconnue", error=True)
    elif action == "relever":
        await asyncio.to_thread(sources.relever)
    elif action != "montrer":
        return _text("action : " + ", ".join(ACTIONS), error=True)
    vu = _montrer(ouvrir=True)
    return _text("veille affichée" if vu else "veille à jour ; l'interface n'est pas là")


async def commande(arg: str) -> list[Message]:
    """« veille <ordre> » venu de la page du PC : etat · traiter <id> · relever."""
    if refus := acces_refuse(page=True):
        return [("veille_etat", {"ouvrir": False, **VIDE, "refus": refus})]
    ordre, _, reste = arg.strip().partition(" ")
    if ordre == "traiter":
        await asyncio.to_thread(stockage.traiter, reste.strip())
    elif ordre == "relever":
        await asyncio.to_thread(sources.relever)
    elif ordre != "etat":
        return []
    return [("veille_etat", {"ouvrir": False, **await asyncio.to_thread(stockage.etat)})]


VEILLE_TOOLS = [veille]
__all__ = ["VEILLE_TOOLS", "commande", "acces_refuse"]
