"""Un seul planificateur (19/12) : une routine créée à la voix est rangée comme une automatisation quand le
planificateur des automatisations tourne ; coupé, l'ancien chemin systemd reste."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from jarvis_core.automatisation import modele as Mo
from jarvis_core.automatisation import planificateur as P
from jarvis_core.brain import evenements
from jarvis_core.brain import routines as R
from jarvis_core.modules.communication.agenda import routines_tools as RT
from jarvis_core.socle.securite import owner_gate


@pytest.fixture(autouse=True)
def _propre(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("JARVIS_AUTOMATISATIONS_DIR", str(tmp_path / "automatisations"))
    monkeypatch.setenv("JARVIS_ROUTINES_DIR", str(tmp_path / "routines"))
    monkeypatch.setenv("JARVIS_ROUTINES_UNITES", str(tmp_path / "unites"))   # sinon ses minuteries vont dans le vrai systemd
    monkeypatch.setattr(evenements, "JOURNAL", tmp_path / "evenements.jsonl")
    monkeypatch.setattr(RT, "_child", lambda: False)
    monkeypatch.setattr(P, "recharger", lambda: [])
    systemd: list[tuple[str, ...]] = []

    async def lanceur(*argv: str) -> tuple[int, str]:
        systemd.append(argv)
        return 0, "Next elapse: Mon 2026-12-21 08:00:00 CET"

    monkeypatch.setattr(R, "lancer_cmd", lanceur)
    owner_gate.reset()
    yield systemd
    owner_gate.reset()


def _appel(**a: Any) -> str:
    r: dict[str, Any] = asyncio.run(RT.routines.handler(a))  # type: ignore[arg-type]
    return "\n".join(c["text"] for c in r["content"])


def _creer_avec_accord(texte: str, horaire: str) -> str:
    premiere = _appel(action="creer", texte=texte, horaire=horaire)
    assert "Compris" in premiere  # relu, en attente de son oui
    owner_gate.heard("oui")
    return _appel(action="creer", texte=texte, horaire=horaire)


def test_rangee_comme_automatisation(monkeypatch: pytest.MonkeyPatch, _propre: list[tuple[str, ...]]) -> None:
    monkeypatch.setenv(P.REGLAGE, "1")
    sortie = _creer_avec_accord("fais-moi le point sur mes PR", "tous les lundis à 8 h")
    assert "routine créée" in sortie
    autos = Mo.charger()
    assert len(autos) == 1
    a = next(iter(autos.values()))
    assert a.declencheur == "cron:0 8 * * mon"
    assert a.action.type == Mo.PHRASE and a.action.texte == "fais-moi le point sur mes PR"
    assert a.destination == Mo.VOIX
    assert R.charger() == {}
    assert not any("enable" in c for c in _propre)  # aucun minuteur systemd armé


def test_listee_mise_en_pause_et_supprimee(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(P.REGLAGE, "1")
    _creer_avec_accord("dis-moi ce qui s'est passé", "chaque soir à 22 h")
    aid = next(iter(Mo.charger()))
    assert aid in _appel(action="lister")
    assert "en pause" in _appel(action="pause", routine=aid)
    assert Mo.charger()[aid].actif is False
    assert "reprise" in _appel(action="reprendre", routine="ce qui s'est passé")
    assert Mo.charger()[aid].actif is True
    refus = _appel(action="supprimer", routine=aid)
    assert aid in Mo.charger() and "supprimée" not in refus  # son accord d'abord
    owner_gate.heard("oui, supprime-la")
    assert "supprimée" in _appel(action="supprimer", routine=aid)
    assert aid not in Mo.charger()


def test_planificateur_coupe_chemin_systemd(monkeypatch: pytest.MonkeyPatch, _propre: list[tuple[str, ...]]) -> None:
    monkeypatch.delenv(P.REGLAGE, raising=False)
    sortie = _creer_avec_accord("fais-moi le point sur mes PR", "tous les lundis à 8 h")
    assert "routine créée" in sortie
    assert Mo.charger() == {}
    assert len(R.charger()) == 1
    assert any("enable" in c for c in _propre)
