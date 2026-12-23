"""On reparle vite à Jarvis : la coupure de la phrase précédente peut annuler la nouvelle, qui doit alors repartir (13/12).

Avant : « Aucun de mes cerveaux ne répond pour le moment », alors que rien n'était en panne."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from typing import Any

import pytest
from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock

from jarvis_core.brain import fil, palace
from jarvis_core.socle.moteur import agent_sdk


def _resultat(erreur: bool) -> ResultMessage:
    return ResultMessage(subtype="error_during_execution" if erreur else "success", duration_ms=1, duration_api_ms=1, is_error=erreur,
                         num_turns=1, session_id="")


class FauxClient:
    def __init__(self, tours: list[list[object]]) -> None:
        self.tours, self.demandes = tours, 0

    async def query(self, _texte: str) -> None:
        self.demandes += 1

    async def set_model(self, _m: str) -> None: ...

    async def receive_response(self) -> AsyncIterator[Any]:
        for m in self.tours.pop(0):
            yield m


def _parler(monkeypatch: pytest.MonkeyPatch, tours: list[list[object]], coupe_il_y_a: float | None) -> tuple[str, str, int]:
    cerveau, client = agent_sdk.AgentBrain(), FauxClient(tours)

    async def ensure(_s: str) -> FauxClient:
        return client

    monkeypatch.setattr(cerveau, "_ensure", ensure)
    monkeypatch.setattr(agent_sdk, "_log_usage", lambda *a, **k: None)
    monkeypatch.setattr(palace, "record", lambda *a, **k: None)
    monkeypatch.setattr(fil, "noter_tour", lambda *a, **k: None)
    if coupe_il_y_a is not None:
        cerveau._interrompu_a = time.monotonic() - coupe_il_y_a
    dit = asyncio.run(cerveau.reply("L'utilisateur dit : affiche le graphe", system="s"))
    return dit, cerveau.echec, client.demandes


BON = [AssistantMessage(content=[TextBlock(text="Voici le graphe.")], model="m"), _resultat(False)]


def test_la_demande_repart_apres_une_coupure_tardive(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _parler(monkeypatch, [[_resultat(True)], list(BON)], 0.5) == ("Voici le graphe.", "", 2)


def test_une_seule_fois(monkeypatch: pytest.MonkeyPatch) -> None:
    _dit, echec, demandes = _parler(monkeypatch, [[_resultat(True)], [_resultat(True)]], 0.5)
    assert (echec, demandes) == ("bloqué", 2)


def test_une_vraie_panne_reste_une_panne(monkeypatch: pytest.MonkeyPatch) -> None:
    _dit, echec, demandes = _parler(monkeypatch, [[_resultat(True)], list(BON)], None)
    assert (echec, demandes) == ("bloqué", 1)
