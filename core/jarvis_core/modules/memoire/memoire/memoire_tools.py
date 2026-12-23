"""Outil `memoire_retenir` : Jarvis retient pour toujours ce que Samir décide.

Le texte est rangé dans l'aile « decisions » du palais (journal/decisions/AAAA-MM-JJ_HHMM-….md), daté, après la garde
mémoire (secrets masqués, injections retirées), puis indexé tout de suite : « pourquoi a-t-on écarté Redis ? » retrouve la
réponse par le sens (palace_query). Rien n'est jamais supprimé.
"""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.securite.garde import TEXTE_VOIX_INCONNUE
from jarvis_core.socle.util._proc import _child, _text

_KINDS = ("decision", "idee", "fait", "preference", "regle")


@tool(
    "memoire_retenir",
    "Retient POUR TOUJOURS ce que %OWNER% décide ou t'apprend, dans ta mémoire (retrouvable plus tard avec palace_query). "
    "À appeler dès qu'il tranche, choisit, écarte, fixe une règle ou dit « retiens », « note cette décision », "
    "« n'oublie pas », « on garde / on abandonne… » : `kind` = decision, idee, fait, preference ou regle ; `text` = la "
    "décision AVEC son pourquoi, en une ou deux phrases complètes, sans secret ; `project` = le projet concerné s'il y en a "
    "un (IchiVol, 304NotModified, AUTARK, nd-prestige, Jarvis…). Dis simplement « retenu » ensuite.",
    {"type": "object", "properties": {"kind": {"type": "string", "enum": list(_KINDS)}, "text": {"type": "string"},
                                      "project": {"type": "string"}},
     "required": ["kind", "text"], "additionalProperties": False},
)
async def memoire_retenir(a: dict[str, Any]) -> dict[str, Any]:
    if _child():
        return _text("c'est un enfant qui parle : seule une grande personne fixe une décision à retenir.", error=True)
    kind = str(a.get("kind") or "decision").lower()
    text = str(a.get("text") or "").strip()
    if kind not in _KINDS:
        kind = "decision"
    if len(text) < 8:
        return _text("le texte à retenir est trop court : donne la décision avec son pourquoi.", error=True)
    from jarvis_core.brain import memory_feed
    from jarvis_core.memoire import FOYER, Portee, acces, memoire

    d = acces.demandeur()
    if d.role == acces.INVITE:
        return _text(TEXTE_VOIX_INCONNUE, error=True)
    if de := acces.auteur(d):          # un autre adulte : c'est à lui, pas une décision de la maison
        await asyncio.to_thread(memoire().retenir, Portee.personne(de), text)
        return _text("retenu, en privé : seule sa voix pourra l'entendre.")      # texte NEUF lu par le modèle

    projet = str(a.get("project") or "").strip()
    # La mémoire unique (étape 8b) range au journal des décisions, comme avant (`memory_feed.remember`).
    s = await asyncio.to_thread(memoire().retenir, Portee.projet(projet) if projet else FOYER, text, genre=kind)
    f = Path(s.ref)
    asyncio.ensure_future(memory_feed._index())           # indexée dans le palais sans attendre le relevé suivant
    if kind == "decision" and str(a.get("project") or "").strip():
        from jarvis_core.brain.voix import cue

        cue("mission_dev_decision_saved")  # « Décision consignée au journal du projet. »
    return _text(f"retenu : {f.name}. Elle sera retrouvable par palace_query dans une minute.")


MEMOIRE_TOOLS = [memoire_retenir]

__all__ = ["MEMOIRE_TOOLS"]
