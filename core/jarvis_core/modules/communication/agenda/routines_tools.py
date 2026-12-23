"""L'outil `routines` : les tâches récurrentes que le propriétaire programme à la voix (logique dans `routines.py`).

Un seul planificateur (19/12) : quand le planificateur des automatisations tourne (`veilleur.automatisations`), une
routine CRÉÉE est rangée comme une automatisation « phrase » (horaire traduit en cron, même relecture, même accord,
même mission en lecture seule, même rendu voix → téléphone → retour) au lieu d'un minuteur systemd. Les routines
déjà installées en systemd restent gérées comme avant ; pause, reprise, lancement, suppression et historique trouvent
l'une ou l'autre. Coupé, le planificateur : l'ancien chemin systemd, inchangé.
"""
from __future__ import annotations

import time
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _child, _text


@tool(
    "routines",
    "Routines programmées : une tâche que le propriétaire veut voir faite SEULE, à heure fixe et récurrente (« tous les "
    "lundis à 8 h, fais-moi le point sur IchiVol », « chaque soir à 22 h, dis-moi ce qui s'est passé »). Pas pour un "
    "rappel unique (remind) ni un minuteur (minuteur). action creer : texte = la tâche, telle qu'il l'a dite ; horaire = "
    "le moment, en français (« tous les lundis à 8 h », « du lundi au vendredi à 7 h 30 », « le 1er de chaque mois à 9 "
    "h ») ; nom (facultatif, court). Relis-lui l'horaire compris et la tâche, à voix haute : il doit dire oui. lister ; "
    "pause / reprendre / lancer_maintenant / supprimer / historique : routine = son identifiant ou un bout de son nom. "
    "À l'heure dite, une mission en LECTURE SEULE fait la tâche (rien n'est envoyé, modifié ni supprimé : une action "
    "demandée passe par son accord habituel) ; le résultat lui est dit s'il est là, sinon envoyé sur son téléphone, "
    "sinon gardé pour son retour. Elle attend la fin d'une présentation, d'un appel ou de la veille. Réponds court.",
    {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["creer", "lister", "pause", "reprendre", "lancer_maintenant", "supprimer",
                                              "historique"]},
        "texte": {"type": "string"}, "horaire": {"type": "string"}, "nom": {"type": "string"},
        "routine": {"type": "string"}},
     "required": ["action"], "additionalProperties": False},
)
async def routines(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.securite import owner_gate
    from jarvis_core.brain import routines as R

    action = a["action"]
    if action not in ("lister", "historique") and _child():
        return _text("c'est un enfant qui parle : les routines de papa ou maman ne se changent pas", error=True)
    if action == "creer":
        texte, dit = " ".join(str(a.get("texte") or "").split()), str(a.get("horaire") or "")
        if not texte:
            return _text("il faut la tâche à faire (texte)", error=True)
        try:
            expr, horaire = R.horaire(dit)
        except R.HoraireIncompris as exc:
            return _text(f"horaire pas compris : {exc}", error=True)
        ok, prochaine = await R.verifier(expr)
        if not ok:
            return _text(f"horaire refusé par systemd : {prochaine}", error=True)
        if refus := owner_gate.require("routine_creer", texte, expr,
                                       what=f"la routine « {texte[:120]} », {horaire}"):
            return _text(f"Compris : {horaire} (la prochaine fois : {R.prochaine_fr(prochaine)}), « {texte[:200]} ». "
                         + refus)
        if (cree := _en_automatisation(texte, expr, horaire, str(a.get("nom") or ""))) is not None:
            return cree
        r, info = await R.creer(texte, dit, str(a.get("nom") or ""))
        if r is None:
            return _text(f"routine pas créée : {info}", error=True)
        return _text(f"routine créée ({r.id}) : {r.horaire}, « {r.texte[:120]} ». Prochaine fois : {info}.")
    rs = R.charger()
    autos = _automatisations()
    if action == "lister":
        if not rs and not autos:
            return _text("aucune routine programmée")
        return _text("\n".join([_ligne_auto(x) for x in autos.values()] + [f"{r.id} · {r.libelle()} · {r.horaire} · {r.etat}"
                               + (f" · dernière : {time.strftime('%d/%m %H:%M', time.localtime(r.derniere))} ({r.derniere_issue})"
                                  if r.derniere else "") for r in rs.values()]))
    if action == "historique" and not a.get("routine"):
        h = R.historique(n=15)
        return _text("\n".join(f"{time.strftime('%d/%m %H:%M', time.localtime(x['quand']))} · {x['id']} · {x['issue']}"
                               + (f" · {x['detail'][:120]}" if x.get("detail") else "") for x in h) or "aucune exécution")
    r = R.trouver(str(a.get("routine") or ""), rs)
    if r is None and (x := _trouver_auto(str(a.get("routine") or ""), autos)) is not None:
        return await _agir_auto(action, x)
    if r is None:
        return _text("quelle routine ? (son identifiant ou un bout de son nom ; lister pour les voir)", error=True)
    if action == "historique":
        h = R.historique(r.id, 15)
        return _text(f"{r.libelle()} ({r.horaire}) :\n" + ("\n".join(
            f"{time.strftime('%d/%m %H:%M', time.localtime(x['quand']))} · {x['issue']}"
            + (f" · {x['detail'][:160]}" if x.get("detail") else "") for x in h) or "jamais exécutée"))
    if action in ("pause", "reprendre"):
        on = action == "reprendre"
        ok, detail = await R.activer(r, on)
        if not ok:
            return _text(f"minuteur pas changé : {detail}", error=True)
        rs[r.id].etat = R.ACTIVE if on else R.EN_PAUSE
        R.sauver(rs)
        R.noter(r.id, "reprise" if on else "mise en pause")
        return _text(f"routine « {r.libelle()} » {'reprise' if on else 'en pause'}")
    if action == "lancer_maintenant":
        issue, detail = await R.declencher(r.id, manuel=True)
        return _text(f"routine « {r.libelle()} » lancée : une mission y travaille en fond, le résultat suivra"
                     if issue == R.LANCEE else f"routine pas lancée : {detail}", error=issue != R.LANCEE)
    if refus := owner_gate.require("routine_supprimer", r.id, what=f"la suppression de la routine « {r.libelle()} » ({r.horaire})"):
        return _text(refus)
    await R.desinstaller(r)
    rs.pop(r.id, None)
    R.sauver(rs)
    R.noter(r.id, "supprimée")
    return _text(f"routine « {r.libelle()} » supprimée (son historique reste)")


# ── Les routines rangées comme automatisations ──────────────────────────────────────────────────────────────────────
def _en_automatisation(texte: str, expr: str, horaire: str, nom: str) -> dict[str, Any] | None:
    """Range la routine (accord déjà donné) comme une automatisation ; None : le planificateur est coupé ou l'horaire
    ne se traduit pas en cron, l'appelant garde le chemin systemd."""
    from jarvis_core.automatisation import declencheurs as D
    from jarvis_core.automatisation import modele as Mo
    from jarvis_core.automatisation import planificateur, sources

    cron = D.depuis_oncalendar(expr)
    if not cron or not planificateur.actif():
        return None
    nouvelle = Mo.Automatisation(id=Mo.nouvel_id(), declencheur=cron, action=Mo.Action(Mo.PHRASE, texte=texte),
                                 destination=Mo.VOIX, nom=" ".join(nom.split())[:Mo.NOM_MAX])
    try:
        Mo.valider(nouvelle)
    except Mo.AutomatisationInvalide:
        return None
    rangees = Mo.charger()
    rangees[nouvelle.id] = nouvelle
    Mo.sauver(rangees)
    Mo.noter(nouvelle.id, "créée", f"routine : {horaire}, {nouvelle.action.resume()}")
    planificateur.recharger()
    prochaine = sources.prochaine(nouvelle)
    quand = prochaine.strftime("%d/%m %H:%M") if prochaine is not None else "—"
    return _text(f"routine créée ({nouvelle.id}) : {horaire}, « {texte[:120]} ». Prochaine fois : {quand}.")


def _automatisations() -> dict[str, Any]:
    """Les routines rangées comme automatisations (cron + phrase) ; {} si le fichier est illisible."""
    from jarvis_core.automatisation import declencheurs as D
    from jarvis_core.automatisation import modele as Mo

    try:
        tout = Mo.charger()
    except Exception:  # noqa: BLE001
        return {}
    return {k: a for k, a in tout.items()
            if a.action.type == Mo.PHRASE and a.declencheur.startswith(f"{D.CRON}:")}


def _ligne_auto(a: Any) -> str:
    from jarvis_core.automatisation import declencheurs as D

    return f"{a.id} · {a.libelle()} · {D.decrire(a.declencheur)} · {'active' if a.actif else 'en pause'}"


def _trouver_auto(ref: str, autos: dict[str, Any]) -> Any:
    from jarvis_core.socle.util.texte import plier_ascii

    ref = ref.strip()
    if not ref:
        return None
    if ref in autos:
        return autos[ref]
    p = plier_ascii(ref)
    hits = [a for a in autos.values() if p and (p in plier_ascii(a.nom) or p in plier_ascii(a.action.texte))]
    return hits[-1] if hits else None


async def _agir_auto(action: str, x: Any) -> dict[str, Any]:
    from jarvis_core.automatisation import declencheurs as D
    from jarvis_core.automatisation import execution
    from jarvis_core.automatisation import modele as Mo
    from jarvis_core.automatisation import sources
    from jarvis_core.socle.securite import owner_gate

    if action == "historique":
        h = Mo.historique(x.id, 15)
        return _text(f"{x.libelle()} ({D.decrire(x.declencheur)}) :\n" + ("\n".join(
            f"{time.strftime('%d/%m %H:%M', time.localtime(e['quand']))} · {e['issue']}"
            + (f" · {str(e.get('detail') or '')[:160]}" if e.get("detail") else "") for e in h) or "jamais exécutée"))
    if action in ("pause", "reprendre"):
        on = action == "reprendre"
        ok, detail = await sources.basculer(x, on)
        return _text(f"routine « {x.libelle()} » {'reprise' if on else 'en pause'}" if ok else detail, error=not ok)
    if action == "lancer_maintenant":
        issue, detail = await execution.executer(x, manuel=True)
        return _text(f"routine « {x.libelle()} » lancée : une mission y travaille en fond, le résultat suivra"
                     if issue == Mo.LANCEE else f"routine pas lancée : {detail}", error=issue != Mo.LANCEE)
    if refus := owner_gate.require("routine_supprimer", x.id,
                                   what=f"la suppression de la routine « {x.libelle()} » ({D.decrire(x.declencheur)})"):
        return _text(refus)
    ok, detail = await sources.supprimer(x)
    return _text(f"routine « {x.libelle()} » supprimée (son historique reste)" if ok else f"pas supprimée : {detail}",
                 error=not ok)


ROUTINES_TOOLS = [routines]

__all__ = ["ROUTINES_TOOLS"]
