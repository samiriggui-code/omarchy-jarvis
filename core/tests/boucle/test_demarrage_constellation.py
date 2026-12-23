"""À la fin du démarrage, la constellation s'ouvre même s'il vient de parler, jamais par-dessus une demande (22/12)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from jarvis_core.desktop import cycle
from jarvis_core.socle.util import ui_hook


@pytest.mark.parametrize(("occupe", "voix", "attendu"), [
    ([False], "idle", True),
    ([True, True, True, False], "listening", True),       # il vient de dire « opérationnel » et écoute encore
    ([True] * 100, "listening", False),
    ([True] * 100, "thinking", False),                     # quelqu'un vient de lui demander quelque chose
])
def test_constellation_du_demarrage(monkeypatch: pytest.MonkeyPatch, occupe: list[bool], voix: str, attendu: bool) -> None:
    vus: list[str] = []
    monkeypatch.setattr(ui_hook, "show", lambda kind, **_k: not vus.append(kind))  # type: ignore[func-returns-value]

    async def vite(_s: float) -> None:
        return None

    monkeypatch.setattr(cycle.asyncio, "sleep", vite)
    suite = iter(occupe)
    agent = SimpleNamespace(_busy=lambda: next(suite), _thinking=lambda: False, _voix_pipecat=SimpleNamespace(etat_voix=voix))
    assert asyncio.run(cycle._ouvrir_constellation(agent)) is attendu
    assert vus == (["constellation"] if attendu else [])
