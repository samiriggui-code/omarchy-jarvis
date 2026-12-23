"""Le rappel des souvenirs hors du prompt système (`memoire/rappel.py`) :

- coupé par défaut (cerveau.rappel_memoire) : la demande et la tâche d'un expert passent telles quelles ;
- allumé : un bloc `<souvenirs>` est joint APRÈS la demande ; chaque expert ne voit que sa portée (personne + expert) ;
- le crochet PreToolUse laisse la garde décider d'abord : un refus reste un refus, rien n'est joint ; seul l'outil
  `Agent` (la délégation) reçoit les souvenirs ;
- une mémoire en panne ne casse pas le tour.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest

CORE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(CORE))

from jarvis_core.memoire import aiguillage, rappel  # noqa: E402
from jarvis_core.memoire.aiguillage import Memoire  # noqa: E402
from jarvis_core.memoire.modele import PERSONNE, PROJET, Portee, Souvenir  # noqa: E402
from jarvis_core.modules.famille.personas import carnets  # noqa: E402
from jarvis_core.socle.config import config  # noqa: E402


class _Carnets:
    nom = "carnets"
    niveaux = frozenset({PERSONNE, PROJET})
    ecrit = False
    oublie = False

    def __init__(self, souvenirs: list[Souvenir]) -> None:
        self.souvenirs = souvenirs

    def rappeler(self, portee: Portee, limite: int) -> list[Souvenir]:
        return [s for s in self.souvenirs if portee.contient(s.portee)][:limite]

    def chercher(self, texte: str, portee: Portee, limite: int) -> list[Souvenir]:
        return [s for s in self.rappeler(portee, 100) if any(m in s.texte for m in texte.split())][:limite]

    def retenir(self, *a: Any) -> Souvenir:
        raise NotImplementedError

    def oublier(self, ident: str) -> bool:
        raise NotImplementedError


# Les carnets du propriétaire sont rangés sous « proprietaire » (personas.proche_du_carnet), pas sous son prénom.
COACH = Portee.personne(carnets.PROPRIETAIRE, expert="coach")
CHEF = Portee.personne(carnets.PROPRIETAIRE, expert="chef")
SOUVENIRS = [
    Souvenir("c:1", "séance de gainage terminée", COACH, date="2026-11-10T08:00"),
    Souvenir("c:2", "recette de risotto aimée", CHEF, date="2026-11-11T19:00"),
    Souvenir("p:1", "décision : garder Next.js", Portee(PROJET, "ichivol"), date="2026-11-12"),
]


@pytest.fixture
def memoire(monkeypatch: pytest.MonkeyPatch) -> _Carnets:
    a = _Carnets(SOUVENIRS)
    monkeypatch.setattr(aiguillage, "_defaut", [Memoire([a])])
    monkeypatch.setattr(rappel, "personne_active", lambda: "samir")
    monkeypatch.setattr(rappel, "proprietaire", lambda: "samir", raising=False)
    return a


@pytest.fixture
def allume(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(rappel.REGLAGE, "1")


def test_reglage_declare_et_coupe_par_defaut(monkeypatch: pytest.MonkeyPatch, memoire: _Carnets) -> None:
    monkeypatch.delenv(rappel.REGLAGE, raising=False)
    r = config.reglage(rappel.REGLAGE)
    assert r is not None and r.defaut is False
    assert not rappel.actif()
    assert rappel.pour_tour("Next.js ?") == "Next.js ?"
    assert rappel.pour_expert("coach", "gainage ?") == "gainage ?"


def test_chaque_expert_a_sa_portee(memoire: _Carnets, allume: None) -> None:
    t = rappel.pour_expert("coach", "et le gainage ?")
    assert t.startswith("et le gainage ?\n\n<souvenirs>") and t.endswith("</souvenirs>")
    assert "[2026-11-10] séance de gainage terminée" in t and "risotto" not in t
    assert "risotto" in rappel.pour_expert("chef", "que cuisiner ?")
    assert rappel.pour_expert("inconnu", "gainage") == "gainage"


def test_jarvis_cherche_dans_tout_le_foyer(memoire: _Carnets, allume: None) -> None:
    t = rappel.pour_tour("on garde Next.js ?")
    assert t.startswith("on garde Next.js ?\n\n") and "décision : garder Next.js" in t and rappel.ENTETE in t
    assert rappel.pour_tour("rien à voir") == "rien à voir"


def test_pas_de_fuite_du_foyer(memoire: _Carnets, allume: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """19/12 (C2) : avant, toute voix recevait les souvenirs de TOUT le foyer (décisions, autres proches)."""
    lina = Portee.personne("lina")
    memoire.souvenirs = [*SOUVENIRS, Souvenir("i:1", "Next.js pour l'exposé de Lina", lina)]
    monkeypatch.setattr(rappel, "personne_active", lambda: "lina")  # un enfant reconnu
    t = rappel.pour_tour("Next.js ?")
    assert "exposé" in t and "garder Next.js" not in t  # ses souvenirs, pas les décisions des parents
    monkeypatch.setattr(rappel, "personne_active", lambda: "")  # une voix inconnue
    assert rappel.pour_tour("Next.js ?") == "Next.js ?"
    assert rappel.pour_expert("coach", "gainage ?") == "gainage ?"  # pas les carnets de tous les proches


def test_memoire_en_panne(monkeypatch: pytest.MonkeyPatch, allume: None) -> None:
    def panne(*a: Any) -> list[Souvenir]:
        raise RuntimeError("index cassé")

    monkeypatch.setattr(rappel, "souvenirs", panne)
    assert rappel.pour_tour("x") == "x"


def _appel(crochet: Any, outil: str, args: dict[str, Any]) -> dict[str, Any]:
    return asyncio.run(crochet({"tool_name": outil, "tool_input": args}, "id", None))


def test_crochet_apres_la_garde(memoire: _Carnets, allume: None) -> None:
    async def garde_ok(*a: Any) -> dict[str, Any]:
        return {}

    refus = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny"}}

    async def garde_refuse(*a: Any) -> dict[str, Any]:
        return refus

    tache = {"subagent_type": "coach", "prompt": "le gainage de samir", "description": "x"}
    r = _appel(rappel.envelopper(garde_ok), "Agent", tache)["hookSpecificOutput"]
    assert r["updatedInput"]["description"] == "x" and "séance de gainage" in r["updatedInput"]["prompt"]
    assert _appel(rappel.envelopper(garde_refuse), "Agent", tache) == refus
    assert _appel(rappel.envelopper(garde_ok), "mcp__jarvis__lire", {"prompt": "gainage"}) == {}


def test_crochet_coupe(memoire: _Carnets, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(rappel.REGLAGE, raising=False)

    async def garde_ok(*a: Any) -> dict[str, Any]:
        return {}

    assert _appel(rappel.envelopper(garde_ok), "Agent", {"subagent_type": "coach", "prompt": "gainage"}) == {}
