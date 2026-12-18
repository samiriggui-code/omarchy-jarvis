"""L'outil `automatisations` (étape 8B) : lister tout ce qui est planifié, créer, modifier, supprimer une automatisation.

Offert au cerveau seulement si le réglage `veilleur.automatisations` (JARVIS_AUTOMATISATIONS) est allumé : son module
(`modules/communication/automatisations/module.toml`, `[module] reglage`) est coupé tant qu'il est faux.
Créer, modifier, supprimer : accord du propriétaire (owner_gate), refusé à un enfant ; la garde le refuse aussi à une
routine, une mission ou une automatisation (origine PLANIFIE : personne pour dire oui).
"""

from __future__ import annotations

import json
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _child, _text

# Texte NEUF lu par le modèle (seulement quand JARVIS_AUTOMATISATIONS est allumé).
DESCRIPTION = (
    "Automatisations : une tâche que Jarvis fait SEUL à un moment donné, puis rend son résultat. action lister : tout "
    "ce qui est planifié (automatisations, routines, rappels, minuteurs) avec la prochaine échéance. action creer : "
    "declencheur = « cron:0 7 * * 1-5 » (minute heure jour mois jour-de-semaine), « interval:30m », "
    "« date:2026-11-18T07:00 » (une fois) ou « evenement:<source>/<type> » ; phrase = ce que Jarvis doit faire (une "
    "mission en LECTURE SEULE), avec expert = l'expert à qui la confier (facultatif), OU outil + arguments = un outil de "
    "Jarvis appelé tel quel (lecture seulement : la garde refuse toute action critique ou qui demande un accord) ; "
    "destination = voix, notification, ecran ou aucune ; nom court (facultatif). Relis-lui le moment compris et ce qui "
    "sera fait, à voix haute : il doit dire oui. modifier (automatisation = son identifiant ou un bout de son nom ; "
    "les champs à changer ; actif = false pour la mettre en pause) et supprimer : son accord aussi. Pour une tâche "
    "dite en français à heure fixe, l'outil routines reste le bon ; un rappel unique : remind. Réponds court."
)


def _date(t: Any) -> str:
    return t.strftime("%d/%m %H:%M") if t is not None else "—"


def _ligne(a: Any, prochaine: Any) -> str:
    from jarvis_core.automatisation import declencheurs as D

    quand = D.decrire(a.declencheur) if a.declencheur else (a.note or "?")
    etat = "" if a.actif else " · en pause"
    return (
        f"{a.id} · {a.source} · {a.libelle()[:60]} · {quand} · {a.destination}{etat} · prochaine : {_date(prochaine)}"
    )


def _action_depuis(a: dict[str, Any], base: Any = None) -> Any:
    from jarvis_core.automatisation import modele as Mo

    phrase = " ".join(str(a.get("phrase") or "").split())
    outil = str(a.get("outil") or "").strip()
    if not phrase and not outil and base is not None:
        act = Mo.Action.depuis(base.__dict__)
        if "expert" in a:
            act.expert = str(a.get("expert") or "")
        if isinstance(a.get("arguments"), dict) and act.type == Mo.OUTIL:
            act.arguments = dict(a["arguments"])
        return act
    if outil:
        args = a.get("arguments")
        return Mo.Action(Mo.OUTIL, outil=outil, arguments=dict(args) if isinstance(args, dict) else {})
    return Mo.Action(Mo.PHRASE, texte=phrase, expert=str(a.get("expert") or "").strip())


def _empreinte(x: Any) -> str:
    return json.dumps(
        {"d": x.declencheur, "a": x.action.__dict__, "o": x.destination, "n": x.nom, "on": x.actif},
        ensure_ascii=False,
        sort_keys=True,
    )


@tool(
    "automatisations",
    DESCRIPTION,
    {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["lister", "creer", "modifier", "supprimer"]},
            "automatisation": {"type": "string"},
            "nom": {"type": "string"},
            "declencheur": {"type": "string"},
            "phrase": {"type": "string"},
            "expert": {"type": "string"},
            "outil": {"type": "string"},
            "arguments": {"type": "object"},
            "destination": {"type": "string", "enum": ["voix", "notification", "ecran", "aucune"]},
            "actif": {"type": "boolean"},
        },
        "required": ["action"],
        "additionalProperties": False,
    },
)
async def automatisations(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.automatisation import declencheurs as D
    from jarvis_core.automatisation import modele as Mo
    from jarvis_core.automatisation import planificateur, sources
    from jarvis_core.socle.securite import owner_gate

    action = a["action"]
    if action != "lister" and _child():
        return _text("c'est un enfant qui parle : les automatisations de papa ou maman ne se changent pas", error=True)
    if action == "lister":
        tout = await sources.toutes()
        if not tout:
            return _text("rien de planifié")
        return _text("\n".join(_ligne(x, sources.prochaine(x)) for x in tout))
    if action == "creer":
        nouvelle = Mo.Automatisation(
            id=Mo.nouvel_id(),
            declencheur=str(a.get("declencheur") or ""),
            action=_action_depuis(a),
            destination=str(a.get("destination") or Mo.VOIX),
            nom=" ".join(str(a.get("nom") or "").split()),
        )
        try:
            Mo.valider(nouvelle)
        except Mo.AutomatisationInvalide as exc:
            return _text(f"automatisation pas comprise : {exc}", error=True)
        quand = D.decrire(nouvelle.declencheur)
        resume = f"{quand}, {nouvelle.action.resume()}, résultat : {nouvelle.destination}"
        if refus := owner_gate.require("automatisation_creer", _empreinte(nouvelle), what=f"l'automatisation {resume}"):
            prochaine = sources.prochaine(nouvelle)
            return _text(f"Compris : {resume} (la prochaine fois : {_date(prochaine)}). " + refus)
        rangees = Mo.charger()
        rangees[nouvelle.id] = nouvelle
        Mo.sauver(rangees)
        Mo.noter(nouvelle.id, "créée", resume)
        planificateur.recharger()
        en_marche = "" if planificateur.actif() else " (le planificateur du Core est coupé : rien ne partira)"
        return _text(
            f"automatisation créée ({nouvelle.id}) : {resume}. Prochaine fois : "
            f"{_date(sources.prochaine(nouvelle))}{en_marche}."
        )
    cible = await sources.trouver(str(a.get("automatisation") or ""))
    if cible is None:
        return _text(
            "quelle automatisation ? (son identifiant ou un bout de son nom ; lister pour les voir)", error=True
        )
    if action == "supprimer":
        if refus := owner_gate.require(
            "automatisation_supprimer", cible.id, what=f"la suppression de « {cible.libelle()} » ({cible.source})"
        ):
            return _text(refus)
        ok, detail = await sources.supprimer(cible)
        return _text(f"« {cible.libelle()} » supprimée" if ok else f"pas supprimée : {detail}", error=not ok)
    # modifier
    seulement_actif = set(a) - {"action", "automatisation"} == {"actif"}
    if cible.source != Mo.AUTOMATISATIONS and not seulement_actif:
        return _text(f"« {cible.libelle()} » est un(e) {cible.source[:-1]} : seule la pause se change ici", error=True)
    if seulement_actif:
        voulu = bool(a["actif"])
        if refus := owner_gate.require(
            "automatisation_modifier",
            cible.id,
            voulu,
            what=f"{'la reprise' if voulu else 'la pause'} de « {cible.libelle()} »",
        ):
            return _text(refus)
        ok, detail = await sources.basculer(cible, voulu)
        return _text(f"« {cible.libelle()} » {'reprise' if voulu else 'en pause'}" if ok else detail, error=not ok)
    changee = Mo.Automatisation.depuis(cible.en_dict())
    changee.declencheur = str(a.get("declencheur") or changee.declencheur)
    changee.action = _action_depuis(a, cible.action)
    changee.destination = str(a.get("destination") or changee.destination)
    changee.nom = " ".join(str(a.get("nom") or changee.nom).split())
    if "actif" in a:
        changee.actif = bool(a["actif"])
    try:
        Mo.valider(changee)
    except Mo.AutomatisationInvalide as exc:
        return _text(f"modification pas comprise : {exc}", error=True)
    resume = f"{D.decrire(changee.declencheur)}, {changee.action.resume()}, résultat : {changee.destination}"
    if refus := owner_gate.require(
        "automatisation_modifier",
        changee.id,
        _empreinte(changee),
        what=f"la modification de « {cible.libelle()} » : {resume}",
    ):
        return _text(f"Compris : {resume}. " + refus)
    rangees = Mo.charger()
    if changee.id not in rangees:
        return _text("automatisation introuvable", error=True)
    rangees[changee.id] = changee
    Mo.sauver(rangees)
    Mo.noter(changee.id, "modifiée", resume)
    planificateur.recharger()
    return _text(f"« {changee.libelle()} » modifiée : {resume}. Prochaine fois : {_date(sources.prochaine(changee))}.")


AUTOMATISATIONS_TOOLS = [automatisations]

__all__ = ["AUTOMATISATIONS_TOOLS", "DESCRIPTION", "automatisations"]
