"""Carnets des personas (14/10, §5.7 du cahier des charges) : où on en est, par persona et par proche.

Un programme (la saga de Marie, le menu de Gaston, le cycle de Victoria) ne tient dans le temps que si le persona sait
où il s'est arrêté. Le carnet le garde, HORS du dépôt :

  ~/.config/jarvis/carnets/<persona>/<proche>.json
      programme   : {nom, etape, total, detail, depuis}   où on en est (« saga du dragon », 3 sur 5, la dernière scène)
      historique  : [{t, texte}]                          ce qui a été fait (les 100 derniers)
      preferences : {cle: valeur}                         goûts, niveau, ce qui fait peur, allergies
      prive       : sa clé, dès qu'un autre adulte que le propriétaire y a écrit lui-même (`memoire/acces.py`)

`proche` est la clé d'un proche de people.json, `maison` pour le foyer (le menu de Gaston), `proprietaire` quand
personne d'autre n'est annoncé. Le texte passe par la garde mémoire (secrets masqués, injections retirées) avant
d'être écrit. Quand un persona à fiche est actif, `resume()` donne au cerveau une ligne : où on en est et la suite.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any
from jarvis_core.socle.util.texte import plier

DOSSIER = Path.home() / ".config/jarvis/carnets"
MAISON = "maison"
PROPRIETAIRE = "proprietaire"
_HISTORIQUE_MAX = 100
_TEXTE_MAX = 400


def _cle(t: str) -> str:
    t = plier(str(t or ""))
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:40]


def _propre(texte: Any) -> str:
    t = " ".join(str(texte or "").split())[:_TEXTE_MAX]
    try:
        from jarvis_core.socle.securite import memory_guard

        return memory_guard.sanitize(t, "carnet")
    except Exception:  # noqa: BLE001 — la garde absente ne bloque pas le carnet
        return t


def chemin(persona: str, proche: str) -> Path:
    p, q = _cle(persona), _cle(proche) or PROPRIETAIRE
    if not p:
        raise ValueError("persona manquant")
    return DOSSIER / p / f"{q}.json"


def lire(persona: str, proche: str) -> dict[str, Any]:
    try:
        d = json.loads(chemin(persona, proche).read_text(encoding="utf-8"))
        if isinstance(d, dict):
            d.setdefault("programme", {})
            d.setdefault("historique", [])
            d.setdefault("preferences", {})
            return d
    except (OSError, ValueError):
        pass
    return {"programme": {}, "historique": [], "preferences": {}}


def _ecrire(persona: str, proche: str, d: dict[str, Any]) -> None:
    from jarvis_core.memoire import acces

    f = chemin(persona, proche)
    if acces.auteur() == f.stem:      # un autre adulte écrit dans SON carnet : il devient le sien seul (memoire/acces.py)
        d["prive"] = f.stem
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(f)


def noter(persona: str, proche: str, texte: str) -> dict[str, Any]:
    """Ajoute une ligne à l'historique (une séance faite, un chapitre raconté, un plat réussi)."""
    texte = _propre(texte)
    if not texte:
        raise ValueError("rien à noter")
    d = lire(persona, proche)
    d["historique"] = [*d["historique"], {"t": datetime.now().isoformat(timespec="minutes"), "texte": texte}][-_HISTORIQUE_MAX:]
    _ecrire(persona, proche, d)
    return d


def programme(persona: str, proche: str, *, nom: str | None = None, etape: int | None = None,
              total: int | None = None, detail: str | None = None, avancer: bool = False) -> dict[str, Any]:
    """Pose ou fait avancer le programme. Un nouveau `nom` repart de l'étape 1 (sauf `etape` donnée)."""
    d = lire(persona, proche)
    pr = dict(d["programme"])
    if nom is not None and _propre(nom) and _propre(nom) != pr.get("nom"):
        pr = {"nom": _propre(nom), "etape": 1, "depuis": datetime.now().date().isoformat()}
    if total is not None:
        pr["total"] = max(1, int(total))
    if etape is not None:
        pr["etape"] = max(1, int(etape))
    elif avancer:
        pr["etape"] = int(pr.get("etape") or 0) + 1
    if detail is not None:
        pr["detail"] = _propre(detail)
    if not pr.get("nom"):
        raise ValueError("pas de programme : donne d'abord son nom")
    d["programme"] = pr
    _ecrire(persona, proche, d)
    return d


def preference(persona: str, proche: str, cle: str, valeur: str) -> dict[str, Any]:
    k = _cle(cle)
    if not k:
        raise ValueError("préférence sans nom")
    d = lire(persona, proche)
    v = _propre(valeur)
    if v:
        d["preferences"][k] = v
    else:
        d["preferences"].pop(k, None)
    _ecrire(persona, proche, d)
    return d


def resume(persona: str, proche: str) -> str:
    """Une ligne pour le cerveau : programme en cours, dernière séance, préférences. Vide si le carnet est vide."""
    d = lire(persona, proche)
    morceaux = []
    pr = d["programme"]
    if pr.get("nom"):
        pos = f"étape {pr.get('etape', 1)}" + (f" sur {pr['total']}" if pr.get("total") else "")
        fini = " (programme terminé : propose la suite)" if pr.get("total") and int(pr.get("etape", 1)) > int(pr["total"]) else ""
        morceaux.append(f"programme « {pr['nom']} », {pos}{fini}" + (f" ; {pr['detail']}" if pr.get("detail") else ""))
    if d["historique"]:
        h = d["historique"][-1]
        morceaux.append(f"dernière fois ({h['t'][:10]}) : {h['texte']}")
    if d["preferences"]:
        morceaux.append("à savoir : " + ", ".join(f"{k} = {v}" for k, v in list(d["preferences"].items())[:6]))
    return " ; ".join(morceaux)[:700]


__all__ = ["DOSSIER", "MAISON", "PROPRIETAIRE", "chemin", "lire", "noter", "preference", "programme", "resume"]
