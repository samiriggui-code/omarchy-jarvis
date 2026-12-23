"""Programme scolaire de l'année (modules/famille/ecole/programme.py, scripts/ecole_extraire.py).

- lecture d'un programme.json, période en cours selon la date (vacances comprises), niveau de l'enfant qui parle ;
- réglage famille.programme_scolaire COUPÉ (défaut) : l'outil revision est rendu tel quel (même description, même
  schéma) ; allumé : l'action `programme` répond, le reste de revision est inchangé ;
- fiches des personas : les champs `public` et `bases` sont des données, rien n'entre dans la consigne ;
- calendrier zone C 2026-2027 et répartition proposée (jamais marquée officielle).
Aucun réseau, aucun fichier de la maison : tout est dans un dossier temporaire.
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

import pytest

CORE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(CORE))
sys.path.insert(0, str(CORE / "scripts"))

import ecole_extraire as E  # noqa: E402
import ecole_notions as N  # noqa: E402

from jarvis_core.modules.famille.ecole import programme as P  # noqa: E402
from jarvis_core.modules.famille.ecole.school_tools import SCHOOL_TOOLS  # noqa: E402

PERIODES = [
    {"numero": 1, "debut": "2026-09-01", "fin": "2026-10-17", "notions": ["ce2-ma-1"], "source": "proposition"},
    {
        "numero": 2,
        "debut": "2026-11-02",
        "fin": "2026-12-19",
        "notions": ["ce2-ma-2", "ce2-fr-1"],
        "source": "proposition",
    },
    {"numero": 3, "debut": "2027-01-04", "fin": "2027-02-06", "notions": [], "source": "proposition"},
]


def _pdj(prog: dict[str, Any], jour: date) -> dict[str, Any]:
    p = P.periode_du_jour(prog, jour)
    assert p is not None
    return p


def _programme(base: Path, niveau: str = "CE2") -> None:
    p: dict[str, Any] = {
        "niveau": niveau,
        "annee_scolaire": "2026-2027",
        "zone": "C",
        "periodes": PERIODES,
        "matieres": [
            {
                "nom": "mathématiques",
                "domaines": [
                    {
                        "nom": "Nombres",
                        "notions": [
                            {"id": "ce2-ma-1", "libelle": "Les nombres jusqu'à 10 000", "source": "officiel"},
                            {"id": "ce2-ma-2", "libelle": "Les fractions", "source": "officiel"},
                        ],
                    }
                ],
            },
            {
                "nom": "français",
                "domaines": [
                    {
                        "nom": "Lire",
                        "notions": [{"id": "ce2-fr-1", "libelle": "Lire à voix haute", "source": "officiel"}],
                    }
                ],
            },
        ],
        "attendus": [{"matiere": "mathématiques", "libelle": "Calculer", "source": "officiel"}],
    }
    (base / niveau.lower()).mkdir(parents=True)
    (base / niveau.lower() / "programme.json").write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")


@pytest.fixture
def base(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    _programme(tmp_path)
    monkeypatch.setenv("JARVIS_ECOLE_DIR", str(tmp_path))
    monkeypatch.delenv("JARVIS_PROGRAMME_SCOLAIRE", raising=False)
    return tmp_path


def test_lecture_et_periode_en_cours(base: Path) -> None:
    assert P.dossier() == base
    v = P.vue("CE2", date(2026, 11, 17))
    assert v["periode"]["numero"] == 2 and "en_vacances" not in v["periode"]
    assert v["notions_de_la_periode"] == {"mathématiques": ["Les fractions"], "français": ["Lire à voix haute"]}
    assert "proposition" in v["repartition"] and v["attendus"] == ["mathématiques : Calculer"]
    assert "erreur" in P.vue("6e", date(2026, 11, 17))  # pas de programme pour ce niveau


def test_periode_selon_la_date() -> None:
    prog = {"periodes": PERIODES}
    assert _pdj(prog, date(2026, 9, 1))["numero"] == 1
    vac = _pdj(prog, date(2026, 10, 25))  # vacances de la Toussaint : la période qui suit
    assert vac["numero"] == 2 and vac["en_vacances"] is True
    assert _pdj(prog, date(2026, 8, 20))["en_vacances"] is False
    assert _pdj(prog, date(2027, 6, 1))["numero"] == 3
    assert P.periode_du_jour({"periodes": []}, date(2026, 9, 1)) is None  # garde


@pytest.mark.parametrize(
    ("classe", "niveau"),
    [("CE2", "CE2"), ("cm2", "CM2"), ("6ème", "6e"), ("Sixième", "6e"), ("6e", "6e"), ("CP", None), (None, None)],
)
def test_niveau_de_la_classe(classe: Any, niveau: str | None) -> None:
    assert P.niveau_de(classe) == niveau


def test_enfant_qui_parle_donne_son_niveau(base: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis_core.modules.famille.ecole import revisions

    fiche = {
        "classe": "CE2",
        "memories": [
            {"t": "2026-11-01", "fact": "a du mal avec les fractions"},
            {"t": "2026-11-02", "fact": "aime les chats"},
        ],
    }
    monkeypatch.setattr(P, "_cle_enfant", lambda: "enfant1")
    monkeypatch.setattr(P, "_fiche", lambda cle: fiche)
    monkeypatch.setattr(revisions, "a_revoir", lambda cle, sujet="": ["Combien font 3 quarts ?"])
    r = P.repondre({}, jour=date(2026, 11, 17))
    assert r["niveau"] == "CE2" and r["periode"]["numero"] == 2
    assert r["a_revoir"] == {
        "souvenirs": ["a du mal avec les fractions"],
        "questions_ratees": ["Combien font 3 quarts ?"],
    }
    monkeypatch.setattr(P, "_fiche", lambda cle: {})
    assert "erreur" in P.repondre({}, jour=date(2026, 11, 17))  # pas de classe connue, pas de niveau donné
    assert P.repondre({"niveau": "CE2"}, jour=date(2026, 11, 17))["niveau"] == "CE2"


def test_reglage_coupe_rien_ne_change(base: Path) -> None:
    assert P.actif() is False
    rendus = P.outils(SCHOOL_TOOLS)
    assert [id(t) for t in rendus] == [id(t) for t in SCHOOL_TOOLS]
    assert all("programme" not in t.input_schema["properties"] for t in rendus)
    assert all(P.DESCRIPTION_PROGRAMME not in t.description for t in rendus)


def test_reglage_allume_action_programme(base: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JARVIS_PROGRAMME_SCOLAIRE", "1")
    monkeypatch.setattr(P, "_cle_enfant", lambda: None)
    revision, quiz = P.outils(SCHOOL_TOOLS)
    avant = SCHOOL_TOOLS[0]
    assert quiz is SCHOOL_TOOLS[1] and revision.name == avant.name == "revision"
    assert revision.description == avant.description + P.DESCRIPTION_PROGRAMME
    assert set(revision.input_schema["properties"]) == {"subject", "part", "programme", "niveau", "action", "prenom", "notion", "theme", "etat"}
    assert set(avant.input_schema["properties"]) == {"subject", "part"}  # l'original n'est pas touché
    r = asyncio.run(revision.handler({"subject": "", "programme": True, "niveau": "CE2"}))
    assert not r.get("is_error") and json.loads(r["content"][0]["text"])["niveau"] == "CE2"


def test_fiches_des_personas_donnees_sans_consigne() -> None:
    from jarvis_core.modules.famille.personas import personas, personas_fiches

    dossier = CORE / "data/personas"
    for cle in ("prof", "eve", "mathematicien", "historien", "scientifique", "conteur", "friday"):
        fiche = json.loads((dossier / cle / "fiche.json").read_text(encoding="utf-8"))
        assert fiche["public"] == ["enfants"]
        assert [b["base"] for b in P.bases(fiche, "CM2")] == ["École CM2"]  # la classe vient du proche, pas du dépôt
        assert personas_fiches.valider(cle, fiche) is None
    fiches = personas_fiches.charger()
    assert all("public" not in f and "bases" not in f for f in fiches.values())
    bloc = personas.bloc_persona(personas_fiches.fusionner({"prof": {"name": "x", "style": "y"}})["prof"])
    assert "École" not in bloc and "CE2" not in bloc


def test_calendrier_zone_c_et_repartition_proposee() -> None:
    periodes = E._periodes("2026-2027")
    assert [(p["debut"], p["fin"]) for p in periodes] == [
        ("2026-09-01", "2026-10-17"),
        ("2026-11-02", "2026-12-19"),
        ("2027-01-04", "2027-02-06"),
        ("2027-02-22", "2027-04-03"),
        ("2027-04-19", "2027-07-03"),
    ]
    assert all(p["source_dates"] == "officiel" for p in periodes)
    assert all(p["source_dates"] == "proposition" for p in E._periodes("2027-2028"))
    domaines = {"maths": {"A": [{"id": f"a{i}"} for i in range(10)], "B": [{"id": "b0"}, {"id": "b1"}]}}
    E._repartir(domaines, periodes)
    assert all(p["source"] == "proposition" for p in periodes)
    assert [p["notions"][:2] for p in periodes][0] == ["a0", "a1"]
    assert sorted(i for p in periodes for i in p["notions"]) == sorted([f"a{i}" for i in range(10)] + ["b0", "b1"])
    assert _pdj({"periodes": periodes}, date(2026, 11, 17))["numero"] == 2


def test_motif_plie_et_notions_declarees() -> None:
    assert E.plier("L’État  de\nla Matière") == "l'etat de la matiere"
    assert {n[0] for n in N.NOTIONS} == {"CE2", "CM2", "6e"}
    assert all(n[4] in N.DOCS for n in N.NOTIONS) and all(a[3] in N.DOCS for a in N.ATTENDUS)
