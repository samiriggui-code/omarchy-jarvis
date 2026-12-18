"""Ce qui entre dans le graphe sans qu'on le demande (accord de samir, 13/12) : les mails écrits par quelqu'un, les appels
WhatsApp passés avec Jarvis, les missions finies. Ni titres de fenêtres, ni fichiers. Aucun modèle n'est appelé.

Les appels et les missions arrivent par le bus (`brain/evenements.py`) ; les mails sont relevés toutes les `RELEVE_S`
secondes, en lecture seule (ils restent « non lus »). La première relève note seulement où en est la boîte : le passé
n'entre pas. Rien ne s'affiche ni ne se dit : la vue ouverte redemande son état elle-même.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from pathlib import Path
from typing import Any

from . import stockage

logger = logging.getLogger("jarvis.graphe")
RELEVE_S = 300
MISSIONS = {"terminée": "mission terminée", "échouée": "mission échouée", "arrêtée": "mission arrêtée"}


def contact(nom: str) -> dict[str, str]:
    """La carte d'une personne : la même pour un mail et un appel, si le nom est le même."""
    from jarvis_core.socle.util.texte import plier

    return {"id": "contact:" + (re.sub(r"[^\w]+", "-", plier(nom)).strip("-")[:80] or "inconnu"), "titre": nom}


def _quand(t: float) -> str:
    return time.strftime("%d/%m %H:%M", time.localtime(t))


def _actif() -> bool:
    from jarvis_core.socle.registre import modules

    return modules.actif("graphe")


# ── les évènements du bus ────────────────────────────────────────────────────────────────────────────────────────────
def _appel(ev: Any) -> None:
    d = ev.donnees
    if not (nom := str(d.get("contact") or "").strip()):
        return
    debut = float(d.get("debut") or ev.quand)
    minutes = max(1, round((ev.quand - debut) / 60))
    c = contact(nom)
    a = {
        "id": f"appel:whatsapp-{int(debut)}",
        "titre": f"Appel {'vidéo ' if d.get('video') else ''}à {nom}",
        "sous_titre": f"WhatsApp · environ {minutes} min",
        "quand": _quand(debut),
    }
    stockage.ecrire([c, a], [{"de": a["id"], "vers": c["id"], "relation": "avec"}], auto=True)


def _mission(ev: Any) -> None:
    d = ev.donnees
    if not d.get("id") or not d.get("titre"):
        return
    m = {
        "id": f"evenement:mission-{d['id']}",
        "titre": d["titre"],
        "sous_titre": MISSIONS[ev.type],
        "resume": d.get("resume") or "",
        "quand": _quand(ev.quand),
    }
    noeuds, liens = [m], []
    dossier = Path(str(d.get("dossier") or ""))
    if dossier.parent == Path.home() / "Projects":
        p = {"id": "projet:" + re.sub(r"\s+", "-", dossier.name), "titre": dossier.name}
        noeuds.append(p)
        liens.append({"de": m["id"], "vers": p["id"], "relation": "projet"})
    stockage.ecrire(noeuds, liens, auto=True)


async def sur_evenement(ev: Any) -> None:
    if (ev.source, ev.type) == ("whatsapp", "appel"):
        ecrire = _appel
    elif ev.source == "mission" and ev.type in MISSIONS:
        ecrire = _mission
    else:
        return
    if _actif():
        await asyncio.to_thread(ecrire, ev)


# ── les mails ────────────────────────────────────────────────────────────────────────────────────────────────────────
def relever() -> int:
    """Les mails arrivés depuis la dernière relève. → cartes posées."""
    from jarvis_core.connexions.mail import client

    if not client._creds():
        return 0
    repere = stockage.repere("mails")
    nouveau, mails = client.nouveaux(repere)
    personnes = [m for m in mails if not m["automatique"]]
    for m in personnes:
        c = contact(m["de"])
        e = {"id": f"email:{m['uid']}", "titre": m["objet"] or "(sans objet)", "sous_titre": m["de"], "quand": m["date"]}
        stockage.ecrire([c, e], [{"de": c["id"], "vers": e["id"], "relation": "a écrit"}], auto=True)
    if nouveau != repere:  # après l'écriture : une panne au milieu se rattrape à la relève suivante
        stockage.repere("mails", nouveau)
    if mails:
        logger.info("graphe · %d mail(s) relevé(s), %d carte(s)", len(mails), len(personnes))
    return len(personnes)


async def demarrer() -> None:
    """Tâche permanente du Core."""
    from jarvis_core.brain import evenements

    evenements.abonner(sur_evenement)
    while True:
        await asyncio.sleep(60)  # laisse le démarrage finir
        if _actif():
            try:
                await asyncio.to_thread(stockage.oublier)
                await asyncio.to_thread(relever)
            except Exception as exc:  # noqa: BLE001 — Gmail absent ou réseau coupé : on réessaie plus tard
                logger.info("graphe : relève des mails impossible (%s)", type(exc).__name__)
        await asyncio.sleep(RELEVE_S - 60)


__all__ = ["demarrer", "relever", "sur_evenement"]
