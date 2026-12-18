"""La lecture typée des réglages de `socle/util/env.py` : absent, vide ou illisible donnent le défaut."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from jarvis_core.socle.util import env

NOM = "JARVIS_TEST_SOCLE_ENV"


@pytest.mark.parametrize(("valeur", "attendu"), [(None, 1.5), ("", 1.5), ("abc", 1.5), ("0", 0.0), ("2.25", 2.25)])
def test_lire_float(monkeypatch: pytest.MonkeyPatch, valeur: str | None, attendu: float) -> None:
    if valeur is None:
        monkeypatch.delenv(NOM, raising=False)
    else:
        monkeypatch.setenv(NOM, valeur)
    assert env.lire_float(NOM, 1.5) == attendu


@pytest.mark.parametrize(("valeur", "attendu"), [(None, 30), ("", 30), ("2.5", 30), ("x", 30), ("0", 0), ("12", 12)])
def test_lire_entier(monkeypatch: pytest.MonkeyPatch, valeur: str | None, attendu: int) -> None:
    if valeur is None:
        monkeypatch.delenv(NOM, raising=False)
    else:
        monkeypatch.setenv(NOM, valeur)
    r = env.lire_entier(NOM, 30)
    assert r == attendu
    assert type(r) is int


@pytest.mark.parametrize(
    ("valeur", "defaut", "attendu"),
    [
        (None, True, True),
        ("", False, False),
        ("oui", False, True),
        (" ON ", False, True),
        ("0", True, False),
        ("non", True, False),
        ("peut-être", True, True),
        ("peut-être", False, False),
    ],
)
def test_lire_bool(monkeypatch: pytest.MonkeyPatch, valeur: str | None, defaut: bool, attendu: bool) -> None:
    if valeur is None:
        monkeypatch.delenv(NOM, raising=False)
    else:
        monkeypatch.setenv(NOM, valeur)
    assert env.lire_bool(NOM, defaut) is attendu
