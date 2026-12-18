"""Changer de persona change la voix et la langue envoyées avec chaque phrase ; off, « reviens Jarvis » les rendent."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from jarvis_core.boucle.pipecat import prise  # noqa: E402
from jarvis_core.connexions.elevenlabs import client  # noqa: E402
from jarvis_core.desktop import fastpath  # noqa: E402
from jarvis_core.modules.famille.personas import persona_tools  # noqa: E402
from jarvis_core.modules.famille.personas import personas as P  # noqa: E402
from jarvis_core.socle.langue import lang  # noqa: E402
from jarvis_core.socle.util import ui_hook  # noqa: E402


@pytest.fixture(autouse=True)
def _isole(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(lang, "FILE", tmp_path / "langue.json")
    monkeypatch.setattr(P, "_SESSION_FILE", tmp_path / "session.json")
    monkeypatch.setattr(P, "_PERSONAS", tmp_path / "personas.json")
    monkeypatch.setattr(P, "_state", {"persona": None, "persona_t": 0.0, "speaker": None, "speaker_t": 0.0})
    monkeypatch.setattr(client, "_voice_en", lambda: "VOIXANGLAISE")
    monkeypatch.setattr(ui_hook, "show", lambda *a, **k: None)
    monkeypatch.setattr(ui_hook, "warm_translations", None)


def _persona(**a: Any) -> dict[str, str]:
    asyncio.run(persona_tools.persona.handler(a))
    return prise.timbre_actuel()


def test_friday_eve_charles_puis_off() -> None:
    attendues = {k: P.personas(tous=True)[k]["voice_id"] for k in ("friday", "eve", "historien")}
    assert len(set(attendues.values())) == 3
    for nom, cle, langue in (("friday", "friday", "en"), ("eve", "eve", "fr"), ("historien", "historien", "fr")):
        t = _persona(action="switch", name=nom)
        assert t == {"qui": cle, "voix": attendues[cle], "langue": langue}
    assert _persona(action="off") == {"qui": "jarvis", "voix": "", "langue": "fr"}


def test_reviens_jarvis_quitte_friday_et_appelle_friday_quitte_eve() -> None:
    _persona(action="switch", name="friday")
    asyncio.run(fastpath.try_fast("reviens Jarvis"))
    assert prise.timbre_actuel() == {"qui": "jarvis", "voix": "", "langue": "fr"}
    _persona(action="switch", name="eve")
    asyncio.run(fastpath.try_fast("appelle Friday"))
    assert prise.timbre_actuel() == {"qui": "jarvis", "voix": "VOIXANGLAISE", "langue": "en"}


def test_la_voix_part_avec_chaque_phrase_meme_si_le_persona_change_en_route() -> None:
    envoyes: list[dict[str, Any]] = []

    async def cerveau(_texte: str, dire: prise.Dire) -> None:
        await dire("Je vous passe Ève.")
        P.set_persona("eve")
        await dire("Coucou !")

    async def jouer() -> None:
        p = prise.PriseVoix(cerveau, interrompre=None)

        async def envoyer(paquet: dict[str, Any]) -> bool:
            envoyes.append(paquet)
            return True

        p.envoyer = envoyer  # type: ignore[method-assign]
        await p._mener("passe-moi Ève", 1)

    asyncio.run(jouer())
    assert [x["timbre"]["qui"] for x in envoyes if x["type"] == "mot"] == ["jarvis", "eve"]
