"""Outil `mission` : la conversation confie un travail long à une mission qui travaille en fond (§5.9, `missions.py`).

Le suivi (« cockpit ») passe par l'outil `display` existant : un tableau des missions (état, dernière étape), ou la
fiche d'une mission avec son compte rendu. Aucun composant neuf dans l'interface.
"""
from __future__ import annotations

import time
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _child, _text
from jarvis_core.brain import missions as M


def _depuis(t: float) -> str:
    if not t:
        return "—"
    s = int(time.time() - t)
    return f"{s // 60} min" if s < 3600 else f"{s // 3600} h {s % 3600 // 60:02d}"


def _cachee(m: M.Mission) -> bool:
    """Une mission privée (mails, agenda) : son contenu ne se montre pas quand un enfant parle."""
    return M.privee(m) and _child()


def _ligne(m: M.Mission) -> str:
    bout = f" · {m.etape}" if m.etape and m.active() and not _cachee(m) else ""
    return f"« {m.titre} » [{m.id}] : {m.etat}{bout}"


def _cockpit(ms: list[M.Mission], titre: str = "Missions") -> None:
    """Le cockpit à l'écran, par `display` (sans interface branchée : sans effet)."""
    from jarvis_core.socle.util import ui_hook
    from jarvis_core.modules.corps.interface.display_tools import display

    if ui_hook.emit is None or not ms:
        return
    if len(ms) == 1:
        m = ms[0]
        panneaux: list[dict[str, Any]] = [
            {"type": "kv", "title": m.titre, "subtitle": m.etat, "zone": "L", "items": [
                {"key": "État", "value": m.etat}, {"key": "Dernière étape", "value": (not _cachee(m) and m.etape) or "—"},
                {"key": "Dernier outil", "value": m.dernier_outil or "—"},
                {"key": "Outils utilisés", "value": str(m.outils_utilises)},
                {"key": "Dossier", "value": m.dossier.replace(str(M.Path.home()), "~", 1) if m.dossier else "—"},
                {"key": "Depuis", "value": _depuis(m.debut or m.cree)}]}]
        texte = "" if _cachee(m) else m.resultat or m.erreur
        if texte:
            panneaux.append({"type": "text", "title": "Compte rendu" if m.resultat else "Raison", "zone": "R",
                             "text": M._court(texte, 3500)})
    else:
        panneaux = [{"type": "table", "title": "Missions", "zone": "B", "columns": ["Mission", "État", "Dernière étape", "Depuis"],
                     "rows": [[m.titre, m.etat, (not _cachee(m) and M._court(m.etape, 70)) or "—", _depuis(m.debut or m.cree)] for m in ms[-12:]]}]
    M._garder(display.handler({"title": titre, "panels": panneaux}))


async def _proposees(action: str, a: dict[str, Any]) -> dict[str, Any]:
    """Les consignes des sessions Claude (passerelle) : une mission comme les autres, mais seulement après le oui."""
    from jarvis_core.modules.satellites.satellite_salon import salon_gateway as G

    props = G.consignes_a_traiter()
    if action == "proposees":
        if not props:
            return _text("aucune consigne proposée en attente")
        return _text("\n".join(f"{i}. de {c.get('client')}{' pour ' + c['projet'] if c.get('projet') else ''} "
                               f"({str(c.get('quand', ''))[11:16]}) : {c.get('consigne', '')[:300]}"
                               for i, c in enumerate(props, 1)))
    n = int(a.get("proposition") or 0)
    if not 1 <= n <= len(props):
        return _text(f"proposition inconnue : il y en a {len(props)} (action proposees pour la liste)", error=True)
    c = props[n - 1]
    if action == "ecarter":
        G.marquer_traitee(c)
        return _text("consigne écartée")
    from jarvis_core.socle.securite import owner_gate

    if refus := owner_gate.require("mission_passerelle", G._cle_consigne(c), c.get("consigne", ""),
                                   what=f"la mission proposée par {c.get('client')} (« {c.get('consigne', '')[:120]} »)"):
        return _text(refus)
    from pathlib import Path

    dossier = ""
    if c.get("projet"):
        d = Path.home() / "Projects" / str(c["projet"])
        dossier = str(d) if d.is_dir() else ""
    g = await M.pret()
    try:
        m = g.lancer(f"Consigne de {c.get('client')}"[:60],
                     f"Consigne proposée par la session Claude « {c.get('client')} » et acceptée par le propriétaire :\n"
                     f"{c.get('consigne', '')}", dossier)
    except M.MissionRefusee as exc:
        return _text(f"mission refusée : {exc}", error=True)
    G.marquer_traitee(c)
    _cockpit(g.liste(toutes=False), "Missions en cours")
    return _text(f"mission lancée depuis la passerelle : {_ligne(m)}. Sa fin sera annoncée.")


@tool(
    "mission",
    "Confie un TRAVAIL LONG à une mission : une session Claude à part qui travaille en fond pendant que tu continues de "
    "converser, puis annonce elle-même sa fin à voix haute (ou par notification) et laisse une trace en mémoire. "
    "À utiliser plutôt que de répondre toi-même quand la demande est longue : recherche en plusieurs étapes, lecture "
    "de beaucoup de fichiers ou d'un projet entier, synthèse ou comparatif documenté, audit en lecture (« fais le tour "
    "de…, épluche…, compare…, prépare-moi une synthèse de… »). Pas pour une question rapide (réponds), pas pour un "
    "travail planifié ou récurrent (AUTARK), pas pour écrire du code (studio / orchestrateur). Une mission ne fait que "
    "LIRE (fichiers, web, outils de Jarvis en lecture, mémoire) et peut laisser une note Obsidian : elle ne modifie, "
    "n'envoie, ne pousse et ne déploie rien.\n"
    "action : lancer (titre court, consigne COMPLÈTE et autonome car la mission ne pourra rien te demander, dossier "
    "facultatif = le dossier où elle travaille, un seul propriétaire par dossier ; tours facultatif) · etat (sans "
    "mission : toutes, affichées dans le cockpit ; avec mission = id ou bout du titre : sa fiche) · arreter (mission) · "
    "resultat (mission : son compte rendu). Après lancer, dis en une phrase que c'est parti et continue la conversation.\n"
    "Consignes proposées par une session Claude (passerelle du satellite) : proposees = les lister ; accepter "
    "(proposition = son numéro dans la liste) = la lancer comme mission, SEULEMENT si le propriétaire le demande : l'outil "
    "demande son « oui » dit sur place ; ecarter (proposition) = la retirer de la liste.",
    {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["lancer", "etat", "arreter", "resultat", "proposees", "accepter", "ecarter"]},
        "proposition": {"type": "integer", "minimum": 1},
        "titre": {"type": "string"}, "consigne": {"type": "string"}, "dossier": {"type": "string"},
        "tours": {"type": "integer", "minimum": 1, "maximum": M.TOURS_PLAFOND},
        "mission": {"type": "string", "description": "id ou bout du titre de la mission"}},
     "required": ["action"], "additionalProperties": False},
)
async def mission(a: dict[str, Any]) -> dict[str, Any]:
    action = str(a.get("action") or "etat")
    if action in ("lancer", "arreter", "accepter", "ecarter") and _child():
        return _text("c'est un enfant qui parle : confier ou arrêter une mission attendra papa ou maman.", error=True)
    if action in ("proposees", "accepter", "ecarter"):
        return await _proposees(action, a)
    g = await M.pret()
    if action == "lancer":
        try:
            m = g.lancer(str(a.get("titre") or ""), str(a.get("consigne") or ""), str(a.get("dossier") or ""),
                         a.get("tours"))
        except M.MissionRefusee as exc:
            return _text(f"mission refusée : {exc}", error=True)
        attente = (f" Elle attend son tour : {M.plafond()} missions au plus en même temps." if m.etat == M.EN_ATTENTE else "")
        _cockpit(g.liste(toutes=False), "Missions en cours")
        return _text(f"mission lancée : {_ligne(m)} ; au plus {m.tours_max} tours.{attente} Sa fin sera annoncée.")
    if action == "etat":
        ref = str(a.get("mission") or "").strip()
        if ref:
            m = g.trouver(ref)
            if m is None:
                return _text(f"aucune mission ne correspond à « {ref} »", error=True)
            _cockpit([m], f"Mission · {m.titre}")
            return _text(_ligne(m) + (f" ; dernier outil {m.dernier_outil}" if m.dernier_outil else "")
                         + (f" ; {m.outils_utilises} outils utilisés" if m.outils_utilises else "")
                         + (f" ; raison : {m.erreur}" if m.erreur else ""))
        ms = g.liste()
        if not ms:
            return _text("aucune mission")
        _cockpit(ms)
        actives = [m for m in ms if m.active()]
        recentes = [m for m in ms if not m.active()][-5:]
        return _text("\n".join([f"{len(actives)} mission(s) active(s), plafond {M.plafond()} en même temps :",
                                *(_ligne(m) for m in actives), *(["récentes :"] if recentes else []),
                                *(_ligne(m) for m in recentes)]))
    ref = str(a.get("mission") or "").strip()
    if not ref:
        return _text("précise la mission (id ou bout du titre)", error=True)
    if action == "arreter":
        m = await g.arreter(ref)
        if m is None:
            return _text(f"aucune mission ne correspond à « {ref} »", error=True)
        return _text(_ligne(m))
    if action == "resultat":
        m = g.trouver(ref)
        if m is None:
            return _text(f"aucune mission ne correspond à « {ref} »", error=True)
        if _cachee(m):
            return _text("c'est un enfant qui parle : ce compte rendu est réservé aux parents.", error=True)
        _cockpit([m], f"Mission · {m.titre}")
        if m.etat == M.TERMINEE:
            return _text(f"compte rendu de « {m.titre} » (affiché ; résume-le, ne le lis pas en entier) :\n{m.resultat}")
        return _text(_ligne(m) + (f" ; raison : {m.erreur}" if m.erreur else "") +
                     (f"\nTravail partiel :\n{m.resultat}" if m.resultat else ""))
    return _text(f"action inconnue : {action}", error=True)


MISSIONS_TOOLS = [mission]

__all__ = ["MISSIONS_TOOLS"]
