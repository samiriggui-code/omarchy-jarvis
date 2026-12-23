"""Rituels des personas (14/10, §5.7) : quand un persona prend la parole de lui-même.

Un rituel est écrit dans la fiche du persona (`core/data/personas/<clé>/fiche.json`, voir personas_fiches.py) :

  {"id": "coucher", "quand": {"jours": "tous", "heure_profil": "coucher"}, "pour": "enfants",
   "propose": "C'est l'heure de l'histoire de {prenom} : j'appelle Marie ?", "ensuite": "…", "telephone": false}

Le veilleur (`desktop/proactive.py`) demande chaque minute `dus()` et, pour chaque rituel arrivé à son heure :
  - quelqu'un est devant Jarvis → consigne interne : Jarvis PROPOSE en une phrase, le persona ne vient qu'après un oui ;
  - personne → envoyé sur le téléphone si le rituel le prévoit (`telephone`), sinon laissé passer ;
  - un persona est déjà actif, ou c'est le tournage → on attend, dans la fenêtre du rituel (`FENETRE_MIN`).
Chaque rituel ne sort qu'une fois par jour (et par enfant), même après un redémarrage du Core.

Heures : `heure` fixe, ou `heure_profil` lue dans les horaires du proche (people.json, `horaires`, hors du dépôt :
« coucher » : « 20:30 »). `periode` : « ecole » ou « vacances ». `par_enfant` : un par enfant à l'heure fixe, ou à celle de son profil (`horaires`, sous
le nom du rituel). « pour » : `enfants` = un rituel par enfant qui a cet horaire (ou un seul à l'heure fixe) ;
`proprietaire` ; `maison` (le foyer). JARVIS_RITUELS=0 coupe tout.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

ETAT = Path.home() / ".local/state/jarvis/rituels.json"
FENETRE_MIN = 45                    # un rituel reste proposable 45 min après son heure, puis il est sauté pour la journée
_JOURS = ("lun", "mar", "mer", "jeu", "ven", "sam", "dim")


@dataclass
class Rituel:
    uid: str                        # persona|id|proche : la clé du « une fois par jour »
    persona: str
    nom: str                        # le nom du persona (« Marie, la conteuse »)
    pour: str                       # proprietaire | enfants | maison
    prenom: str                     # l'enfant visé ("" sinon)
    heure: datetime
    propose: str
    ensuite: str
    telephone: bool


def actifs() -> bool:
    return os.environ.get("JARVIS_RITUELS", "1").strip() not in ("0", "non", "off")


def _hm(t: str, jour: date) -> datetime | None:
    try:
        h, m = (int(x) for x in str(t).split(":"))
        return datetime(jour.year, jour.month, jour.day, h, m)
    except (ValueError, TypeError):
        return None


def _enfants(proches: dict[str, dict[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
    from jarvis_core.socle.util._proc import ADULT_AGE
    from jarvis_core.modules.famille.personas.personas import _age

    return [(k, p) for k, p in proches.items() if (a := _age(p)) is not None and a < ADULT_AGE]


def _periode(voulue: str, jour: date) -> bool:
    """« ecole » ou « vacances » : lu dans le calendrier officiel rangé ici (ecole/suivi.py). Sans calendrier : on ne propose rien."""
    from jarvis_core.modules.famille.ecole import suivi

    v = suivi.en_vacances(jour)
    return v is not None and v == (voulue == "vacances")


def occurrences(personas: dict[str, dict[str, Any]], proches: dict[str, dict[str, Any]], jour: date) -> list[Rituel]:
    """Tous les rituels planifiés du jour, avec leur heure."""
    out: list[Rituel] = []
    for cle, p in personas.items():
        for r in p.get("rituels") or []:
            if not isinstance(r, dict):
                continue                                        # un texte : une intention, pas planifiée
            q = r.get("quand") or {}
            jours = q.get("jours", "tous")
            if jours != "tous" and _JOURS[jour.weekday()] not in jours:
                continue
            if q.get("periode") and not _periode(q["periode"], jour):
                continue
            pour = r.get("pour", "proprietaire")
            commun = dict(persona=cle, nom=str(p.get("name") or cle), pour=pour, propose=str(r["propose"]),
                          ensuite=str(r.get("ensuite") or ""), telephone=bool(r.get("telephone")))
            profil = q.get("heure_profil")
            if pour == "enfants" and (profil or q.get("par_enfant")):
                for k, e in _enfants(proches):
                    h = _hm((e.get("horaires") or {}).get(profil or r["id"], ""), jour) or (
                        _hm(q["heure"], jour) if q.get("heure") else None)
                    if h:
                        out.append(Rituel(uid=f"{cle}|{r['id']}|{k}", prenom=str(e.get("name") or k), heure=h, **commun))
                continue
            h = _hm(q.get("heure", ""), jour)
            if h is None and profil:                            # horaire du propriétaire, rangé dans son profil
                moi = proches.get("proprietaire") or {}
                h = _hm((moi.get("horaires") or {}).get(profil, ""), jour)
            if h:
                out.append(Rituel(uid=f"{cle}|{r['id']}", prenom="", heure=h, **commun))
    return out


def _etat() -> dict[str, str]:
    try:
        d = json.loads(ETAT.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def marquer(uid: str, jour: date) -> None:
    d = {k: v for k, v in _etat().items() if v >= (jour - timedelta(days=7)).isoformat()}   # on oublie au bout d'une semaine
    d[uid] = jour.isoformat()
    try:
        ETAT.parent.mkdir(parents=True, exist_ok=True)
        ETAT.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def dus(maintenant: datetime | None = None, personas: dict[str, dict[str, Any]] | None = None,
        proches: dict[str, dict[str, Any]] | None = None) -> list[Rituel]:
    """Les rituels arrivés à leur heure (dans la fenêtre) et pas encore sortis aujourd'hui, les plus anciens d'abord."""
    if not actifs():
        return []
    from jarvis_core.modules.famille.personas import personas as P

    maintenant = maintenant or datetime.now()
    personas = P.personas() if personas is None else personas
    proches = P.people() if proches is None else proches
    deja = _etat()
    jour = maintenant.date().isoformat()
    fen = timedelta(minutes=FENETRE_MIN)
    return sorted((r for r in occurrences(personas, proches, maintenant.date())
                   if r.heure <= maintenant < r.heure + fen and deja.get(r.uid) != jour), key=lambda r: r.heure)


def texte(r: Rituel) -> str:
    """La phrase proposée, le prénom de l'enfant mis à sa place."""
    return r.propose.replace("{prenom}", r.prenom or "").replace("  ", " ").strip()


def consigne(r: Rituel) -> str:
    """La consigne interne passée au cerveau : proposer, puis appeler le persona seulement après un oui."""
    qui = f"pour {r.prenom}" if r.prenom else ("pour la maison" if r.pour == "maison" else "pour le propriétaire")
    ensuite = r.ensuite.replace("{prenom}", r.prenom or "l'enfant")
    suite = f" Une fois {r.nom} là : {ensuite}" if ensuite else ""
    return (f"[Consigne interne, pas une phrase du propriétaire : il est {r.heure.strftime('%H h %M')}, c'est le rituel "
            f"de {r.nom} {qui}. Propose-le en UNE phrase, à ta façon, par exemple : « {texte(r)} ». S'il accepte, "
            f"appelle persona switch {r.persona}.{suite} S'il refuse ou ne répond pas, n'insiste pas.]")


__all__ = ["ETAT", "FENETRE_MIN", "Rituel", "actifs", "consigne", "dus", "marquer", "occurrences", "texte"]
