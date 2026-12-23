"""La lecture des notifications Facebook et LinkedIn (outil actus) : le module s'importe avec sa dépendance, le profil
est celui de la connexion, et les refus sont clairs. Aucun navigateur lancé, aucun site visité."""

from __future__ import annotations

import asyncio
import importlib
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

CORE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(CORE))

from jarvis_core.modules.bureau.mains import browser_tools  # noqa: E402
from jarvis_core.modules.monde.monde import actus_tools as A  # noqa: E402


class _Pilote:
    """Un Playwright simulé : note les options de lancement, puis échoue avec l'erreur voulue."""

    def __init__(self, erreur: Exception) -> None:
        self.options: dict[str, Any] = {}
        self.erreur, self.profil = erreur, ""
        self.chromium = SimpleNamespace(launch_persistent_context=self._lancer)

    async def start(self) -> _Pilote:
        return self

    async def stop(self) -> None:
        return None

    async def _lancer(self, profil: str, **options: Any) -> None:
        self.profil, self.options = profil, options
        raise self.erreur


@pytest.fixture(autouse=True)
def _libre(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JARVIS_ACTUS_RESEAUX", "1")
    monkeypatch.setitem(browser_tools._state, "ctx", None)
    monkeypatch.setattr(A.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 1))


def _piloter(monkeypatch: pytest.MonkeyPatch, erreur: Exception) -> _Pilote:
    pilote = _Pilote(erreur)
    monkeypatch.setitem(sys.modules, "playwright.async_api", SimpleNamespace(async_playwright=lambda: pilote))
    return pilote


def test_le_module_de_lecture_s_importe_avec_sa_dependance() -> None:
    assert callable(importlib.import_module("playwright.async_api").async_playwright)
    assert "\nplaywright" in (CORE / "requirements.txt").read_text(encoding="utf-8")


def test_meme_profil_et_meme_coffre_que_la_connexion(monkeypatch: pytest.MonkeyPatch) -> None:
    pilote = _piloter(monkeypatch, RuntimeError("stop"))
    asyncio.run(A._reseaux())
    assert pilote.profil == str(browser_tools.PROFILE)
    assert A.COFFRE_PLAYWRIGHT in pilote.options["ignore_default_args"]
    assert A.COFFRE_SYSTEME in pilote.options["args"]


def test_fenetre_de_connexion_encore_ouverte(monkeypatch: pytest.MonkeyPatch) -> None:
    _piloter(monkeypatch, RuntimeError("Failed to create a ProcessSingleton for your profile directory"))
    verrou = asyncio.run(A._reseaux())
    monkeypatch.setattr(A.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0))
    ouverte = asyncio.run(A._reseaux())
    assert verrou == ouverte == {n: {"statut": A.FENETRE_OUVERTE} for n in A.RESEAUX}


def test_module_manquant_dit_en_clair(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "playwright", None)
    monkeypatch.delitem(sys.modules, "playwright.async_api", raising=False)
    assert "playwright" in asyncio.run(A._reseaux())["LinkedIn"]["statut"]
