"""Le check système (22/12) : la roue de la vue Graphe. Maquette et demandes : docs/claude/handoff/2026-12-22-check-systeme/.

La page demande, le Core lit et répond au fil de l'eau. Rien n'est corrigé ici : « Jarvis s'en occupe » passe par une phrase
ordinaire (`ask:`), donc par les accords et les garde-fous de toujours.

  graphe controle                    tout vérifier → controle_etat phase debut, puis points…, puis fin
  graphe controle refaire <code>     un seul point → phase points
  graphe controle cote <code>        mettre un point de côté, ou l'en sortir → phase points
  graphe controle reconnu <clé>      cet appareil est à moi → phase points (RES-2)
  graphe controle chemin <code>      le chemin de la panne, en données → controle_chemin
  graphe controle schema <code> <dark|light>   le même, dessiné par Archify → controle_schema
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from typing import Any

from . import etat, points, schema

logger = logging.getLogger("jarvis.controle")
Message = tuple[str, dict[str, Any]]
DELAI_S = 30.0                                          # par point : au-delà, « non vérifié »
_dernier: dict[str, dict[str, Any]] = {}               # code → dernier résultat (pour le schéma et la mise de côté)

__all__ = ["DELAI_S", "acces_refuse", "flux", "montrer"]


def acces_refuse(*, page: bool = False) -> str:
    """Vide si on est devant le PC et que ce n'est pas un enfant reconnu ; sinon la raison.
    `page` : la demande vient de la page du PC, par sa prise privée (orb.sock, 0600). Elle est sur place par construction, d'où
    qu'ait été dite la DERNIÈRE phrase (22/12 : après un message à distance, un clic sur l'écran était refusé). Même règle que
    le graphe. Pour un tour du modèle, l'origine du tour compte."""
    from jarvis_core.agents import roles
    from jarvis_core.socle.securite import garde

    if roles.role_courant() == roles.ENFANT:             # 22/12, samir : plus de visage ni de voix demandés, comme pour le graphe
        return "le check système n'est pas ouvert aux enfants"
    if not page and garde.origine_courante()[0] not in garde.SUR_PLACE:
        return "le check système ne s'affiche que sur l'écran du PC, devant le propriétaire"
    return ""


async def _lire(p: points.Point, pool: ThreadPoolExecutor | None = None) -> dict[str, Any]:
    try:
        c = await asyncio.wait_for(asyncio.get_running_loop().run_in_executor(pool, p.lire), DELAI_S)
    except Exception as exc:  # noqa: BLE001 — un contrôle en erreur se dit, il n'arrête pas les autres
        logger.warning("contrôle %s impossible (%s)", p.code, type(exc).__name__)
        c = points.Constat("rien", "Pas pu vérifier")
    r = {"code": p.code, "n": p.nom, **asdict(c)}
    if c.v in ("warn", "crit") and p.code in etat.lire()["de_cote"]:
        r["v"] = "pause"
    _dernier[p.code] = r
    return r


async def flux(arg: str) -> AsyncIterator[Message]:
    if refus := acces_refuse(page=True):
        yield "controle_etat", {"phase": "refus", "refus": refus}
        return
    ordre, _, reste = arg.strip().partition(" ")
    reste = reste.strip()
    if ordre == "":
        async for m in _tout():
            yield m
    elif ordre in ("schema", "chemin"):
        code, _, theme = reste.partition(" ")
        r = _dernier.get(code)
        if r is None:
            return
        genre = "pi" if code.startswith("SAT-") and r["d"].startswith("Allumé") else ""
        if ordre == "chemin":
            yield "controle_chemin", {"code": code, **schema.chemin(code, r["n"], r["d"], genre=genre)}
            return
        try:
            svg = await asyncio.to_thread(schema.dessiner, code, r["n"], r["d"], theme=theme.strip(), genre=genre)
            yield "controle_schema", {"code": code, "theme": theme.strip(), "svg": svg}
        except Exception as exc:  # noqa: BLE001 — Archify absent ou en échec : la carte le dit
            logger.warning("schéma %s impossible (%s)", code, type(exc).__name__)
            yield "controle_schema", {"code": code, "theme": theme.strip(), "svg": "", "erreur": "Le schéma n'a pas pu être dessiné."}
    elif ordre in ("refaire", "cote", "reconnu"):
        code = "RES-2" if ordre == "reconnu" else reste
        connus = {p.code: p for s in await asyncio.to_thread(points.systemes) for p in s.points}
        if code not in connus:
            return
        if ordre == "cote":
            etat.basculer("de_cote", code)
        elif ordre == "reconnu":
            etat.basculer("reconnus", reste[:12])
        yield "controle_etat", {"phase": "points", "points": [await _lire(connus[code])]}


async def montrer() -> dict[str, Any] | str:
    """Demandé à la voix : la roue s'ouvre et se remplit au PC. Rend le résultat en bref, ou la raison du refus."""
    from jarvis_core.socle.util import ui_hook

    if refus := acces_refuse():
        return refus
    if ui_hook.emit is None:
        return "l'interface n'est pas là, la roue ne peut pas s'afficher"
    ui_hook.emit({"t": "ui_cmd", "cmd": "open"})
    async for genre, donnees in _tout():
        ui_hook.show(genre, **donnees)
    r = list(_dernier.values())
    return {"verifies": len(r), "bons": sum(x["v"] == "ok" for x in r), "a_voir": [f"{x['n']} : {x['d']}" for x in r if x["v"] in ("crit", "warn")][:10]}


async def _tout() -> AsyncIterator[Message]:
    t0 = time.monotonic()
    syst = await asyncio.to_thread(points.systemes)
    frise = asyncio.ensure_future(asyncio.to_thread(points.erreurs))
    yield "controle_etat", {"phase": "debut", "quand": time.time(), "systemes": [
        {"c": s.code, "n": s.nom, "r": s.role, "q": s.quoi, "p": [{"code": p.code, "n": p.nom} for p in s.points]} for s in syst]}
    with ThreadPoolExecutor(8, thread_name_prefix="controle") as pool:
        taches = [asyncio.ensure_future(_lire(p, pool)) for s in syst for p in s.points]
        for t in asyncio.as_completed(taches):
            yield "controle_etat", {"phase": "points", "points": [await t]}
    try:
        yield "controle_etat", {"phase": "fin", "erreurs": await asyncio.wait_for(frise, 15), "duree": round(time.monotonic() - t0, 1)}
    except Exception:  # noqa: BLE001 — la frise manque : la roue vit sans elle
        yield "controle_etat", {"phase": "fin", "erreurs": [], "duree": round(time.monotonic() - t0, 1)}
    n = [r["v"] for r in _dernier.values()]
    logger.info("check système · %d points, %d à surveiller, %d critiques, %.1f s", len(n), n.count("warn"), n.count("crit"), time.monotonic() - t0)
