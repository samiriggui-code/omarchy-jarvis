"""Les paramètres de Jarvis à la voix (2/11, passation §1.1) : ouvrir la page Paramètres, la parcourir, lire et changer
les réglages.

La page (omarchy/interface, /parametres/) s'ouvre dans une fenêtre d'application à part, pas dans la surcouche : la
surcouche ne prend jamais le clavier, et la page a des champs à remplir. Elle parle au Core par les routes locales de
`surfaces/reglages_http.py`.

Un réglage se change aussi à la voix (6/11, demande de Samir) : action regler, avec l'accord du propriétaire
(`owner_gate`), jamais pour un enfant, jamais la section Sécurité ni un réglage verrouillé. Un secret ne se dit jamais,
ni ne se lit : seulement « présente / absente / refusée ». En mode tournage, les adresses, la position et les identités
sont masquées.

Les modules (3/11, passation §1.3, `socle/registre/modules.py`) : action modules les liste avec leur état ; action module coupe
ou rallume un module à la voix, avec l'accord du propriétaire (`owner_gate`), jamais pour un enfant, jamais un
essentiel.
"""
from __future__ import annotations

import asyncio
import json
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.securite import owner_gate
from jarvis_core.socle.util._proc import _child, _spawn, _text
from jarvis_core.socle.util.texte import plier_nfd as _plier

URL = "http://127.0.0.1:8768/parametres/"
LIGNES_MAX = 60


def _lire(section: str, cherche: str) -> str:
    from jarvis_core.socle.config import config
    from jarvis_core.socle.config import secrets
    from jarvis_core.socle.securite.privacy import confidential

    masquer = confidential()
    sec = config.section(_plier(section)) if section else None
    if section and sec is None:
        return "section inconnue ; sections : " + ", ".join(s.id for s in config.SECTIONS)
    q = _plier(cherche)
    lignes = []
    for r in config.reglages(sec.id if sec else None):
        if q and q not in _plier(f"{r.id} {r.libelle} {r.aide}"):
            continue
        v = config.get(r.id)
        montre = "•••" if masquer and r.prive and v not in (None, "", []) else config.montrer_valeur(r, v)
        lignes.append(f"{r.id} = {montre} — {r.libelle}" + (" (verrouillé)" if r.verrou else ""))
    if not sec and not q:
        lignes = [f"{s.id} : {s.titre} — {s.aide} ({len(config.reglages(s.id))} réglages)" for s in config.SECTIONS]
    if not section or q:
        sec_q = [e for e in secrets.etats() if not q or q in _plier(f"{e['nom']} {e['libelle']} {e['aide']}")]
        lignes += [f"secret {e['libelle']} : {e['etat']}" for e in sec_q]
    if not lignes:
        return "aucun réglage ne correspond"
    trop = len(lignes) - LIGNES_MAX
    return "\n".join(lignes[:LIGNES_MAX]) + (f"\n… et {trop} de plus (précise une section)" if trop > 0 else "")


def _lire_modules(cherche: str) -> str:
    from jarvis_core.socle.registre import modules as M

    q = _plier(cherche)
    lignes = []
    for d in M.etat_modules():
        for m in d["modules"]:
            if q and q not in _plier(f"{m['module']} {m['nom']} {m['mission']} {d['titre']}"):
                continue
            etat = "essentiel" if m["essentiel"] else "actif" if m["actif"] else "COUPÉ"
            lignes.append(f"{d['titre']} · {m['nom']} ({m['module']}) : {etat}, niveau {m['niveau']}, "
                          f"{len(m['outils'])} outils")
    coupes = sum(not m["actif"] for d in M.etat_modules() for m in d["modules"])
    return ("\n".join(lignes) or "aucun module ne correspond") + f"\n{coupes} module(s) coupé(s)."


def _trouver_module(nom: str) -> Any:
    from jarvis_core.socle.registre import modules as M

    q = _plier(nom).strip()
    return M.module(q) or next((m for m in M.modules() if _plier(m.nom) == q), None) or next(
        (m for m in M.modules() if q and q in _plier(m.nom)), None)


PAGES = ("accueil", "cles", "modules", "modifies", "diagnostic", "infos",
         # Rubriques de Pilotage (17/11), joignables à la voix depuis le 21/11 (la présentation les parcourt)
         "general", "personas", "experts", "equipes", "connexions", "automatisations", "connaissances-pilotage", "foyer")


async def _appareils(nom: str, cherche: str) -> dict[str, Any]:
    """Les fiches de Paramètres › Appareils (`fiches_appareils.vue`, sans adresse) : la liste, ou une fiche entière."""
    from jarvis_core.modules.satellites.registre import fiches_appareils as F

    liste = (await asyncio.to_thread(F.vue))["appareils"]
    if not nom:
        q = _plier(cherche)
        lignes = [f"{a['id']} · {a['nom']} ({a['famille']}, pièce {a['piece']}) : {'en ligne' if a['en_ligne'] else 'hors ligne'}, "
                  f"{sum(p['disponible'] for p in a['pouvoirs'])} sur {len(a['pouvoirs'])} possibles"
                  for a in liste if not q or q in _plier(f"{a['nom']} {a['famille']} {a['piece']} {a['modele']}")]
        return _text("\n".join(lignes) or "aucun appareil ne correspond")
    a = _un_appareil(liste, nom)
    if a is None:
        return _text(f"appareil inconnu : {nom} ; action appareils pour la liste", error=True)
    f = a.get("fiche") or {}
    return _text(json.dumps({**{k: a[k] for k in ("id", "nom", "famille", "piece", "en_ligne", "modele", "systeme", "batterie", "micro", "limites", "modifiable")},
                             "capacites": [c["libelle"] for c in a["capacites"]], "peut_faire": a["pouvoirs"], "reglages": a["reglages"],
                             "fiche_technique": f.get("caracteristiques") or {}}, ensure_ascii=False)[:7000])


def _un_appareil(liste: list[dict[str, Any]], nom: str) -> dict[str, Any] | None:
    q = _plier(nom).strip()
    return next((a for a in liste if q in (_plier(a["id"]), _plier(a["nom"]))), None) or next(
        (a for a in liste if q and q in _plier(f"{a['nom']} {a['famille']}")), None)


async def _regler_appareil(nom: str, a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.util import ui_hook
    from jarvis_core.modules.satellites.android import tablette as T
    from jarvis_core.modules.satellites.registre import fiches_appareils as F

    if _child():
        return _text("c'est un enfant qui parle : les appareils se règlent avec papa ou maman", error=True)
    x = _un_appareil((await asyncio.to_thread(F.vue))["appareils"], nom)
    if x is None:
        return _text(f"appareil inconnu : {nom}", error=True)
    if not x["modifiable"]:
        return _text(f"{x['nom']} ne se règle pas d'ici : seuls une tablette ou un téléphone appairés ont un nom et une pièce réglables", error=True)
    neuf_nom, neuve_piece = a.get("nom"), a.get("piece")
    if neuf_nom is None and neuve_piece is None:
        return _text("nom ou piece attendu", error=True)
    if refus := owner_gate.require("appareil", x["id"], neuf_nom, neuve_piece, what=f"le nom ou la pièce de {x['nom']} (nom : {neuf_nom or 'inchangé'} ; pièce : {neuve_piece or 'inchangée'})"):
        return _text(refus, error=True)
    if refus := T.regler_appareil(x["id"], nom=neuf_nom, piece=neuve_piece):
        return _text(refus, error=True)
    ui_hook.show("parametres_cmd", op="recharger")
    return _text(f"{x['nom']} réglé")


async def _diagnostic(domaine: str) -> dict[str, Any]:
    from jarvis_core.desktop import diagnostic as D

    if domaine and domaine not in {d[0] for d in D.DOMAINES}:
        return _text("domaine : " + ", ".join(d[0] for d in D.DOMAINES), error=True)
    r = await asyncio.to_thread(D.diagnostiquer, domaine)
    lignes = []
    for d in r["domaines"]:
        lignes.append(f"{d['titre']} : {d['etat']}")
        lignes += [f"- {c['nom']} : {'sans objet' if c['ok'] is None else 'ok' if c['ok'] else 'à revoir'} ({c['detail']})" for c in d["controles"]]
    return _text("\n".join(lignes))


def _ligne_sante(nom: str, s: dict[str, Any]) -> str:
    ko = [x["sonde"].split(":")[0] for x in s.get("sondes") or [] if x.get("ok") is False]
    return f"{nom} : {s.get('etat')}" + (f" ; manque {', '.join(s['besoins']['manquants'])}" if (s.get("besoins") or {}).get("manquants") else "") + (
        f" ; sonde en échec : {', '.join(ko)}" if ko else "")


async def _tester(module: str, cle: str) -> dict[str, Any]:
    """Comme les boutons Tester : vérifier, sans rien changer. Une clé : seulement son verdict, jamais sa valeur."""
    from jarvis_core.socle.config import secrets
    from jarvis_core.socle.registre import modules as M
    from jarvis_core.socle.registre import modules_sante as S

    if cle:
        q = _plier(cle)
        e = next((x for x in secrets.etats() if q in (_plier(x["nom"]), _plier(x["libelle"]))), None) or next(
            (x for x in secrets.etats() if q and q in _plier(x["libelle"])), None)
        if e is None:
            return _text(f"clé inconnue : {cle}", error=True)
        return _text(f"{e['libelle']} : {await asyncio.to_thread(secrets.tester, e['nom'])}")
    if module:
        m = _trouver_module(module)
        if m is None:
            return _text(f"module inconnu : {module}", error=True)
        return _text(_ligne_sante(m.nom, await S.tester(m.module)))
    await S.tester_tout()
    lignes = [_ligne_sante(x["nom"], S.etat(x["module"])) for d in M.etat_modules() for x in d["modules"] if x["actif"]]
    return _text("\n".join(lignes))


def _modifies() -> str:
    from jarvis_core.socle.config import config
    from jarvis_core.socle.securite.privacy import confidential

    masquer, lignes = confidential(), []
    for r in config.reglages(None):
        v = config.get(r.id)
        if r.defaut is None or v == r.defaut:
            continue
        montre = "•••" if masquer and r.prive else config.montrer_valeur(r, v)
        lignes.append(f"{r.id} = {montre} au lieu de {'•••' if masquer and r.prive else config.montrer_valeur(r, r.defaut)} — {r.libelle}")
    return "\n".join(lignes) or "tout est à la valeur d'origine"


async def _consommation() -> dict[str, Any]:
    from jarvis_core.surfaces import reglages_http as H

    return _text(json.dumps(await asyncio.to_thread(H._usage), ensure_ascii=False))  # noqa: SLF001


async def _regler(rid: str, a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.config import config
    from jarvis_core.socle.util import ui_hook

    r = config.reglage(rid)
    if r is None:
        return _text(f"réglage inconnu : {rid} ; action lire pour les voir (section.cle)", error=True)
    if r.section == "securite":
        return _text("la section Sécurité ne se change pas à la voix : sur la page, par le propriétaire", error=True)
    if _child():
        return _text("c'est un enfant qui parle : les réglages se changent avec papa ou maman", error=True)
    if "valeur" not in a:
        return _text("valeur attendue", error=True)
    ok, erreurs = config.valider(r.section, {r.cle: a["valeur"]})
    if erreurs:
        return _text(f"{r.libelle} : {'; '.join(erreurs.values())}", error=True)
    nouveau, avant = config.montrer_valeur(r, ok[r.id]), config.montrer_valeur(r, config.get(r.id))
    if nouveau == avant:
        return _text(f"{r.libelle} : déjà {avant}")
    if refus := owner_gate.require("reglage", r.id, nouveau, what=f"le réglage {r.libelle} ({avant} → {nouveau} ; {r.aide})"):
        return _text(refus, error=True)
    _, erreurs = config.set(r.section, {r.cle: a["valeur"]}, source="voix")
    if erreurs:
        return _text(f"{r.libelle} : {'; '.join(erreurs.values())}", error=True)
    ui_hook.show("parametres_cmd", op="recharger")
    return _text(f"{r.libelle} : {avant} → {nouveau}" + (" ; il prendra effet au prochain démarrage de Jarvis" if r.redemarrage else ""))


def _piloter(action: str, a: dict[str, Any], section: str) -> dict[str, Any]:
    from jarvis_core.socle.config import config
    from jarvis_core.socle.util import ui_hook

    etat = ui_hook.etat_interface.get("parametres") or {}
    if action == "etat":
        if not etat.get("ouvert"):
            return _text("le panneau Paramètres est fermé")
        return _text(f"panneau ouvert, section {etat.get('section')}, défilement {etat.get('pct')} %"
                     + (" (tout en bas)" if etat.get("en_bas") else "") + (", agrandi" if etat.get("grand") else ""))
    if ui_hook.emit is None:
        return _text("l'interface n'est pas là : le panneau ne se pilote que dedans", error=True)
    if action == "fermer":
        ui_hook.show("parametres_cmd", op="fermer")
        return _text("panneau Paramètres fermé")
    if action == "aller":
        cible = _plier(section)
        cible = cible if cible in PAGES else (config.section(cible).id if config.section(cible) else "")
        if not cible:
            return _text("section inconnue ; sections : " + ", ".join([*PAGES, *(s.id for s in config.SECTIONS)]), error=True)
        ui_hook.emit({"t": "ui_cmd", "cmd": "parametres"})
        ui_hook.show("parametres_cmd", op="section", section=cible)
        if appareil := str(a.get("appareil") or "").strip():
            ui_hook.show("parametres_cmd", op="appareil", id=appareil)
        return _text(f"panneau Paramètres sur la section {cible}")
    if not etat.get("ouvert"):
        return _text("le panneau Paramètres est fermé : action ouvrir ou aller d'abord", error=True)
    if action == "defiler":
        sens = str(a.get("sens") or "bas")
        ui_hook.show("parametres_cmd", op="defiler", sens=sens, fois=max(1, min(20, int(a.get("fois") or 1))))
        return _text(f"défilé ({sens}), avant : {etat.get('pct')} % ; action etat pour la nouvelle position")
    grand = str(a.get("taille") or "") == "grande"
    ui_hook.show("parametres_cmd", op="taille", grand=grand)
    return _text("panneau agrandi" if grand else "panneau revenu à sa taille normale")


async def _basculer(nom: str, actif: Any) -> dict[str, Any]:
    from jarvis_core.socle.registre import modules as M

    if not isinstance(actif, bool):
        return _text("actif attendu (true pour rallumer, false pour couper)", error=True)
    m = _trouver_module(nom)
    if m is None:
        return _text(f"module inconnu : {nom} ; action modules pour la liste", error=True)
    if raison := M.essentiel(m.module):
        return _text(f"le module {m.nom} est essentiel et ne se coupe pas : {raison}", error=True)
    if _child():
        return _text("c'est un enfant qui parle : les modules se règlent avec papa ou maman", error=True)
    if M.actif(m.module) == actif:
        return _text(f"module {m.nom} déjà {'actif' if actif else 'coupé'}")
    verbe = "le rallumage" if actif else "la coupure"
    if refus := owner_gate.require("module", m.module, actif, what=f"{verbe} du module {m.nom} ({len(m.outils)} outils)"):
        return _text(refus, error=True)
    fait, phrase = M.basculer(m.module, actif, source="voix")
    return _text(phrase, error=not fait)


@tool(
    "parametres",
    "Les paramètres de Jarvis (fichier jarvis.toml et trousseau). action ouvrir : ouvre la page Paramètres dans une "
    "fenêtre (« ouvre les paramètres », « montre-moi les réglages de la voix » : `section`). action lire : sans rien, "
    "la liste des sections ; avec `section` (voix, ecoute, coupure, reveil, cerveau, memoire, veilleur, maison, "
    "appareils, messages, projets, serveurs, bureau, securite) ses réglages ; avec `cherche` les réglages qui en "
    "parlent, et l'état des clés (présente, absente, refusée). action modules : les modules de Jarvis par destination, "
    "actifs, coupés ou essentiels, avec leur niveau de risque (`cherche` pour filtrer). action module : coupe "
    "(`actif` false) ou rallume (`actif` true) le module `module` (« coupe le module cinéma ») : accord du "
    "propriétaire exigé, un essentiel ne se coupe pas. Parcourir le panneau dans l'interface : action etat (ouvert, "
    "section, défilement), aller (`section`, ou accueil, cles, modules, modifies, infos ; rubriques de Pilotage : general, personas, experts, equipes, connexions, automatisations, connaissances-pilotage, foyer), defiler (`sens` : bas, haut, "
    "page_bas, page_haut, debut, fin ; `fois`), ajuster (`taille` : grande ou normale), fermer. Ne clique pas à l'écran "
    "pour ça. Sur une section appareils, aller avec `appareil` (son identifiant) ouvre sa fiche. action appareils : les "
    "appareils de Jarvis (tablette, téléphone, satellites, PC) ; avec `appareil` : sa fiche, ses capacités, ce que tu peux "
    "en faire et pourquoi pas. Vérifier sans rien changer : action diagnostic (`domaine` : cerveau, voix, ecoute), tester "
    "(`module`, ou `cle`, ou rien pour tous les modules), consommation (crédit API, jetons, ElevenLabs), modifies (les "
    "réglages différents de l'origine). action regler_appareil, `appareil` et `nom` ou `piece`, seulement si on te le "
    "demande : accord du propriétaire exigé. Changer un réglage : action regler, `reglage` (section.cle vu avec lire) et `valeur`, seulement si on te le "
    "demande ; l'accord du propriétaire est exigé, annonce-lui ce qui change. action redemarrer : redémarre ton propre Core "
    "(« redémarre-toi », « redémarre ton Core », parfois entendu « ton corps »), seulement si on te le demande. Jamais la section securite ; une clé ne se "
    "dit ni ne se lit jamais.",
    {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["ouvrir", "lire", "modules", "module", "etat", "aller", "defiler", "ajuster",
                                              "fermer", "regler", "appareils", "regler_appareil", "diagnostic", "tester",
                                              "consommation", "modifies", "redemarrer"]},
        "appareil": {"type": "string"}, "nom": {"type": "string"}, "piece": {"type": "string"},
        "domaine": {"type": "string"}, "cle": {"type": "string"},
        "section": {"type": "string"}, "cherche": {"type": "string"},
        "module": {"type": "string"}, "actif": {"type": "boolean"},
        "sens": {"type": "string", "enum": ["bas", "haut", "page_bas", "page_haut", "debut", "fin"]}, "fois": {"type": "integer"},
        "taille": {"type": "string", "enum": ["grande", "normale"]},
        "reglage": {"type": "string"}, "valeur": {"type": ["string", "number", "boolean", "array", "null"]}},
     "required": ["action"], "additionalProperties": False},
)
async def parametres(a: dict[str, Any]) -> dict[str, Any]:
    action = str(a.get("action") or "")
    section, cherche = str(a.get("section") or "").strip(), str(a.get("cherche") or "").strip()[:80]
    if action == "ouvrir":
        from jarvis_core.socle.config import config

        from jarvis_core.socle.util import ui_hook

        if ui_hook.emit is not None:      # dans l'interface, comme le bouton ⚙ PARAMÈTRES (3/11)
            ui_hook.emit({"t": "ui_cmd", "cmd": "parametres"})
            if section and config.section(_plier(section)):
                ui_hook.show("parametres_cmd", op="section", section=config.section(_plier(section)).id)
            return _text("page Paramètres ouverte dans l'interface")
        ancre = f"#{config.section(_plier(section)).id}" if section and config.section(_plier(section)) else ""
        _spawn("omarchy-launch-webapp", URL + ancre)   # sans interface : la page autonome
        return _text("page Paramètres ouverte" + (f" sur la section {section}" if ancre else ""))
    if action == "lire":
        return _text(_lire(section, cherche))
    if action == "modules":
        return _text(_lire_modules(cherche))
    if action == "module":
        return await _basculer(str(a.get("module") or "").strip()[:60], a.get("actif"))
    if action in ("etat", "aller", "defiler", "ajuster", "fermer"):
        return _piloter(action, a, section)
    if action == "regler":
        return await _regler(str(a.get("reglage") or "").strip()[:80], a)
    appareil = str(a.get("appareil") or "").strip()[:60]
    if action == "appareils":
        return await _appareils(appareil, cherche)
    if action == "regler_appareil":
        return await _regler_appareil(appareil, a)
    if action == "diagnostic":
        return await _diagnostic(str(a.get("domaine") or "").strip().lower())
    if action == "tester":
        return await _tester(str(a.get("module") or "").strip()[:60], str(a.get("cle") or "").strip()[:60])
    if action == "consommation":
        return await _consommation()
    if action == "redemarrer":
        from jarvis_core.desktop import cycle

        return _text(cycle.redemarrer(12.0))       # le temps de dire la phrase
    if action == "modifies":
        return _text(_modifies())
    return _text("action ouvrir, lire, modules, module, etat, aller, defiler, ajuster, fermer, regler, appareils, "
                 "regler_appareil, diagnostic, tester, consommation ou modifies", error=True)


PARAMETRES_TOOLS = [parametres]
