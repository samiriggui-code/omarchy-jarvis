"""Les outils `accords` (ce qui attend l'accord du propriétaire, et qui a tranché) et `limite_usage` (la limite d'usage
du compte : où elle en est, ce qui reprendra seul, et l'annuler). À part de `accords.py` et `limite_usage.py`, qui
restent légers (sans le SDK de Claude)."""
from __future__ import annotations

import time
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _child, _text


@tool(
    "accords",
    "Les demandes qui attendent l'accord du propriétaire, quel que soit le canal (sa voix ici, l'interface, WhatsApp, "
    "les boutons Oui / Non d'une notification sur son téléphone), et les dernières tranchées : par qui, sur quel canal. "
    "Pour « qu'est-ce qui attend mon accord ? », « j'ai déjà répondu sur WhatsApp ? ». Lecture seule : cet outil "
    "n'accorde RIEN, ni pour toi ni pour personne. Une seule décision par demande : le premier canal qui répond "
    "l'emporte. Une action critique ne s'accorde que devant toi, de vive voix et face à la caméra.",
    {"type": "object", "properties": {"recentes": {"type": "boolean"}}, "additionalProperties": False},
)
async def accords(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.brain import accords as A

    attente = A.en_attente()
    lignes = [f"en attente · {d.quoi}" + (" · critique (voix et visage sur place)" if d.critique else "")
              + f" · encore {max(0, int(d.expire - time.time())) // 60} min" for d in attente]
    if a.get("recentes") or not attente:
        lignes += [f"{time.strftime('%H:%M', time.localtime(d.decide or d.cree))} · {d.quoi} · {A.phrase_decision(d)}"
                   for d in A.recentes(8) if not d.ouverte()]
    return _text("\n".join(lignes) if lignes else "aucune demande d'accord en attente")


@tool(
    "limite_usage",
    "La limite d'usage du compte Claude (fenêtre de 5 heures ou de la semaine). Quand tu l'atteins, Jarvis garde la "
    "demande en cours (ou met la mission en pause) et la relance SEUL à l'heure de remise à zéro, une seule fois. "
    "action etat : où en est la limite et ce qui reprendra, à quelle heure ; annuler : « annule la reprise », « laisse "
    "tomber, je verrai plus tard » (id facultatif ; sans id, toutes). Réponds en une phrase.",
    {"type": "object", "properties": {"action": {"type": "string", "enum": ["etat", "annuler"]}, "id": {"type": "string"}},
     "required": ["action"], "additionalProperties": False},
)
async def limite_usage(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.brain import limite_usage as L

    if a["action"] == "annuler":
        if _child():
            return _text("c'est un enfant qui parle : la reprise reste prévue", error=True)
        annules = L.annuler(str(a.get("id") or ""))
        if not annules:
            return _text("aucune reprise en attente" + (f" sous l'identifiant {a['id']}" if a.get("id") else ""))
        return _text(f"{len(annules)} reprise(s) annulée(s) : " + ", ".join(x.titre or x.cible[:60] for x in annules)
                     + ". Rien ne repartira seul.")
    fin = L.jusqu_a()
    attentes = L.en_attente()
    tete = (f"limite d'usage atteinte, remise à zéro vers {L.heure_fr(fin)}" if fin else
            "pas de limite d'usage connue en ce moment")
    if not attentes:
        return _text(tete + " ; rien en attente de reprise")
    return _text(tete + "\n" + "\n".join(
        f"{x.id} · {'mission' if x.quoi == 'mission' else 'demande'} « {x.titre or x.cible[:60]} » · reprise "
        + (L.heure_fr(x.a) if x.a else "manuelle") for x in attentes))


ACCORDS_TOOLS = [accords, limite_usage]

__all__ = ["ACCORDS_TOOLS"]
