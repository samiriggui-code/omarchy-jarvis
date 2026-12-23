"""Le brief PERSONNEL du propriétaire (14/10) : le matin pour démarrer la journée, le soir à son retour.

Différent de la présentation publique (`presentation.py`, l'ancien « brief ») : ici tout est privé, pour lui seul.

  - MATIN : ce qu'il y a à faire et sur quoi travailler — l'agenda du jour, les mails non lus, les appels manqués,
    l'état des projets (lots, agents au travail), ce qui s'est passé cette nuit, le monde cette nuit (séismes forts,
    catastrophes en cours, feux près de la maison : `monde_tools.py`, JARVIS_MONDE=0 le coupe), les actualités (outil
    `actus` : France, Europe, monde, vidéo du jour, Facebook et LinkedIn, puis tech, IA et dépôts), puis le diagnostic.
  - SOIR : le rapport de la journée (outil `journee` : chiffres, courbe du ProDesk, frise, iPads des filles,
    projets), l'agenda de demain, les mails non lus, les appels manqués, les actualités du jour (`actus`), puis le
    diagnostic de Jarvis.

Le diagnostic (`diagnostic.py`) relève les anomalies du fonctionnement de Jarvis (plantages, échecs du cerveau, envois
ratés, services muets, réglages manquants, requêtes refusées) et les décisions à prendre ; il est gardé dans Obsidian.

L'outil `brief` prépare les données et une scène (fenêtres), puis rend au cerveau l'enchaînement à jouer : il appelle
lui-même les outils qui ont leurs fenêtres (agenda, gmail, journee, weather) et raconte en commentant.
Le veilleur (`desktop/proactive.py`) le PROPOSE : au premier passage devant le PC le matin, et au retour le soir
(`JARVIS_BRIEF_AUTO` : « proposer » par défaut, « lancer » pour le faire d'office, « 0 » pour ne rien proposer).
"""
from __future__ import annotations

import asyncio
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _text

ETAT = Path.home() / ".local/state/jarvis/brief-quotidien.json"


def moment_du_jour(h: int | None = None) -> str:
    h = datetime.now().hour if h is None else h
    return "matin" if 4 <= h < 14 else "soir"


def deja_fait(moment: str) -> bool:
    import json

    try:
        return json.loads(ETAT.read_text(encoding="utf-8")).get(moment) == datetime.now().strftime("%Y-%m-%d")
    except (OSError, ValueError):
        return False


def marquer(moment: str) -> None:
    import json

    try:
        d = json.loads(ETAT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    d[moment] = datetime.now().strftime("%Y-%m-%d")
    ETAT.parent.mkdir(parents=True, exist_ok=True)
    ETAT.write_text(json.dumps(d), encoding="utf-8")


def mode_auto() -> str:
    return os.environ.get("JARVIS_BRIEF_AUTO", "proposer").strip().lower()


def _appels_manques() -> str | None:
    try:
        from jarvis_core.modules.maison.home_assistant.homeassistant import HomeAssistantAdapter

        ha = HomeAssistantAdapter()
        if not ha.configured:
            return None
        return str(ha._get("/api/states/sensor.freebox_v9_r1_appels_manques").get("state"))
    except Exception:  # noqa: BLE001
        return None


def _projets() -> list[dict[str, Any]]:
    try:
        from jarvis_core.modules.satellites.satellite_salon.salon_gateway import etat_projets

        return etat_projets()
    except Exception:  # noqa: BLE001
        return []


async def _monde() -> tuple[str, dict[str, Any] | None]:
    """Le monde cette nuit (monde_tools.py) : borné à 12 s pour ne jamais retenir le brief ; on dit si ça n'a pas répondu."""
    try:
        from jarvis_core.modules.monde.monde.monde_tools import pour_le_brief

        return await asyncio.wait_for(asyncio.to_thread(pour_le_brief), timeout=12)
    except asyncio.TimeoutError:
        return "Le monde cette nuit : les sources publiques n'ont pas répondu à temps.", None
    except Exception:  # noqa: BLE001 — le monde est un bonus du brief
        return "", None


def _panneaux_diag(diag: dict[str, Any]) -> list[dict[str, Any]]:
    an = diag.get("anomalies") or []
    c = diag.get("compte") or {}
    p: list[dict[str, Any]] = [{"type": "stats", "title": "Mon diagnostic", "subtitle": f"{diag['periode_h']:.0f} dernières heures",
                                "zone": "L", "items": [{"label": t, "value": n} for t, n in c.items()][:5]
                                + [{"label": "Décisions à prendre", "value": diag.get("decisions", 0)}]}]
    if an:
        p.append({"type": "table", "title": "Anomalies", "zone": "B", "columns": ["Type", "Quoi", "Nb", "Dernière", "Où"],
                  "rows": [[a["type"] + (" ⚠" if a.get("decision") else ""), a["titre"], a["nombre"], a["derniere_h"],
                            a.get("ou") or a.get("service") or ""] for a in an[:10]]})
    return p


def _panneaux_brief(appels: str | None, projets: list[dict[str, Any]], diag: dict[str, Any]) -> list[dict[str, Any]]:
    stats = [{"label": "Appels manqués", "value": appels if appels and appels not in ("unknown", "unavailable") else "?"},
             {"label": "Anomalies", "value": sum((diag.get("compte") or {}).values())},
             {"label": "Décisions à prendre", "value": diag.get("decisions", 0)}]
    p: list[dict[str, Any]] = [{"type": "stats", "title": "En bref", "zone": "L", "items": stats}]
    if projets:
        p.append({"type": "progress", "title": "Projets", "zone": "R",
                  "items": [{"label": x["projet"] + (f" · {x['agents_au_travail']} agent(s)" if x.get("agents_au_travail") else ""),
                             "value": x["lots_integres"], "max": max(1, x["lots_total"])} for x in projets[:6]]})
    return p


def _scene(titre: str, panneaux: list[dict[str, Any]]) -> None:
    from jarvis_core.socle.util import ui_hook
    from jarvis_core.modules.corps.interface.display_tools import _prepare

    prets = [x for x in (_prepare(p) for p in panneaux) if not isinstance(x, str)]
    if not prets:
        return
    if ui_hook.emit is not None:
        ui_hook.emit({"t": "ui_cmd", "cmd": "open"})
    ui_hook.show("display", title=titre, subtitle=datetime.now().strftime("%d/%m · %H:%M"), mode="replace", panels=prets[:6])


@tool(
    "brief",
    "Le BRIEF PERSONNEL du propriétaire (« fais-moi le brief », « le brief du matin », « le brief du soir », « le brief "
    "de la journée », « qu'est-ce que j'ai aujourd'hui ? ») : moment = matin (démarrer la journée : agenda du jour, "
    "mails, appels manqués, projets, la nuit, les actualités, ton diagnostic) ou soir (son retour : le rapport de la "
    "journée, l'agenda de demain, mails, appels, les actualités, ton diagnostic) ; sans moment, selon l'heure. Prépare les données et la première scène, "
    "puis te dit quels outils enchaîner (chacun montre sa fenêtre). PRIVÉ : jamais pendant une présentation publique "
    "(outil presentation) ni devant du monde.",
    {"type": "object", "properties": {"moment": {"type": "string", "enum": ["matin", "soir"]}}, "additionalProperties": False},
)
async def brief(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.modules.corps.soi import diagnostic
    from jarvis_core.socle.securite.privacy import confidential

    if confidential():
        return _text("pas de brief personnel pendant une présentation ou un tournage : il est privé", error=True)
    moment = str(a.get("moment") or moment_du_jour())
    heures = 14.0 if moment == "matin" else 12.0
    diag, appels, projets = await asyncio.gather(asyncio.to_thread(lambda: diagnostic.analyser(heures, garder=False)),
                                                 asyncio.to_thread(_appels_manques), asyncio.to_thread(_projets))
    monde_ligne, monde_panneau = await _monde() if moment == "matin" else ("", None)
    marquer(moment)
    lignes = [f"BRIEF DU {moment.upper()} — {datetime.now():%A %d/%m, %H:%M}."]
    if appels and appels not in ("0", "unknown", "unavailable"):
        lignes.append(f"Appels manqués sur la Freebox : {appels}.")
    if projets:
        lignes.append("Projets : " + " ; ".join(
            f"{p['projet']} {p['lots_integres']}/{p['lots_total']} lots" + (f", {p['agents_au_travail']} agent(s) au travail"
                                                                             if p.get("agents_au_travail") else "")
            for p in projets[:6]) + ".")
    if monde_ligne:
        lignes.append(monde_ligne)
    lignes.append(diagnostic.texte(diag, max_lignes=8))
    if diag.get("note"):
        lignes.append(f"(Diagnostic gardé dans Obsidian : {diag['note']}.)")
    if moment == "matin":
        suite = ("ENCHAÎNE, en commentant chaque fenêtre en une ou deux phrases (règle d'or : tu converses, tu ne récites "
                 "pas) : 1) weather (aujourd'hui) ; 2) agenda days 1 (les rendez-vous du jour) ; 3) gmail inbox unread "
                 "true (seulement ce qui compte) ; 4) dis les appels manqués et l'état des projets ci-dessus, et propose "
                 "par quoi commencer la journée ; 5) s'il y a une ligne « Le monde cette nuit », dis-la en une phrase "
                 "(seulement ce qui est grave ou proche, et la source qui n'a pas répondu s'il y en a une) ; "
                 "6) actus partie monde moment matin (France, Europe, monde, la vidéo, ses réseaux : une phrase par "
                 "rubrique) puis actus partie tech moment matin (tech et IA, nouveaux projets, dépôts pour lui : ce qui "
                 "peut servir ses projets) ; 7) TERMINE par ton diagnostic : "
                 "appelle diagnostic avec heures 14 (ses fenêtres) ; dis les anomalies qui comptent (bugs et pannes "
                 "d'abord) et les DÉCISIONS à prendre, et propose de les corriger.")
    else:
        suite = ("ENCHAÎNE, en commentant chaque fenêtre en une ou deux phrases (règle d'or : tu converses, tu ne récites "
                 "pas) : 1) journee (le rapport de la journée : chiffres, courbe du ProDesk, frise, iPads des filles, "
                 "projets) ; 2) agenda days 1 offset 1 (demain) ; 3) gmail inbox unread true (seulement ce qui compte) ; "
                 "4) les appels manqués ; 5) actus partie monde moment soir (les infos du jour, la vidéo, ses réseaux : une "
                 "phrase par rubrique) puis actus partie tech moment soir ; 6) TERMINE par ton diagnostic de la journée : "
                 "appelle diagnostic avec heures 12 "
                 "(ses fenêtres) ; dis les anomalies qui comptent (bugs et pannes d'abord) et les DÉCISIONS à prendre ; "
                 "propose de les corriger demain.")
    _scene(f"Brief du {moment}", _panneaux_brief(appels, projets, diag) + ([monde_panneau] if monde_panneau else []))
    return _text("\n".join(lignes) + "\n\n[" + suite + "]")


@tool(
    "diagnostic",
    "Ton DIAGNOSTIC (« fais ton diagnostic », « qu'est-ce qui a planté ? », « tes anomalies », « tes bugs ») : relit "
    "ton propre journal (heures, 24 par défaut) et relève les anomalies de ton fonctionnement — plantages dans le "
    "code (fichier et fonction), échecs du cerveau, envois ratés, services muets, réglages manquants, requêtes "
    "refusées — regroupées et comptées, et les DÉCISIONS à prendre (une anomalie vue 3 jours ou plus). Les affiche en "
    "fenêtres et les garde dans Obsidian. Lecture seule : tu ne corriges rien sans qu'il le demande.",
    {"type": "object", "properties": {"heures": {"type": "number"}}, "additionalProperties": False},
)
async def diagnostic_outil(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.modules.corps.soi import diagnostic

    try:
        heures = max(1.0, min(168.0, float(a.get("heures") or 24)))
    except (TypeError, ValueError):
        heures = 24.0
    diag = await asyncio.to_thread(diagnostic.analyser, heures)
    _scene("Mon diagnostic", _panneaux_diag(diag))
    return _text(diagnostic.texte(diag, max_lignes=15) + (f"\n(Gardé dans Obsidian : {diag['note']}.)" if diag.get("note") else "")
                 + "\n\n[Dis l'essentiel en deux ou trois phrases : les bugs et pannes d'abord, puis les décisions à prendre.]")


@tool(
    "diagnostic_lire",
    "Lire le diagnostic de Jarvis en travail de fond, sans fenêtre : les anomalies relevées dans le journal de ses propres "
    "services sur `heures` (24 par défaut, 72 au plus), regroupées et comptées. Lecture seule : rien n'est corrigé ni gardé.",
    {"type": "object", "properties": {"heures": {"type": "number", "minimum": 1, "maximum": 72}},
     "additionalProperties": False},
)
async def diagnostic_lire(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.modules.corps.soi import diagnostic

    try:
        heures = max(1.0, min(72.0, float(a.get("heures") or 24)))
    except (TypeError, ValueError):
        heures = 24.0
    diag = await asyncio.to_thread(lambda: diagnostic.analyser(heures, garder=False))
    return _text(diagnostic.texte(diag, max_lignes=15))


BRIEF_TOOLS = [brief, diagnostic_outil, diagnostic_lire]

__all__ = ["BRIEF_TOOLS", "deja_fait", "marquer", "mode_auto", "moment_du_jour"]
