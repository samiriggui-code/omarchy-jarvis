"""Le pliage d'accents de `socle/util/texte.py` : une fonction par variante réellement employée."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from jarvis_core.socle.util import texte


@pytest.mark.parametrize(
    ("entree", "attendu"),
    [("Séjour Éclairé", "sejour eclaire"), ("lumières du salon", "lumieres du salon"), ("ﬁlm", "film"), ("", "")],
)
def test_plier(entree: str, attendu: str) -> None:
    assert texte.plier(entree) == attendu


def test_plier_garde_ce_qui_n_est_pas_latin() -> None:
    assert texte.plier("Œuvre ß Ω") == "œuvre ß ω"


def test_plier_nfd() -> None:
    assert texte.plier_nfd("Séries Télé") == "series tele"
    assert texte.plier_nfd("ﬁlm") == "ﬁlm"  # NFD ne décompose pas la ligature : c'est ce qui le distingue de plier


def test_plier_ascii() -> None:
    assert texte.plier_ascii("Dépôt Œuvre – ok") == "depot uvre  ok"


def test_ascii_puis_minuscules() -> None:
    assert texte.ascii_puis_minuscules("Je Confirme le Déploiement") == "je confirme le deploiement"


def test_ordre_minuscules_ascii_compte() -> None:
    """« ᴬ » (A en exposant), « ℂ » : `lower()` ne les touche pas, NFKD en fait une majuscule ASCII ensuite."""
    assert texte.plier_ascii("ᴬℂ") == "AC"
    assert texte.ascii_puis_minuscules("ᴬℂ") == "ac"


def test_cle_alnum() -> None:
    assert texte.cle_alnum("Salle à manger (RDC) n°2") == "salleamangerrdcn2"  # « ° » n'est ni une lettre ni un chiffre
    assert texte.cle_alnum("") == ""
