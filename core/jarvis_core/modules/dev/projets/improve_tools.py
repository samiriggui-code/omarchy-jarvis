"""L'outil `improve` : la boucle d'amélioration des projets (CDC §4.5), d'abord 304NotModified.

La logique (collecte par SSH, calculs, rapport, registre) est dans `ameliorations.py`, sans le SDK de Claude, pour que
le veilleur puisse lancer l'analyse du lundi sans le charger. Ici : les quatre actions à la voix.
"""
from __future__ import annotations

import json
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.brain import ameliorations as A
from jarvis_core.socle.securite import project_policy
from jarvis_core.socle.util._proc import _child, _text


def _projet(a: dict[str, Any]) -> str:
    nom = str(a.get("project") or "").strip()
    if not nom or nom.lower().replace(" ", "") in ("304", "304notmodified", "304notmodifed"):
        return A.PROJET_304
    return nom


@tool(
    "improve",
    "La boucle d'amélioration des projets du propriétaire, d'abord 304NotModified. Jarvis PROPOSE, il ne déploie "
    "jamais. action : "
    "analyse = lit l'activité de la semaine sur le VPS (lecture seule, le jeton reste sur le serveur), calcule les "
    "chiffres par domaine (cache, coût, latences, sans réponse, « pas utile », tendance) et écrit le rapport avec ses "
    "propositions P1..Pn dans Obsidian (« analyse 304 », « comment va 304 cette semaine ? ») ; résume ensuite à voix "
    "haute en deux ou trois phrases : le chiffre marquant et la proposition principale, et dis si l'analyse est "
    "tronquée ; "
    "list = les propositions en attente, tous projets (« quelles propositions en attente ? ») ; "
    "validate = « valide P2 » : la proposition `id` devient une consigne de l'atelier en mode protégé (branche "
    "jarvis/<sujet>, Claude Code sans git ni docker, vérifications) ; le commit attendra ensuite son « oui » (studio "
    "commit), la PR suit le chemin habituel ; "
    "reject = « refuse P3 » (raison facultative dans `reason`). Jamais de question ni de réponse d'utilisateur de 304 "
    "à voix haute : seulement des chiffres et des domaines.",
    {"type": "object", "properties": {"action": {"type": "string", "enum": ["analyse", "list", "validate", "reject"]},
                                      "project": {"type": "string"}, "id": {"type": "string"},
                                      "reason": {"type": "string"}},
     "required": ["action"], "additionalProperties": False},
)
async def improve(a: dict[str, Any]) -> dict[str, Any]:
    action = a.get("action")
    if _child() and action in ("analyse", "validate", "reject"):
        return _text("c'est un enfant qui parle : ça attendra papa ou maman.", error=True)
    projet = _projet(a)
    if action == "analyse":
        from jarvis_core.socle.util import ui_hook

        ui_hook.show("notice", text=f"Analyse de {projet} : lecture des chiffres de la semaine sur le VPS…")
        try:
            resume = await A.analyser(projet)
        except (A.CollecteImpossible, A.FuiteRefusee) as exc:
            return _text(f"analyse impossible : {exc}", error=True)
        return _text(json.dumps(resume, ensure_ascii=False)[:5000])
    if action == "list":
        for nom in {p["projet"] for p in A.propositions(en_attente=True)}:
            try:
                await A.suivre_pr(nom)
            except Exception:  # noqa: BLE001 — GitHub muet : on montre l'état connu
                pass
        props = [{"projet": p["projet"], "id": p["id"], "statut": p["statut"], "titre": p["titre"],
                  "semaine": p.get("semaine"), **({"branche": p["branche"]} if p.get("branche") else {}),
                  **({"pr": p["pr"]} if p.get("pr") else {})}
                 for p in A.propositions(None if not a.get("project") else projet, en_attente=True)]
        if not props:
            return _text("aucune proposition en attente")
        return _text(json.dumps({"en_attente": props}, ensure_ascii=False)[:5000])
    ident = str(a.get("id") or "").strip()
    p = A.trouver(projet, ident)
    if p is None:
        return _text(f"pas de proposition {ident or '(sans id)'} pour {projet}", error=True)
    if action == "reject":
        if p["statut"] not in A.EN_ATTENTE:
            return _text(f"{p['id']} est déjà {p['statut']}", error=True)
        A.changer_statut(projet, p["id"], "refusée", raison=str(a.get("reason") or "")[:300])
        return _text(f"{p['id']} refusée et notée au registre. Dis-le en une phrase.")
    if action == "validate":
        if p["statut"] != "proposée":
            return _text(f"{p['id']} est déjà {p['statut']}", error=True)
        if not project_policy.is_protected(projet):
            return _text(f"{projet} n'est pas un projet protégé : la boucle ne lance rien hors du mode protégé.", error=True)
        from jarvis_core.modules.dev.sessions.studio_tools import studio

        texte = A.consigne(p)
        out = await studio.handler({"action": "task", "name": projet, "text": texte})
        if out.get("is_error"):
            return _text(f"{p['id']} n'est pas lancée : " + out["content"][0]["text"], error=True)
        A.changer_statut(projet, p["id"], "validée", branche=project_policy.work_branch(texte))
        return _text(f"{p['id']} validée : consigne confiée à Claude Code sur une branche jarvis/ du projet {projet}, "
                     "en mode protégé. Rien ne sera commité sans ton oui, rien ne sera déployé. Dis-le en une phrase.")
    return _text("action inconnue", error=True)


IMPROVE_TOOLS = [improve]

__all__ = ["IMPROVE_TOOLS"]
