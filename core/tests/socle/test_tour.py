"""L'identifiant du tour (brique B17 du moteur) : `socle/util/tour.py`, tiré par `garde.fixer_origine`.

- chaque entrée d'un tour par la chaîne des canaux tire un nouvel identifiant et note d'où il vient ;
- coupé par défaut (`memoire.traces`) : les trois journaux écrivent exactement les lignes d'avant ;
- allumé : le fil, la consommation et la latence portent le même identifiant, et le fil dit qu'un outil a échoué.
Les journaux sont écrits par leurs vraies fonctions, dans un dossier jetable.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from jarvis_core import canaux
from jarvis_core.brain import fil
from jarvis_core.socle.securite import garde
from jarvis_core.socle.util import tour


@pytest.fixture(autouse=True)
def _propre(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    monkeypatch.delenv("JARVIS_TRACES", raising=False)
    monkeypatch.setenv("JARVIS_FIL", "1")
    monkeypatch.setattr(fil, "ROOT", tmp_path / "fil")
    tour.reset()
    yield
    fil.vider()
    garde.reset()
    tour.reset()


@pytest.fixture
def allume(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JARVIS_TRACES", "1")


def lignes(chemin: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in chemin.read_text(encoding="utf-8").splitlines()]


def lignes_du_fil() -> list[dict[str, Any]]:
    fil.vider()
    return [x for f in sorted(fil.ROOT.glob("*.jsonl")) for x in lignes(f)]


def test_chaque_tour_a_son_identifiant() -> None:
    assert tour.courant() == ""
    canaux.entrer(canaux.adaptateurs.voix("bonjour"))
    premier = tour.courant()
    assert re.fullmatch(r"\d{6}-\d{6}-[0-9a-f]{4}", premier)
    canaux.entrer(canaux.adaptateurs.clavier("encore"))
    assert tour.courant() not in ("", premier)


def test_coupe_par_defaut_rien_n_est_ajoute() -> None:
    canaux.entrer(canaux.adaptateurs.voix("bonjour"))
    assert not tour.actif() and tour.etiquette() == {}


def test_allume_l_etiquette_dit_le_tour_et_d_ou_il_vient(allume: None) -> None:
    canaux.entrer(canaux.adaptateurs.voix("bonjour"))
    assert tour.etiquette() == {"tour": tour.courant(), "provenance": garde.VOIX}
    canaux.entrer(canaux.adaptateurs.clavier("bonjour"))
    assert tour.etiquette()["provenance"] == garde.LOCAL


def test_avant_le_premier_tour_rien(allume: None) -> None:
    assert tour.etiquette() == {}


# ── Les trois journaux ────────────────────────────────────────────────────────────────────────────────────────────────
OUTILS = [{"nom": "mcp__essai__lire", "entree": "{}", "resultat": "introuvable", "erreur": True}]


def test_fil_coupe_la_ligne_d_avant() -> None:
    canaux.entrer(canaux.adaptateurs.voix("quelle heure est-il"))
    fil.noter_tour("quelle heure est-il", "Il est midi.", OUTILS, qui="Essai")
    [ligne] = lignes_du_fil()
    assert set(ligne) == {"ts", "heure", "session", "qui", "origine", "demande", "reponse", "outils"}
    assert set(ligne["outils"][0]) == {"nom", "entree", "resultat"}


def test_fil_allume_porte_le_tour_et_l_erreur(allume: None) -> None:
    canaux.entrer(canaux.adaptateurs.voix("quelle heure est-il"))
    attendu = tour.courant()
    fil.noter_tour("quelle heure est-il", "Il est midi.", [*OUTILS, {"nom": "autre", "resultat": "ok"}], qui="Essai")
    canaux.entrer(canaux.adaptateurs.voix("le tour suivant a commencé avant l'écriture"))
    [ligne] = lignes_du_fil()
    assert ligne["tour"] == attendu, "l'identifiant est lu à l'appel, pas à l'écriture en fond"
    assert ligne["provenance"] == garde.VOIX
    assert ligne["outils"][0]["erreur"] is True and "erreur" not in ligne["outils"][1]


def _resultat() -> Any:
    return SimpleNamespace(
        usage={"input_tokens": 3, "output_tokens": 5}, duration_ms=1200, num_turns=2, total_cost_usd=0.01
    )


def test_consommation(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from jarvis_core.socle.moteur import agent_sdk

    journal = tmp_path / "usage.jsonl"
    monkeypatch.setattr(agent_sdk, "USAGE_LOG", journal)
    canaux.entrer(canaux.adaptateurs.voix("bonjour"))
    agent_sdk._log_usage("modele-d-essai", _resultat(), "api", tour.etiquette())
    monkeypatch.setenv("JARVIS_TRACES", "1")
    agent_sdk._log_usage("modele-d-essai", _resultat(), "api", tour.etiquette())
    agent_sdk._log_usage("modele-d-essai", _resultat())  # les autres appelants (missions, studio) : rien de plus
    coupe, allume, autre = lignes(journal)
    assert set(allume) - set(coupe) == {"tour", "provenance"} and allume["tour"] == tour.courant()
    assert set(autre) == set(coupe) and "tour" not in coupe


def test_latence(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from jarvis_core.desktop import agent

    journal = tmp_path / "latence.jsonl"
    monkeypatch.setattr(agent, "LATENCE", journal)
    canaux.entrer(canaux.adaptateurs.voix("bonjour"))
    agent._noter_latence({"origine": "voix", "voix": 1.5, **agent._tour_etiquette()})
    monkeypatch.setenv("JARVIS_TRACES", "1")
    agent._noter_latence({"origine": "voix", "voix": 1.5, **agent._tour_etiquette()})
    coupe, allume = lignes(journal)
    assert "tour" not in coupe and allume["tour"] == tour.courant()


def test_reglage_declare() -> None:
    from jarvis_core.socle.config import config as C

    r = C.reglage("memoire.traces")
    assert r is not None and r.env == "JARVIS_TRACES" and r.defaut is False
