"""Outil `maison` (6/11) : Jarvis lit le cockpit Maison, y navigue à l'écran et se sert de ses boutons.

Les données et les commandes sont celles du cockpit (`tablette_maison`) : les mêmes boutons, les mêmes limites. Un domaine
critique reste refusé (`tablette_maison.commande`) ; ce qu'il faudrait confirmer d'un clic demande l'accord du propriétaire
(`owner_gate`) ; un enfant ne pilote rien. Jamais d'adresse ni de nom réseau (ils portent des prénoms) dans la réponse.
"""
from __future__ import annotations

import json
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.securite import owner_gate
from jarvis_core.socle.util._proc import _child, _text
from jarvis_core.socle.util.texte import cle_alnum

ACTIONS = ("lire", "fiche", "etat", "ouvrir", "aller", "defiler", "retour", "fermer", "agir")
ONGLETS = ("controle", "fiche", "reseau")
SENS = ("bas", "haut", "page_bas", "page_haut", "debut", "fin")
A_CONFIRMER = ("basculer",)                    # ce que le cockpit fait confirmer d'un clic
SORTIE_MAX = 7000


def _plier(t: Any) -> str:
    return cle_alnum(str(t or ""))


def _trouver(liste: list[dict[str, Any]], nom: str, *cles: str) -> tuple[dict[str, Any] | None, list[str]]:
    """L'élément nommé : par une clé exacte, sinon le seul qui contient le nom. → (élément, noms ambigus)."""
    q = _plier(nom)
    if not q:
        return None, []
    exacts = [x for x in liste if any(_plier(x.get(c)) == q for c in cles)]
    if len(exacts) == 1:
        return exacts[0], []
    proches = exacts or [x for x in liste if any(q in _plier(x.get(c)) for c in cles)]
    if len(proches) == 1:
        return proches[0], []
    return None, [str(x.get(cles[0])) for x in proches][:12]


def _appareil(d: dict[str, Any], nom: str) -> tuple[dict[str, Any] | None, str]:
    a, ambigus = _trouver(d.get("appareils") or [], nom, "nom", "id", "modele")
    if a is None and not ambigus:                       # « le convecteur des filles » : le nom ET la pièce
        mots = [m for m in str(nom).replace("'", " ").split() if len(m) > 2]
        ok = [x for x in d.get("appareils") or [] if mots and all(_plier(m) in _plier(f"{x.get('nom')} {x.get('piece')} {x.get('modele')}") for m in mots)]
        if len(ok) == 1:
            a = ok[0]
        ambigus = [str(x.get("nom")) for x in ok][:12] if len(ok) > 1 else []
    if a is not None:
        return a, ""
    if ambigus:
        return None, f"plusieurs appareils correspondent : {', '.join(ambigus)}"
    return None, f"aucun appareil « {nom} » ; action lire pour la liste"


def _ligne(a: dict[str, Any]) -> str:
    f = a.get("fiche") or {}
    bouts = [str(a.get("nom")), f"pièce {a.get('piece')}", f"état {a.get('etat')}"]
    if a.get("mesure"):
        bouts.append(str(a["mesure"]))
    if f.get("nom"):
        bouts.append(f"modèle {f['nom']}" + (" (famille, modèle exact inconnu)" if f.get("generique") else ""))
    return " · ".join(bouts)


def _lire(d: dict[str, Any], cherche: str, categorie: str) -> str:
    s = d.get("synthese") or {}
    q = _plier(cherche)
    cats = d.get("categories") or []
    choisie, _ = _trouver(cats, categorie, "nom", "cle") if categorie else (None, [])
    if categorie and choisie is None:
        return "catégorie inconnue ; catégories : " + ", ".join(str(c.get("nom")) for c in cats)
    lignes = [f"{len(d.get('appareils') or [])} appareils, {s.get('en_marche', '?')} en marche, {s.get('reseau', '?')} connectés au réseau."]
    for c in cats:
        if choisie is not None and c is not choisie:
            continue
        liste = [a for a in d.get("appareils") or [] if a.get("categorie") == c.get("cle")
                 and (not q or q in _plier(f"{a.get('nom')} {a.get('piece')} {a.get('modele')} {(a.get('fiche') or {}).get('nom')}"))]
        if liste:
            lignes.append(f"\n{c.get('nom')} :")
            lignes += [f"- {_ligne(a)}" for a in liste]
    decouverts = [x.get("nom") or x.get("integration") for x in d.get("decouverts") or []]
    if decouverts and not q:
        lignes.append("\nÀ raccorder dans Home Assistant : " + ", ".join(map(str, decouverts)))
    return "\n".join(lignes)[:SORTIE_MAX]


def _fiche(a: dict[str, Any]) -> dict[str, Any]:
    f = a.get("fiche") or {}
    r = a.get("reseau") or {}
    comps = a.get("composants") or []
    return {
        "nom": a.get("nom"), "piece": a.get("piece"), "etat": a.get("etat"), "mesure": a.get("mesure") or "",
        "modele": f.get("nom") or a.get("modele"), "fabricant": f.get("fabricant") or a.get("fabricant"),
        "certitude_du_modele": f.get("certitude"), "logiciel": a.get("logiciel"),
        "reseau": {k: r.get(k) for k in ("en_ligne", "connexion", "bande", "signal") if r.get(k) not in (None, "")},
        "technologies": [t.get("libelle") for t in a.get("technologies") or []],
        "ce_que_jarvis_peut": {"niveau": f.get("niveau"), "note": f.get("note"), "voies": f.get("voies"), "a_raccorder": f.get("raccorder")},
        "boutons": [{k: x.get(k) for k in ("cle", "libelle", "groupe", "voie", "disponible", "raison", "confirmer") if x.get(k) not in (None, "")}
                    for x in f.get("actions") or []],
        "commandes": [{"composant": c.get("id"), "nom": c.get("nom"), "etat": c.get("etat"), "consigne": c.get("consigne"),
                       "actuelle": c.get("actuelle")} for c in comps if c.get("pilotable") and not c.get("reglable")],
        "reglages": [{"composant": c.get("id"), "nom": c.get("nom"), "etat": c.get("etat")} for c in comps if c.get("reglable")],
        "reglages_sur_l_appareil": [{k: p.get(k) for k in ("libelle", "description")} for p in f.get("parametres") or []],
        "mesures": [{"nom": c.get("nom"), "etat": c.get("etat"), "unite": c.get("unite")} for c in comps
                    if not c.get("pilotable") and not c.get("reglable") and c.get("categorie_ha") != "diagnostic"][:30],
        "fiche_technique": f.get("caracteristiques") or {},
    }


def _relire() -> None:
    from jarvis_core.socle.util import ui_hook

    ui_hook.show("maison_cmd", op="relire")


async def _agir(d: dict[str, Any], a_: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.modules.satellites.android import tablette_maison as T

    if _child():
        return _text("c'est un enfant qui parle : la maison se pilote avec papa ou maman", error=True)
    a, raison = _appareil(d, str(a_.get("appareil") or ""))
    if a is None:
        return _text(raison, error=True)
    bouton, composant = str(a_.get("bouton") or "").strip(), str(a_.get("composant") or "").strip()
    if bouton:
        actions = (a.get("fiche") or {}).get("actions") or []
        x, ambigus = _trouver(actions, bouton, "cle", "libelle")
        if x is None:
            return _text(f"{a['nom']} n'a pas ce bouton" + (f" ; possibles : {', '.join(ambigus)}" if ambigus else
                         " ; boutons : " + ", ".join(str(b.get("cle")) for b in actions)), error=True)
        if not x.get("disponible"):
            return _text(f"{x.get('libelle')} : {x.get('raison') or 'pas disponible'}", error=True)
        if x.get("voie") == "jarvis":
            return _text(f"Ce bouton est une demande : traite-la avec tes outils, sans rappeler maison : « {x.get('demande')} »")
        if x.get("confirmer") and (refus := owner_gate.require("maison", a["id"], x.get("cle"), what=f"{x.get('libelle')} sur {a['nom']}")):
            return _text(refus, error=True)
        res = await T.commande(str(x.get("entite")), "fiche", None, str(x.get("service") or ""), x.get("donnees") or {})
        quoi = str(x.get("libelle"))
    elif composant:
        comps = [c for c in a.get("composants") or [] if c.get("pilotable")]
        c, ambigus = _trouver(comps, composant, "id", "nom")
        if c is None:
            return _text(f"aucune commande « {composant} » sur {a['nom']}" + (f" ; possibles : {', '.join(ambigus)}" if ambigus else ""), error=True)
        commande = str(a_.get("commande") or "").strip()
        if not commande:
            return _text("commande attendue (basculer, consigne, luminosite, lecture, plus, moins, activer)", error=True)
        if commande in A_CONFIRMER and (refus := owner_gate.require("maison", c["id"], commande, what=f"{commande} {c.get('nom')} sur {a['nom']}")):
            return _text(refus, error=True)
        res = await T.commande(str(c["id"]), commande, a_.get("valeur"))
        quoi = f"{commande} {c.get('nom')}"
    else:
        return _text("bouton ou composant attendu ; action fiche pour les voir", error=True)
    if res.get("erreur"):
        return _text(f"{quoi} : {res['erreur']}", error=True)
    _relire()
    return _text(f"{quoi} envoyé à {a['nom']}. Vérifie son nouvel état avec l'action fiche si on te le demande.")


def _aller(d: dict[str, Any], a_: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.util import ui_hook
    from jarvis_core.modules.maison.appareils import bibliotheque as B

    if ui_hook.emit is None:
        return _text("l'interface n'est pas là : le cockpit Maison ne se pilote que dedans", error=True)
    onglet = str(a_.get("onglet") or "").strip().lower()
    if onglet and onglet not in ONGLETS:
        return _text("onglet : " + ", ".join(ONGLETS), error=True)
    ui_hook.emit({"t": "ui_cmd", "cmd": "open"})
    if nom := str(a_.get("appareil") or "").strip():
        a, raison = _appareil(d, nom)
        if a is None:
            return _text(raison, error=True)
        ui_hook.show("maison_cmd", op="appareil", id=a["id"], onglet=onglet)
        return _text(f"fiche de {a['nom']} ouverte à l'écran")
    if cat := str(a_.get("categorie") or "").strip():
        c, _ = _trouver(d.get("categories") or [], cat, "nom", "cle")
        if c is None:
            return _text("catégorie inconnue ; catégories : " + ", ".join(str(x.get("nom")) for x in d.get("categories") or []), error=True)
        ui_hook.show("maison_cmd", op="categorie", cle=c.get("cle"))
        return _text(f"cockpit Maison sur {c.get('nom')}")
    if piece := str(a_.get("piece") or "").strip():
        pieces = [{"nom": p} for p in sorted({str(x.get("piece")) for x in d.get("appareils") or []})]
        p, _ = _trouver(pieces, piece, "nom")
        if p is None:
            return _text("pièce inconnue ; pièces : " + ", ".join(x["nom"] for x in pieces), error=True)
        ui_hook.show("maison_cmd", op="piece", cle=p["nom"])
        return _text(f"cockpit Maison sur la pièce {p['nom']}")
    if modele := str(a_.get("modele") or "").strip():
        f, ambigus = _trouver([{"id": k, "nom": v.get("nom")} for k, v in B.fiches().items()], modele, "nom", "id")
        if f is None:
            return _text("fiche inconnue dans la bibliothèque" + (f" ; possibles : {', '.join(ambigus)}" if ambigus else ""), error=True)
        ui_hook.show("maison_cmd", op="fiche", id=f["id"])
        return _text(f"fiche {f['nom']} de la bibliothèque ouverte")
    if a_.get("bibliotheque"):
        ui_hook.show("maison_cmd", op="bibliotheque")
        return _text("bibliothèque des fiches ouverte")
    if onglet:
        ui_hook.show("maison_cmd", op="onglet", onglet=onglet)
        return _text(f"onglet {onglet}")
    return _text("appareil, categorie, piece, modele, bibliotheque ou onglet attendu", error=True)


@tool(
    "maison",
    "Le cockpit Maison de Jarvis : tous les appareils de la maison, leur état, leur fiche (ce que c'est, ce que tu peux "
    "en faire, fiche technique). Lecture : action lire (`categorie`, `cherche` facultatifs) ; action fiche (`appareil`) : "
    "tout sur un appareil, dont ses boutons et ses commandes. À l'écran : action etat (ce qui est affiché), ouvrir, aller "
    "(`appareil` et `onglet` controle, fiche ou reseau ; ou `categorie` ; ou `piece` ; ou `modele` pour une fiche de la "
    "bibliothèque ; ou `bibliotheque` true), defiler (`sens`, `fois`), retour, fermer. Ne clique pas à l'écran pour ça. "
    "Piloter : action agir, `appareil` et soit `bouton` (sa clé dans la fiche), soit `composant` et `commande` (basculer, "
    "consigne, luminosite, lecture, plus, moins, activer) avec `valeur` si besoin, seulement si on te le demande. "
    "L'accord du propriétaire est exigé pour ce qu'il faut confirmer ; une action critique reste refusée ici. Ne dis "
    "jamais qu'un appareil a changé d'état sans l'avoir relu.",
    {"type": "object", "properties": {
        "action": {"type": "string", "enum": list(ACTIONS)}, "appareil": {"type": "string"}, "categorie": {"type": "string"},
        "piece": {"type": "string"}, "modele": {"type": "string"}, "bibliotheque": {"type": "boolean"}, "cherche": {"type": "string"},
        "onglet": {"type": "string", "enum": list(ONGLETS)}, "sens": {"type": "string", "enum": list(SENS)}, "fois": {"type": "integer"},
        "bouton": {"type": "string"}, "composant": {"type": "string"}, "commande": {"type": "string"},
        "valeur": {"type": ["string", "number", "boolean", "null"]}},
     "required": ["action"], "additionalProperties": False},
)
async def maison(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.util import ui_hook
    from jarvis_core.modules.satellites.android import tablette_maison as T

    action = str(a.get("action") or "")
    if action not in ACTIONS:
        return _text("action : " + ", ".join(ACTIONS), error=True)
    if action == "etat":
        e = ui_hook.etat_interface.get("maison") or {}
        if not e.get("ouvert"):
            return _text("le cockpit Maison est fermé")
        return _text(json.dumps(e, ensure_ascii=False))
    if action in ("ouvrir", "defiler", "retour", "fermer"):
        if ui_hook.emit is None:
            return _text("l'interface n'est pas là : le cockpit Maison ne se pilote que dedans", error=True)
        if action == "ouvrir":
            ui_hook.emit({"t": "ui_cmd", "cmd": "open"})
            ui_hook.show("maison_cmd", op="ouvrir")
            return _text("cockpit Maison ouvert")
        if action == "fermer":
            ui_hook.show("maison_cmd", op="fermer")
            return _text("cockpit Maison fermé")
        if not (ui_hook.etat_interface.get("maison") or {}).get("ouvert"):
            return _text("le cockpit Maison est fermé : action ouvrir ou aller d'abord", error=True)
        if action == "retour":
            ui_hook.show("maison_cmd", op="retour")
            return _text("retour à la liste")
        sens = str(a.get("sens") or "bas")
        if sens not in SENS:
            return _text("sens : " + ", ".join(SENS), error=True)
        ui_hook.show("maison_cmd", op="defiler", sens=sens, fois=max(1, min(20, int(a.get("fois") or 1))))
        return _text(f"défilé ({sens})")
    d = await T.etats()
    if d.get("erreur") and not d.get("appareils"):
        return _text(str(d["erreur"]), error=True)
    if action == "lire":
        return _text(_lire(d, str(a.get("cherche") or ""), str(a.get("categorie") or "")))
    if action == "fiche":
        x, raison = _appareil(d, str(a.get("appareil") or ""))
        if x is None:
            return _text(raison or "appareil attendu", error=True)
        return _text(json.dumps(_fiche(x), ensure_ascii=False)[:SORTIE_MAX])
    if action == "aller":
        return _aller(d, a)
    return await _agir(d, a)


MAISON_TOOLS = [maison]

__all__ = ["MAISON_TOOLS", "maison"]
