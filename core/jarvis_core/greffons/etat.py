"""L'état des greffons pour Paramètres, et les actions de la rubrique (installer, connecter, tester, allumer, couper,
désinstaller). Les routes `/greffons` (`surfaces/reglages_greffons.py`) n'appellent que ce fichier.

États : « non installé », « coupé », « allumé », « à connecter » (MCP sans compte), « en panne » (compétence dont les
fichiers ont bougé ou dont le lien manque), « mise à jour » (compétence installée à un autre commit que la fiche).
"""

from __future__ import annotations

import asyncio
from typing import Any

from jarvis_core.socle.config import config

from . import competence, mcp
from .catalogue import COMPETENCE, Greffon, charger, fiche

ETATS = ("non installé", "coupé", "allumé", "à connecter", "en panne", "mise à jour")
ACTIONS = ("installer", "connecter", "tester", "desinstaller", "basculer")
ACCORD = "ACCORD:"


def _etat(g: Greffon) -> tuple[str, str]:
    """(état, ce qui est demandé à samir ou « »)."""
    ecrit = config.greffons_ecrits().get(g.nom)
    if ecrit is None:
        return "non installé", ""
    if g.sorte == COMPETENCE:
        vue = competence.apercu(g.nom)
        if vue is not None and vue["commit"] != g.commit:
            return "mise à jour", f"réinstaller pour passer au commit {g.commit[:7]}"
        s = competence.sante(g.nom)
        if not s["ok"]:
            return "en panne", s["detail"]
    elif mcp.a_connecter(g):
        return "à connecter", "connecter le compte"
    return ("allumé" if ecrit else "coupé"), ""


def _ligne(g: Greffon) -> dict[str, Any]:
    etat, demande = _etat(g)
    return {"nom": g.nom, "sorte": g.sorte, "titre": g.titre, "description": g.description, "etat": etat,
            "depot": g.depot, "commit": g.commit[:7], "licence": g.licence, "demande": demande, "mcp": g.mcp}


def vue() -> dict[str, Any]:
    fiches, erreurs = charger()
    return {"greffons": [_ligne(g) for g in fiches], "erreurs": erreurs}


def detail(nom: str) -> dict[str, Any] | None:
    g = fiche(nom)
    if g is None:
        return None
    sortie = _ligne(g)
    if g.sorte == COMPETENCE:
        sortie.update(competence.apercu(nom) or {})
        sortie["commit"] = g.commit[:7]
    else:
        bloc = next((s for s in config.serveurs_mcp_ecrits() if s.get("nom") == g.mcp), None)
        sortie["outils"] = list((bloc or mcp._fiche_mcp(g) or {}).get("outils", []))
    return sortie


def _fait(g: Greffon, ok: bool, phrase: str) -> tuple[int, dict[str, Any]]:
    if ok:
        return 200, {"ok": True, "message": phrase, "greffon": _ligne(g)}
    return 400, {"erreur": phrase}


def _basculer(g: Greffon, actif: Any) -> tuple[int, dict[str, Any]]:
    if not isinstance(actif, bool):
        return 400, {"erreur": "actif attendu (true ou false)"}
    if g.sorte == COMPETENCE:
        ok, phrase = competence.allumer(g.nom) if actif else competence.couper(g.nom)
        if not ok and phrase.startswith(ACCORD):
            return 409, {"accord": "en attente", "question": phrase[len(ACCORD):]}
    else:
        ok, phrase = mcp.allumer(g.nom) if actif else mcp.couper(g.nom)
    return _fait(g, ok, phrase)


def agir(nom: str, action: str, corps: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """(code HTTP, corps) : 200 fait, 400 refusé, 404 inconnu, 409 accord de samir en attente."""
    g = fiche(nom)
    if g is None:
        return 404, {"erreur": "greffon inconnu"}
    if action not in ACTIONS:
        return 404, {"erreur": "action inconnue"}
    est_competence = g.sorte == COMPETENCE
    if action == "basculer":
        return _basculer(g, corps.get("actif"))
    if action == "installer":
        return _fait(g, *(competence.installer(g) if est_competence else mcp.installer(g)))
    if action == "connecter":
        return _fait(g, False, "une compétence ne se connecte pas.") if est_competence else _fait(g, *mcp.connecter(g))
    if action == "tester":
        if est_competence:
            s = competence.sante(nom)
            return _fait(g, bool(s["ok"]), s["detail"])
        r = asyncio.run(mcp.tester(g))
        return 200, {"ok": bool(r.get("ok")), "message": str(r.get("detail") or ""), "sonde": r, "greffon": _ligne(g)}
    if est_competence:
        return _fait(g, *competence.desinstaller(nom))
    return _fait(g, *mcp.desinstaller(g, oublier_compte=corps.get("oublier_compte") is True))


__all__ = ["ACTIONS", "ETATS", "agir", "detail", "vue"]
