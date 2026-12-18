"""L'outil `messageries` : l'état des bots Telegram et Discord de Jarvis (lecture seule ; `jarvis_core/messageries/`)."""
from __future__ import annotations

import time
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _text


def _il_y_a(t: float) -> str:
    if not t:
        return "aucun échange encore"
    s = int(time.time() - t)
    if s < 90:
        return "dernier échange à l'instant"
    if s < 5400:
        return f"dernier échange il y a {s // 60} min"
    return f"dernier échange à {time.strftime('%H:%M', time.localtime(t))}" + ("" if s < 86400 else
                                                                                time.strftime(" le %d/%m", time.localtime(t)))


def ligne(e: dict[str, Any]) -> str:
    nom = {"telegram": "Telegram", "discord": "Discord"}.get(e["canal"], e["canal"])
    if not e["actif"]:
        return f"{nom} · inactif ({e.get('manque') or 'non configuré'})"
    morceaux = [nom, "connecté" if e["connecte"] else ("pas connecté" + (f" : {e['erreur']}" if e.get("erreur") else "")),
                _il_y_a(e.get("dernier_echange") or 0)]
    if e.get("recus") or e.get("envoyes"):
        morceaux.append(f"{e['recus']} reçu(s), {e['envoyes']} envoyé(s)")
    if e.get("etrangers"):
        morceaux.append(f"{e['etrangers']} message(s) d'inconnus ignoré(s)")
    if e.get("reprises"):
        morceaux.append(f"{e['reprises']} reconnexion(s)")
    return " · ".join(morceaux)


@tool(
    "messageries",
    "L'état des bots de messagerie de Jarvis, Telegram et Discord : actifs ou non (et ce qui manque : jeton, "
    "identifiant du propriétaire), connectés, dernier échange, messages d'inconnus ignorés. Pour « mon bot Telegram "
    "marche ? », « Discord est connecté ? ». Lecture seule. Les bots ne répondent qu'au propriétaire ; ce qu'il y "
    "écrit est une demande à distance (aucune action critique) et ta réponse lui revient par écrit sur le même canal. "
    "Pour les activer : jeton du bot et identifiant du propriétaire dans la page Paramètres (outil parametres).",
    {"type": "object", "properties": {}, "additionalProperties": False},
)
async def messageries(_: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core import messageries as M

    return _text("\n".join(ligne(e) for e in M.etat()))


MESSAGERIES_TOOLS = [messageries]

__all__ = ["MESSAGERIES_TOOLS"]
