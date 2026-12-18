"""L'atelier, côté machine (3/11) : connaître un projet et sa fiche de lancement, ce qui tourne et prend des ressources,
et faire de la place, TOUJOURS sur l'accord du propriétaire.

Outil `atelier`. Le lancement complet reste `studio` action launch (il suit la fiche, brain/pile_dev.py) ; ici :
  - fiche : ce qu'il faut savoir du projet (fiche, HANDOFF/README, pile, services, prérequis manquants, ce qui tourne) ;
  - pile : démarre seulement la pile Docker légère du projet (avec `extras` : « avec langfuse ») ; arreter : l'arrête ;
  - ressources : ce qui tourne (piles Docker par projet, serveurs de dev de l'atelier, processus lourds, disque) ;
  - liberer / garder : la réponse du propriétaire à la question posée avant un lancement (ou sa demande directe) ;
    `liberer` passe par owner_gate (sa propre parole, après la question) ; rien n'est supprimé, seulement arrêté ;
  - relancer : redémarre une pile arrêtée ; nettoyer : vide le cache de construction de Docker (accord exigé).
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.config.foyer import fill
from jarvis_core.socle.securite import owner_gate
from jarvis_core.socle.util._proc import _child, _text

PROJECTS = Path.home() / "Projects"
LECTURES = ("fiche", "ressources", "garder", "recenser")


def _dossier(nom: str) -> Path | None:
    from jarvis_core.modules.dev.sessions.studio_tools import existing_project

    nom = existing_project(str(nom or "").strip())
    d = PROJECTS / nom
    return d if nom and d.is_dir() else None


async def _etat_pile(folder: Path, fiche: Any) -> list[dict[str, Any]]:
    if not fiche.compose:
        return []
    proc = await asyncio.create_subprocess_exec(*fiche.commande_infra("ps", complete=True), cwd=str(folder),
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), 20)
    except asyncio.TimeoutError:
        proc.kill()
        return []
    from jarvis_core.brain.ressources import _lignes_json

    txt = out.decode(errors="replace").strip()
    lignes = json.loads(txt) if txt.startswith("[") else _lignes_json(txt)
    return [{"service": l.get("Service"), "etat": l.get("State"), "sante": l.get("Health") or ""} for l in lignes]


def _go(txt: Any) -> float:
    """« 18.63GB (28%) » → 18.63 ; « 248.5MB » → 0.25."""
    import re

    m = re.match(r"\s*([\d.]+)\s*([kKMGT]?)B", str(txt or ""))
    return round(float(m.group(1)) * {"": 1e-9, "k": 1e-6, "K": 1e-6, "M": 1e-3, "G": 1, "T": 1e3}[m.group(2)], 2) if m else 0.0


def _ecran_ressources(inv: dict[str, Any], prop: Any) -> bool:
    """La scène « Ressources » (fenêtres génériques de l'outil display : barres, jauge, anneau, tableau)."""
    from jarvis_core.socle.util import ui_hook
    from jarvis_core.modules.corps.interface.display_tools import _prepare

    proposees = {p.nom for p in prop.piles}
    gardees = {p.nom: getattr(p, "raison_gardee", "") for p in prop.gardees}
    piles = [p for p in inv["piles"] if p["memoire_mo"] >= 1][:10]
    disque = inv["disque"]
    docker = {k: _go(v.get("recuperable")) for k, v in (disque.get("docker") or {}).items()}
    panels = [
        {"type": "chart", "kind": "bar", "title": "Mémoire par projet", "subtitle": "Mo, conteneurs Docker", "zone": "L",
         "labels": [p["pile"] for p in piles], "series": [{"name": "Mo", "values": [p["memoire_mo"] for p in piles]}]},
        {"type": "gauge", "title": "Disque", "zone": "B", "value": disque["occupe_pct"], "max": 100, "unit": "%",
         "label": f"{disque['libre_go']} Go libres sur {disque['total_go']}"},
        {"type": "table", "title": "Ce qui tourne", "zone": "R", "columns": ["Pile", "Mo", "Avant un lancement"],
         "rows": [[p["pile"], p["memoire_mo"], "proposée à l'arrêt (sur votre oui)" if p["pile"] in proposees
                   else f"gardée : {gardees.get(p['pile'], '')}"] for p in piles]},
    ]
    if any(docker.values()):
        panels.append({"type": "chart", "kind": "donut", "title": "Docker : place récupérable", "subtitle": "Go",
                       "zone": "R", "labels": list(docker), "series": [{"name": "Go", "values": list(docker.values())}]})
    prets = [r for r in (_prepare(p) for p in panels) if isinstance(r, dict)]
    if ui_hook.emit is not None:
        ui_hook.emit({"t": "ui_cmd", "cmd": "open"})
    return ui_hook.show("display", title="Ressources de la machine", subtitle="ce qui tourne et ce qui pourrait céder la place",
                        mode="replace", panels=prets)


def recensement() -> list[dict[str, Any]]:
    """Une ligne par projet de ~/Projects : d'où vient sa fiche et ce que sa pile légère démarre. Rien n'est exécuté."""
    from jarvis_core.brain import pile_dev

    out: list[dict[str, Any]] = []
    for d in sorted((p for p in PROJECTS.iterdir() if p.is_dir() and not p.name.startswith(".")), key=lambda p: p.name.lower()):
        ligne: dict[str, Any] = {"projet": d.name}
        try:
            f = pile_dev.charger(d)
        except pile_dev.FicheInvalide as exc:
            out.append({**ligne, "source": "fiche mal écrite", "erreur": str(exc)[:160]})
            continue
        if f is None:
            from jarvis_core.brain.mission_launch import _backend

            ligne["source"] = "détection d'avant" if _backend(d) or (d / "package.json").is_file() else "rien à lancer"
            out.append(ligne)
            continue
        ligne["source"] = f.source
        if f.compose:
            from jarvis_core.brain.pile_auto import _fusion

            sv = _fusion(d, [f.compose, *f.superposer])
            legere = len(f.services_infra) if f.services_infra else sum(
                1 for s in sv.values() if not s.get("profiles") or set(s["profiles"]) & set(f.profils))
            ligne["conteneurs"] = {"legere": legere, "total": len(sv)}
            if f.analyse.get("ecartes"):
                ligne["ecartes"] = sorted({"profils optionnels" if r.startswith("profil") else r
                                           for r in f.analyse["ecartes"].values() if not r.startswith("attend")})
        ligne["sur_la_machine"] = [s.titre or s.role for s in f.services]
        ligne["extras"] = f.noms_extras
        if manque := f.manquants(d):
            ligne["manque"] = manque
        out.append(ligne)
    return out


def _ecran_recensement(lignes: list[dict[str, Any]]) -> bool:
    """Le tableau des projets et le gain de chaque pile légère (fenêtres génériques de `display`)."""
    from jarvis_core.socle.util import ui_hook
    from jarvis_core.modules.corps.interface.display_tools import _prepare

    piles = [l for l in lignes if (l.get("conteneurs") or {}).get("total")]
    gain = [l for l in piles if l["conteneurs"]["legere"] is not None and l["conteneurs"]["legere"] < l["conteneurs"]["total"]]
    gain.sort(key=lambda l: l["conteneurs"]["total"] - l["conteneurs"]["legere"], reverse=True)
    sources: dict[str, int] = {}
    for l in lignes:
        sources[l["source"]] = sources.get(l["source"], 0) + 1
    panels = [
        {"type": "chart", "kind": "bar", "title": "Pile légère / pile complète", "subtitle": "conteneurs", "zone": "L",
         "labels": [l["projet"] for l in gain[:10]],
         "series": [{"name": "légère", "values": [l["conteneurs"]["legere"] for l in gain[:10]]},
                    {"name": "complète", "values": [l["conteneurs"]["total"] for l in gain[:10]]}]},
        {"type": "chart", "kind": "donut", "title": "D'où vient la fiche", "zone": "B",
         "labels": list(sources), "series": [{"name": "projets", "values": list(sources.values())}]},
        {"type": "table", "title": "Projets avec une pile", "zone": "R", "columns": ["Projet", "Légère", "Écarté", "Sur la machine"],
         "rows": [[l["projet"], f"{l['conteneurs']['legere'] if l['conteneurs']['legere'] is not None else '?'}/{l['conteneurs']['total']}",
                   ", ".join(l.get("ecartes") or []) or "—", ", ".join(l.get("sur_la_machine") or []) or "—"] for l in piles[:18]]},
    ]
    prets = [r for r in (_prepare(p) for p in panels) if isinstance(r, dict)]
    if ui_hook.emit is not None:
        ui_hook.emit({"t": "ui_cmd", "cmd": "open"})
    return ui_hook.show("display", title="Atelier : tous les projets", subtitle="ce que chaque pile légère démarre",
                        mode="replace", panels=prets)


async def _fiche(folder: Path) -> dict[str, Any]:
    from jarvis_core.brain import pile_dev
    from jarvis_core.brain.mission_launch import _answers

    try:
        fiche = pile_dev.charger(folder)
    except pile_dev.FicheInvalide as exc:
        return {"projet": folder.name, "fiche": f"mal écrite : {exc}"}
    out: dict[str, Any] = {"savoir": pile_dev.connaitre(folder)}
    if fiche is None:
        out["fiche"] = ("aucune : l'atelier lance le Core FastAPI et le front Node s'il les trouve. Pour un autre projet, "
                        f"écrire {pile_dev.FICHES}/{folder.name}.toml")
        return out
    out["fiche"] = fiche.as_dict()
    out["manquants"] = fiche.manquants(folder)
    out["pile_en_marche"] = await _etat_pile(folder, fiche)
    out["services_en_ligne"] = {s.titre or s.role: await asyncio.to_thread(_answers, s.sante or s.url)
                                for s in fiche.services if s.sante or s.url}
    return out


@tool(
    "atelier",
    fill("L'atelier côté machine : connaître un projet et le lancer léger, voir ce qui consomme, faire de la place. "
    "action fiche (`projet`) : ce qu'il faut savoir pour le présenter ou le commenter (résumé, HANDOFF/README, fiche de "
    "lancement : pile Docker légère, services, tests, prérequis manquants comme un .env, ce qui tourne déjà). "
    "Le lancement complet reste studio action launch, qui suit cette fiche. "
    "action pile (`projet`, `extras` facultatif comme [\"langfuse\"]) : démarre seulement l'infrastructure Docker du "
    "projet ; action arreter (`projet`) : arrête ce que l'atelier a lancé pour ce projet (rien n'est supprimé). "
    "action recenser : la vue d'ensemble de TOUS les projets de ~/Projects — pour chacun, d'où vient sa fiche (écrite, "
    "du dépôt, déduite de sa pile compose, ou l'ancienne détection), combien de conteneurs la pile légère démarre sur "
    "combien, ce qu'elle écarte (supervision, sauvegarde, profils) et ce qui tourne sur la machine. "
    "action ecrire (`projet`) : range la fiche déduite dans ~/.config/jarvis/projets/ pour l'ajuster (n'écrase rien). "
    "action ressources : ce qui tourne et prend de la mémoire (piles Docker par projet, serveurs de dev, processus, "
    "disque) — « qu'est-ce qui tourne pour rien ? ». "
    "RÈGLE : tu n'arrêtes JAMAIS rien de toi-même. Avant un lancement, le Core te donne la liste de ce qui traîne : "
    "annonce-la à %OWNER% et demande-lui ; à son oui, action liberer (`projet` = celui qu'on lance) ; à son non, "
    "action garder (`projet`). Il peut aussi le demander lui-même (« arrête ce qui traîne ») : action liberer, l'outil "
    "demande son accord et n'arrête qu'après. Si Docker réclame ses droits, la fenêtre de mot de passe s'ouvre et il le "
    "tape lui-même. action relancer (`pile`) : redémarre une pile arrêtée. action nettoyer : vide le cache de "
    "construction de Docker pour rendre du disque (accord exigé ; volumes et images jamais touchés)."),
    {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["fiche", "pile", "arreter", "ressources", "liberer", "garder", "relancer", "nettoyer", "recenser", "ecrire"]},
        "projet": {"type": "string"}, "pile": {"type": "string"},
        "extras": {"type": "array", "items": {"type": "string"}}},
     "required": ["action"], "additionalProperties": False},
)
async def atelier(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.brain import pile_dev, ressources

    action = a["action"]
    if _child() and action not in LECTURES:
        return _text("c'est un enfant qui parle : ça attendra papa ou maman.", error=True)
    projet = str(a.get("projet") or "").strip()

    if action == "ressources":
        inv = await ressources.inventaire()
        prop = await ressources.proposer(projet or "-")          # pour la colonne « avant un lancement » : n'arrête rien
        affiche = _ecran_ressources(inv, prop)
        inv["proposition"] = prop.as_dict()
        return _text(("À l'écran : mémoire par projet, disque, ce qui pourrait céder la place. Commente en deux ou trois "
                      "phrases, sans lire les fenêtres. " if affiche else "") + json.dumps(inv, ensure_ascii=False)[:6000])

    if action == "garder":
        if ressources.decider(projet, False):
            return _text(f"entendu : rien n'est arrêté, le lancement de {projet} continue. Dis-le en une phrase.")
        return _text("aucune question en attente : rien n'est arrêté.")

    if action == "liberer":
        attente = ressources.en_attente(projet) if projet else None
        prop = attente or await ressources.proposer(projet or "-")
        if prop.vide:
            return _text("rien ne traîne : il n'y a rien à arrêter.")
        if refus := owner_gate.require(ressources.KIND, prop.empreinte(), what=f"l'arrêt de {prop.en_clair()}"
                                       + (f" pour lancer {prop.actif}" if attente else "")):
            return _text(refus, error=True)
        if attente is not None:                       # le lancement attendait : c'est lui qui arrête, puis continue
            ressources.decider(projet, True)
            return _text(f"accordé : j'arrête {prop.en_clair()} et le lancement de {projet} continue. Dis-le en une phrase.")
        from jarvis_core.brain.mission_launch import _mot_de_passe

        res = await ressources.executer(prop, mot_de_passe=_mot_de_passe)
        return _text(json.dumps(res, ensure_ascii=False))

    if action == "relancer":
        pile = str(a.get("pile") or "").strip()
        if not pile:
            return _text("pile attendue (son nom, comme dans action ressources)", error=True)
        ok, txt = await ressources.relancer_pile(pile)
        return _text(txt, error=not ok)

    if action == "nettoyer":
        disque = await ressources.lire_disque()
        cache = (disque.get("docker") or {}).get("Build Cache", {})
        if refus := owner_gate.require("atelier_nettoyer", "build-cache",
                                       what=f"le vidage du cache de construction de Docker ({cache.get('recuperable') or '?'} à rendre)"):
            return _text(refus, error=True)
        ok, txt = await ressources.nettoyer_cache_construction()
        return _text(txt, error=not ok)

    if action == "recenser":
        lignes = await asyncio.to_thread(recensement)
        affiche = _ecran_recensement(lignes)
        return _text(("À l'écran : la pile de chaque projet. Donne la vue d'ensemble en trois phrases (combien de projets "
                      "allégés, les plus gros gains), sans lire le tableau. " if affiche else "")
                     + json.dumps(lignes, ensure_ascii=False)[:7000])

    folder = _dossier(projet)
    if folder is None:
        return _text(f"pas de projet {projet or '(vide)'} dans ~/Projects", error=True)

    if action == "fiche":
        return _text(json.dumps(await _fiche(folder), ensure_ascii=False)[:7000])

    if action == "ecrire":
        try:
            fiche = pile_dev.charger(folder)
        except pile_dev.FicheInvalide as exc:
            return _text(f"fiche mal écrite : {exc}", error=True)
        if fiche is None:
            return _text(f"rien à déduire pour {folder.name} : pas de pile compose (l'ancienne détection s'en charge)", error=True)
        if fiche.source == "fiche":
            return _text(f"{folder.name} a déjà sa fiche : {fiche.chemin}")
        try:
            chemin = pile_dev.ecrire(fiche)
        except FileExistsError as exc:
            return _text(f"une fiche existe déjà : {exc}", error=True)
        return _text(f"fiche de {folder.name} rangée dans {chemin} ; elle fait foi désormais. Dis-le en une phrase.")

    if action == "arreter":
        from jarvis_core.brain.mission_launch import stop_fiche

        faits = await stop_fiche(folder, folder.name)
        return _text(("arrêté : " + ", ".join(faits)) if faits else f"rien ne tournait pour {folder.name}")

    if action == "pile":
        try:
            fiche = pile_dev.charger(folder)
        except pile_dev.FicheInvalide as exc:
            return _text(f"fiche mal écrite : {exc}", error=True)
        if fiche is None or not fiche.compose:
            return _text(f"{folder.name} n'a pas de pile Docker dans sa fiche", error=True)
        if manque := fiche.manquants(folder):
            return _text(f"rien n'est lancé : il manque {', '.join(manque)} dans {folder.name}", error=True)
        extras = [str(x) for x in a.get("extras") or []]
        inconnus = [x for x in extras if x not in fiche.noms_extras]
        if inconnus:
            return _text(f"extras inconnus : {', '.join(inconnus)} ; possibles : {', '.join(fiche.noms_extras) or 'aucun'}", error=True)
        proc = await asyncio.create_subprocess_exec(*fiche.commande_infra("up", extras), cwd=str(folder),
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), 900)
        except asyncio.TimeoutError:
            proc.kill()
            return _text("la pile met plus de 15 minutes à démarrer : je l'ai laissée faire en fond", error=True)
        txt = out.decode(errors="replace").strip()
        return _text((f"pile de {folder.name} en ligne" + (f" avec {', '.join(extras)}" if extras else " (légère)"))
                     if proc.returncode == 0 else f"la pile ne démarre pas : {txt[-400:]}", error=proc.returncode != 0)

    return _text(f"action inconnue : {action}", error=True)


ATELIER_TOOLS = [atelier]
