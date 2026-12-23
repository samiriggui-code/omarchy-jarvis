"""Le suivi de chaque enfant (22/12, samir) : quoi travailler AUJOURD'HUI, ce qui est su, ce qui reste fragile, et les bonus de la maison.

  seance(cle, fiche, jour)   le plan du jour : une ou deux notions de SA classe et de la période en cours, ce qui a coincé, une étape de bonus
  noter(cle, notion, etat)   « sue », « en_cours » ou « fragile », après la séance
  bilan(cle, fiche, jour)    la semaine, pour les parents

En classe : le français ou les maths, un jour sur deux, et la matière vue il y a le plus longtemps. En vacances : une notion à revoir et du bonus, rien de
neuf. Un enfant qui change de classe en septembre suit tout seul le programme d'après (`classe_du_jour`). Chaque matière et chaque bonus a SON personnage (champ `programme` de sa fiche) :
Ève suit tout et passe la main ; appelé directement, un personnage ne propose que sa part. Les bonus sont des parcours de la maison
(`core/data/bonus/<thème>.json`), hors programme ; ceux d'un enfant sont dans son profil (`bonus`), sinon `BONUS_DEFAUT`.
Rien ne quitte la maison : `~/.local/share/jarvis/revisions/suivi-<clé>.json` (600), jamais dans le dépôt.
"""
from __future__ import annotations

import json
import os
import tomllib
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

from jarvis_core.modules.famille.ecole import programme, revisions

BONUS = Path(__file__).resolve().parents[4] / "data/bonus"
BONUS_DEFAUT = ("anglais", "informatique", "ciel", "kabyle", "ia", "logique", "histoires", "monde", "cuisine", "presenter", "corps")
ETATS = ("en_cours", "sue", "fragile")
APRES = {"CE2": "CM1", "CM1": "CM2", "CM2": "6e"}
_FORTES = ("français", "mathématiques")


def _fichier(cle: str) -> Path:
    return revisions.ROOT / f"suivi-{cle}.json"


def lire(cle: str) -> dict[str, Any]:
    vide: dict[str, Any] = {"notions": {}, "bonus": {}, "seances": []}
    try:
        d = json.loads(_fichier(cle).read_text(encoding="utf-8"))
        return {**vide, **d} if isinstance(d, dict) else vide
    except (OSError, ValueError):
        return vide


def _ecrire(cle: str, d: dict[str, Any]) -> None:
    f = _fichier(cle)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(f)


def classe_du_jour(fiche: dict[str, Any], jour: date) -> str | None:
    """Sa classe à cette date. Le profil dit celle de l'année du programme rangé ici ; passé le 1er septembre suivant, c'est celle d'après."""
    niveau = programme.niveau_de(fiche.get("classe"))
    if niveau is None:
        return None
    annee = str((programme.lire(niveau) or {}).get("annee_scolaire") or "")
    try:
        rentree = date(int(annee.split("-")[1]), 9, 1)
    except (IndexError, ValueError):
        return niveau
    return APRES.get(niveau, niveau) if jour >= rentree else niveau


def en_vacances(jour: date) -> bool | None:
    """Zone de la maison, lue dans le programme rangé ici ; None si aucun n'est là."""
    for niveau in programme.NIVEAUX:
        if prog := programme.lire(niveau):
            per = programme.periode_du_jour(prog, jour)
            return bool(per and (per.get("en_vacances") or not per["debut"] <= jour.isoformat() <= per["fin"]))
    return None


def _notions(prog: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {x["id"]: {"id": x["id"], "matiere": m["nom"], "notion": x["libelle"], "source": x.get("source", "officiel")} for m in prog.get("matieres", []) for d in m["domaines"] for x in d["notions"]}


def bonus_de(fiche: dict[str, Any]) -> list[dict[str, Any]]:
    """Ses parcours hors programme, dans l'ordre de son profil ; un thème sans fichier est ignoré."""
    out = []
    for t in fiche.get("bonus") or BONUS_DEFAUT:
        f = BONUS / f"{Path(str(t)).name}.json"
        if f.is_file():
            out.append(json.loads(f.read_text(encoding="utf-8")))
    return out


@lru_cache(maxsize=1)
def equipe() -> tuple[str, ...]:
    """Les personnages de l'équipe Éducation (agents/equipes/education.toml), dans l'ordre."""
    t = tomllib.loads((Path(__file__).resolve().parents[3] / "agents/equipes/education.toml").read_text(encoding="utf-8"))["equipe"]
    return tuple(str(p) for p in t["personnages"])


def parts() -> dict[str, dict[str, list[str]]]:
    """La part de chaque personnage, telle qu'elle est écrite dans sa fiche (un personnage coupé n'en a plus)."""
    from jarvis_core.modules.famille.personas import personas

    ensemble = personas.personas()
    return {k: {"matieres": list(ensemble[k]["programme"].get("matieres") or []), "bonus": list(ensemble[k]["programme"].get("bonus") or [])}
            for k in equipe() if isinstance(ensemble.get(k, {}).get("programme"), dict)}


def _qui(quoi: str, matiere: bool = True) -> str:
    """Le personnage à qui revient cette matière ou ce bonus ; Ève s'il n'y en a pas."""
    champ = "matieres" if matiere else "bonus"
    return next((k for k, p in parts().items() if quoi in p[champ]), "eve")


def _sa_part(persona: str) -> dict[str, list[str]] | None:
    """None : tout (Ève, ou Jarvis lui-même)."""
    p = parts().get(persona)
    return None if p is None or "toutes" in p["matieres"] else p


def _bonus_du_jour(d: dict[str, Any], fiche: dict[str, Any], jour: date, theme: str = "", part: dict[str, list[str]] | None = None) -> dict[str, Any] | None:
    parcours = [b for b in bonus_de(fiche) if (part is None or b["cle"] in part["bonus"]) and (not theme or theme.lower() in (b["cle"], b["nom"].lower()))]
    if not parcours:
        return None
    tour = jour.toordinal() % len(parcours)          # celui qu'on n'a pas fait depuis le plus longtemps ; à égalité, on tourne avec les jours
    _, b = min(enumerate(parcours), key=lambda x: ((d["bonus"].get(x[1]["cle"]) or {}).get("vu", ""), (x[0] - tour) % len(parcours)))
    n = int((d["bonus"].get(b["cle"]) or {}).get("etape", 0))
    e = b["etapes"][n % len(b["etapes"])]
    return {"theme": b["cle"], "nom": b["nom"], "etape": n % len(b["etapes"]) + 1, "sur": len(b["etapes"]), **e, "avec": _qui(b["cle"], matiere=False), **({"regle": b["regle"]} if b.get("regle") else {})}


def seance(cle: str, fiche: dict[str, Any], jour: date, theme: str = "", persona: str = "") -> dict[str, Any]:
    niveau = classe_du_jour(fiche, jour)
    d, prenom = lire(cle), str(fiche.get("name") or cle)
    if niveau is None:
        return {"erreur": f"la classe de {prenom} n'est pas dans son profil"}
    prog, part = programme.lire(niveau), _sa_part(persona)
    bonus = _bonus_du_jour(d, fiche, jour, theme, part)
    if prog is None:
        return {"prenom": prenom, "classe": niveau, "a_travailler": [], "bonus": bonus, "attention": f"le programme de {niveau} n'est pas encore rangé ici : le dire, et ne pas l'inventer"}
    toutes, per, vac = {i: n for i, n in _notions(prog).items() if part is None or n["matiere"] in part["matieres"]}, programme.periode_du_jour(prog, jour) or {}, bool(en_vacances(jour))
    vues, hier = d["notions"], (jour - timedelta(days=2)).isoformat()
    ici = [toutes[i] for i in per.get("notions", []) if i in toutes]
    fragiles = sorted((toutes[i] for i, s in vues.items() if i in toutes and s["etat"] in ("fragile", "en_cours") and s["vu"] <= hier), key=lambda n: (vues[n["id"]]["etat"] != "fragile", vues[n["id"]]["vu"]))
    choix: list[dict[str, Any]] = []

    def prendre(n: dict[str, Any] | None, pourquoi: str) -> None:
        if n and all(n["id"] != c["id"] for c in choix):
            choix.append({**n, "pourquoi": pourquoi, "avec": _qui(n["matiere"])})

    prendre(fragiles[0] if fragiles else None, "à consolider")
    if not vac:
        derniere: dict[str, str] = {}
        for i, s in vues.items():
            if i in toutes:
                derniere[toutes[i]["matiere"]] = max(derniere.get(toutes[i]["matiere"], ""), s["vu"])
        neuves = [n for n in ici if n["id"] not in vues]
        forte = _FORTES[jour.toordinal() % 2]
        prendre(next((n for n in neuves if n["matiere"] == forte), None), "au programme de la période")
        autres = sorted({n["matiere"] for n in neuves} - ({forte} if part else set(_FORTES)), key=lambda m: (derniere.get(m, ""), m))
        if autres and len(choix) < 2:
            prendre(next(n for n in neuves if n["matiere"] == autres[0]), "au programme de la période")
    elif not choix:
        sues = sorted((toutes[i] for i, s in vues.items() if i in toutes and s["etat"] == "sue"), key=lambda n: vues[n["id"]]["vu"])
        prendre(sues[0] if sues else None, "à se rappeler en jouant")
    return {"prenom": prenom, "classe": niveau, "periode": per.get("numero"), "vacances": vac, "a_travailler": choix[:2], "questions_ratees": revisions.a_revoir(cle)[:4], "bonus": bonus,
            "methode": "vacances : dix minutes au plus, un jeu, jamais une leçon" if vac else "vingt minutes au plus : une notion à la fois, des exemples, un quiz court",
            "ensuite": "`avec` = le personnage à qui revient cette partie : proposer de lui passer la main (persona switch), ou la faire soi-même ; pour la page officielle : connaissances, avec classe ; à la fin, revision action noter pour chaque notion travaillée, et pour le bonus s'il est fait"}


def noter(cle: str, quoi: str, etat: str, jour: date, fiche: dict[str, Any]) -> str:
    d = lire(cle)
    if quoi in {b["cle"] for b in bonus_de(fiche)}:
        b = d["bonus"].setdefault(quoi, {"etape": 0, "vu": ""})
        if etat == "sue":
            b["etape"] = int(b["etape"]) + 1
        b["vu"] = jour.isoformat()
    else:
        niveau = classe_du_jour(fiche, jour)
        toutes = _notions(programme.lire(niveau) or {}) if niveau else {}
        if quoi not in toutes:
            return ""
        s = d["notions"].setdefault(quoi, {"fois": 0})
        s.update(etat=etat, vu=jour.isoformat(), fois=int(s["fois"]) + 1)
        quoi = toutes[quoi]["notion"]
    if not d["seances"] or d["seances"][-1] != jour.isoformat():
        d["seances"] = [*d["seances"], jour.isoformat()][-120:]
    _ecrire(cle, d)
    return quoi


def bilan(cle: str, fiche: dict[str, Any], jour: date) -> dict[str, Any]:
    d, depuis = lire(cle), (jour - timedelta(days=6)).isoformat()
    niveau = classe_du_jour(fiche, jour)
    toutes = _notions(programme.lire(niveau) or {}) if niveau else {}
    semaine = {i: s for i, s in d["notions"].items() if s["vu"] >= depuis and i in toutes}

    def dire(etat: str, lot: dict[str, Any]) -> list[str]:
        return [f"{toutes[i]['matiere']} : {toutes[i]['notion']}" for i, s in lot.items() if i in toutes and s["etat"] == etat]

    return {"prenom": str(fiche.get("name") or cle), "classe": niveau, "seances_cette_semaine": len([s for s in d["seances"] if s >= depuis]), "sues": dire("sue", semaine)[:6], "fragiles": dire("fragile", d["notions"])[:6],
            "questions_ratees": revisions.a_revoir(cle)[:4], "bonus": [f"{b['nom']} : étape {min(int((d['bonus'].get(b['cle']) or {}).get('etape', 0)) + 1, len(b['etapes']))} sur {len(b['etapes'])}" for b in bonus_de(fiche)]}


def trouver(prenom: str) -> tuple[str, dict[str, Any]] | None:
    """L'enfant visé : celui qu'on nomme, sinon celui qui parle."""
    from jarvis_core.modules.famille.personas import personas
    from jarvis_core.socle.util.texte import plier

    gens = personas.people()
    cle = programme._cle_enfant() if not prenom else next((k for k, p in gens.items() if plier(prenom) in (plier(k), plier(str(p.get("name") or "")))), None)
    return (cle, gens[cle]) if cle and cle in gens and programme.niveau_de(gens[cle].get("classe")) else None


__all__ = ["BONUS_DEFAUT", "ETATS", "bilan", "bonus_de", "classe_du_jour", "en_vacances", "lire", "noter", "seance", "trouver"]
