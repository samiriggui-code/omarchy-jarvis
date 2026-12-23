"""Le suivi des enfants et l'équipe Éducation (ecole/suivi.py) : tout est inventé ici, aucun vrai enfant."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from jarvis_core.modules.famille.ecole import programme, revisions
from jarvis_core.modules.famille.ecole import suivi as S
from jarvis_core.modules.famille.personas import personas_fiches as F
from jarvis_core.modules.famille.personas import rituels as R

FICHE: dict[str, Any] = {"name": "Lou", "classe": "CM2", "birth": "2016-05-01"}
ECOLE, LENDEMAIN, VACANCES, RENTREE = date(2027, 1, 12), date(2027, 1, 13), date(2026, 12, 23), date(2027, 9, 6)


def _prog() -> dict[str, Any]:
    def m(nom: str, *ids: str) -> dict[str, Any]:
        return {"nom": nom, "domaines": [{"nom": nom, "notions": [{"id": i, "libelle": f"notion {i}"} for i in ids]}]}

    return {"niveau": "CM2", "annee_scolaire": "2026-2027", "matieres": [m("français", "f1", "f2"), m("mathématiques", "m1", "m2"), m("sciences", "s1"), m("EMC", "e1")]}


@pytest.fixture(autouse=True)
def _maison(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(revisions, "ROOT", tmp_path)
    monkeypatch.setattr(programme, "lire", lambda n: _prog() if n == "CM2" else None)

    def periode(_p: dict[str, Any], j: date) -> dict[str, Any]:
        return {"numero": 3, "debut": "2027-01-04", "fin": "2027-02-12", "en_vacances": j < date(2027, 1, 4), "notions": ["f1", "f2", "m1", "m2", "s1", "e1"]}

    monkeypatch.setattr(programme, "periode_du_jour", periode)


def test_seance_alterne_et_nomme_le_bon_personnage() -> None:
    a, b = S.seance("lou", FICHE, ECOLE), S.seance("lou", FICHE, LENDEMAIN)
    assert {a["a_travailler"][0]["matiere"], b["a_travailler"][0]["matiere"]} == {"français", "mathématiques"}
    qui = {n["matiere"]: n["avec"] for r in (a, b) for n in r["a_travailler"]}
    assert qui["français"] == "prof" and qui["mathématiques"] == "mathematicien" and qui["EMC"] == "historien"


def test_chacun_ne_propose_que_sa_part() -> None:
    r = S.seance("lou", FICHE, ECOLE, persona="scientifique")
    assert [n["matiere"] for n in r["a_travailler"]] == ["sciences"] and r["bonus"]["theme"] in ("informatique", "ia")
    r = S.seance("lou", FICHE, ECOLE, persona="conteur")
    assert r["a_travailler"] == [] and r["bonus"]["theme"] == "histoires"


def test_ce_qui_coince_revient_en_premier() -> None:
    assert S.noter("lou", "m1", "fragile", date(2027, 1, 8), FICHE) == "notion m1"
    premier = S.seance("lou", FICHE, ECOLE)["a_travailler"][0]
    assert premier["id"] == "m1" and premier["pourquoi"] == "à consolider"
    assert S.noter("lou", "inventée", "sue", ECOLE, FICHE) == ""
    assert (revisions.ROOT / "suivi-lou.json").stat().st_mode & 0o777 == 0o600


def test_bonus_avance_et_tourne() -> None:
    un = S.seance("lou", FICHE, ECOLE, theme="ia")["bonus"]
    S.noter("lou", "ia", "sue", ECOLE, FICHE)
    assert un["etape"] == 1 and S.seance("lou", FICHE, ECOLE, theme="ia")["bonus"]["etape"] == 2
    assert S.seance("lou", FICHE, ECOLE)["bonus"]["theme"] != S.seance("lou", FICHE, LENDEMAIN)["bonus"]["theme"]


def test_vacances_et_changement_de_classe() -> None:
    r = S.seance("lou", FICHE, VACANCES)
    assert r["vacances"] and r["a_travailler"] == [] and r["bonus"]
    r = S.seance("lou", FICHE, RENTREE)          # le programme de 6e n'est pas rangé dans ce test
    assert r["classe"] == "6e" and r["a_travailler"] == [] and "ne pas l'inventer" in r["attention"]


def test_bilan() -> None:
    S.noter("lou", "f1", "sue", ECOLE, FICHE)
    S.noter("lou", "m1", "fragile", ECOLE, FICHE)
    b = S.bilan("lou", FICHE, ECOLE)
    assert b["seances_cette_semaine"] == 1 and b["sues"] == ["français : notion f1"] and b["fragiles"] == ["mathématiques : notion m1"]


def test_parcours_bonus_bien_formes() -> None:
    from jarvis_core.modules.famille.personas import personas

    fichiers = sorted(S.BONUS.glob("*.json"))
    assert set(S.BONUS_DEFAUT) <= {f.stem for f in fichiers}
    for f in fichiers:
        b = json.loads(f.read_text("utf-8"))
        assert b["cle"] == f.stem and b["nom"] and len(b["etapes"]) >= 4 and all(e["titre"] for e in b["etapes"]), f.name
    parts = [personas.personas(tous=True)[p]["programme"] for p in S.equipe()]
    assert set(S.BONUS_DEFAUT) <= {x for p in parts for x in p["bonus"]}


def test_fiches_refusent_une_part_ou_une_periode_fausse() -> None:
    fiche = json.loads((F.DOSSIER / "eve/fiche.json").read_text("utf-8"))
    assert F.valider("eve", fiche) is None
    assert "programme" in str(F.valider("eve", {**fiche, "programme": {"matieres": "toutes"}}))
    assert "periode" in str(F.valider_rituel({"id": "x-y", "propose": "p", "quand": {"heure": "10:00", "periode": "été"}}))


def test_rituels_selon_l_annee() -> None:
    eve = {"eve": {"name": "Ève", "rituels": json.loads((F.DOSSIER / "eve/fiche.json").read_text("utf-8"))["rituels"]}}
    gens = {"lou": FICHE, "max": {"name": "Max", "classe": "CM2", "birth": "2018-05-01", "horaires": {"seance": "18:15"}}}

    def ids(j: date) -> list[str]:
        return sorted(r.uid for r in R.occurrences(eve, gens, j))

    assert ids(ECOLE) == ["eve|seance|lou", "eve|seance|max"]
    assert {r.prenom: f"{r.heure:%H:%M}" for r in R.occurrences(eve, gens, ECOLE)} == {"Lou": "17:45", "Max": "18:15"}
    assert ids(date(2026, 12, 24)) == ["eve|vacances|lou", "eve|vacances|max"]          # un jeudi de vacances
    assert ids(date(2027, 1, 17)) == ["eve|bilan"]
