"""Le garde-fou anti-boucle (brique B1 du moteur) : `socle/securite/boucles.py`, branché dans `garde.crochet`.

- coupé par défaut : la garde se comporte comme avant, quel que soit le nombre d'appels ;
- allumé : la rafale (même appel à la suite), le cycle (2 ou 3 appels qui reviennent), le plafond par outil ;
- une nouvelle demande repart de zéro ; une mission de fond garde sa propre suite ;
- un appel déjà refusé par la garde n'entre pas dans la suite ;
- le fichier de seuils livré se lit, et un fichier faux rend les seuils du code sans couper la garde.
Tout passe par le vrai crochet PreToolUse (`garde.crochet`) ; les seuils sont lus dans `boucles`, jamais recopiés.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from jarvis_core.socle.securite import boucles as B
from jarvis_core.socle.securite import critique, garde, owner_gate
from jarvis_core.socle.util import _proc

G = garde
LIT = "WebSearch"  # un outil intégré : la garde le laisse toujours passer, seule la boucle peut le refuser
AUTRE = "WebFetch"
assert {LIT, AUTRE} <= G.INTEGRES


@pytest.fixture(autouse=True)
def _propre(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr(_proc, "_child", lambda: False)
    monkeypatch.delenv("JARVIS_ANTI_BOUCLE", raising=False)
    critique.reset()
    owner_gate.reset()
    G.reset()
    yield
    critique.reset()
    owner_gate.reset()
    G.reset()


@pytest.fixture
def allume(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JARVIS_ANTI_BOUCLE", "1")


def appel(crochet: Any, outil: str, args: dict[str, Any] | None = None, agent: str = "") -> str:
    """La raison du refus rendue par le crochet, « » si l'appel passe."""
    entree: dict[str, Any] = {"tool_name": outil, "tool_input": args or {}}
    if agent:
        entree["agent_type"] = agent
    r = asyncio.run(crochet(entree, None, None))
    if not r:
        return ""
    assert r["hookSpecificOutput"]["permissionDecision"] == "deny"
    return str(r["hookSpecificOutput"]["permissionDecisionReason"])


# ── Coupé par défaut ──────────────────────────────────────────────────────────────────────────────────────────────────
def test_coupe_par_defaut_rien_ne_change() -> None:
    assert not B.actif()
    c = G.crochet()
    for _ in range(B.SEUILS.par_outil_max + 10):
        assert appel(c, LIT, {"query": "pareil"}) == ""


# ── La rafale ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_rafale_refusee_au_dela_du_seuil(allume: None) -> None:
    c = G.crochet()
    n = B.SEUILS.pour(LIT).rafale_max
    for _ in range(n):
        assert appel(c, LIT, {"query": "pareil"}) == ""
    assert appel(c, LIT, {"query": "pareil"}) == B.TEXTE_RAFALE.format(outil=LIT, n=n)
    assert appel(c, LIT, {"query": "pareil"}), "le refus tient tant que rien d'autre n'est fait"
    assert appel(c, LIT, {"query": "autre chose"}) == "", "d'autres paramètres : ce n'est plus le même appel"


def test_rafale_coupee_par_un_autre_appel(allume: None) -> None:
    """Regarder, agir, regarder de nouveau : le même appel revient, mais jamais d'affilée. Rien n'est refusé."""
    c = G.crochet()
    for i in range(B.SEUILS.pour(LIT).rafale_max * 2):
        assert appel(c, LIT, {"query": "pareil"}) == ""
        assert appel(c, AUTRE, {"url": f"https://exemple.test/{i}"}) == ""


def test_ordre_des_parametres_indifferent(allume: None) -> None:
    assert B.empreinte(LIT, {"a": 1, "b": 2}) == B.empreinte(LIT, {"b": 2, "a": 1})
    assert B.empreinte(LIT, {"a": 1}) != B.empreinte(AUTRE, {"a": 1})


def test_exception_du_fichier(allume: None) -> None:
    """Un outil dont l'effet se cumule a sa propre rafale, lue dans boucles.toml."""
    assert B.SEUILS.exceptions, "le fichier livré porte au moins une exception"
    nom = next(iter(B.SEUILS.exceptions))
    propre = B.SEUILS.pour(f"mcp__ailleurs__{nom}")
    assert propre.rafale_max > B.SEUILS.rafale_max
    suite = [(nom, "x")] * B.SEUILS.rafale_max
    assert B.juger(suite, (nom, "x")) == "", "au-delà du seuil commun, encore permis pour lui"
    assert B.juger([(nom, "x")] * propre.rafale_max, (nom, "x"))


# ── Le cycle ──────────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("periode", B.PERIODES)
def test_cycle_refuse(allume: None, periode: int) -> None:
    c = G.crochet()
    motif = [(LIT, {"query": f"q{i}"}) for i in range(periode)]
    for _ in range(B.SEUILS.cycles_max):
        for outil, args in motif:
            assert appel(c, outil, args) == ""
    assert appel(c, *motif[0]) == B.TEXTE_CYCLE.format(outils=LIT)


def test_alternance_avec_parametres_qui_changent(allume: None) -> None:
    """Chercher puis lire, dix fois, pour dix sujets : les noms alternent, les appels diffèrent. Ce n'est pas un cycle."""
    c = G.crochet()
    for i in range(B.SEUILS.cycles_max * 3):
        assert appel(c, LIT, {"query": f"sujet {i}"}) == ""
        assert appel(c, AUTRE, {"url": f"https://exemple.test/{i}"}) == ""


# ── Le plafond par outil ──────────────────────────────────────────────────────────────────────────────────────────────
def test_plafond_par_outil(allume: None) -> None:
    c = G.crochet()
    n = B.SEUILS.pour(LIT).par_outil_max
    for i in range(n):
        assert appel(c, LIT, {"query": f"q{i}"}) == ""
    assert appel(c, LIT, {"query": "une de plus"}) == B.TEXTE_PLAFOND.format(outil=LIT, n=n)
    assert appel(c, AUTRE, {"url": "https://exemple.test"}) == "", "les autres outils ne sont pas touchés"


# ── La demande, la mission, les experts ───────────────────────────────────────────────────────────────────────────────
def test_nouvelle_demande_repart_de_zero(allume: None) -> None:
    c = G.crochet()
    for _ in range(B.SEUILS.pour(LIT).rafale_max):
        appel(c, LIT, {"query": "pareil"})
    assert appel(c, LIT, {"query": "pareil"})
    G.fixer_origine(G.VOIX, "voix")  # ce que fait l'entrée de chaque tour
    assert appel(c, LIT, {"query": "pareil"}) == ""


def test_mission_garde_sa_propre_suite(allume: None) -> None:
    """Une mission de fond (origine fixée) : sa suite n'est ni celle du tour, ni vidée par une demande de l'utilisateur."""
    mission, tour = G.crochet(G.PLANIFIE), G.crochet()
    n = B.SEUILS.pour(LIT).rafale_max
    for _ in range(n):
        assert appel(mission, LIT, {"query": "pareil"}) == ""
    assert appel(tour, LIT, {"query": "pareil"}) == "", "le tour n'a rien fait : il ne paie pas pour la mission"
    G.fixer_origine(G.VOIX, "voix")
    assert appel(mission, LIT, {"query": "pareil"}), "la mission est toujours en rafale"


def test_chaque_agent_a_sa_suite(allume: None) -> None:
    s = B.Suivi()
    n = B.SEUILS.pour(LIT).rafale_max
    for _ in range(n):
        assert s.noter(LIT, {}, "") == ""
    assert s.noter(LIT, {}, "veille") == "", "l'expert commence sa propre suite"
    assert s.noter(LIT, {}, "")


def test_appel_refuse_par_la_garde_ne_compte_pas(allume: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """Un enfant demande la mémoire des parents : refus de la garde, avec SON texte, autant de fois qu'il le demande."""
    monkeypatch.setattr(_proc, "_child", lambda: True)
    c = G.crochet()
    for _ in range(B.SEUILS.rafale_max + 3):
        assert appel(c, G.PALAIS) == G.TEXTE_PALAIS
    assert not B.TOUR._suites, "rien n'est entré dans la suite"


# ── Les seuils en données ─────────────────────────────────────────────────────────────────────────────────────────────
def test_fichier_livre_lisible() -> None:
    s = B.charger_seuils()
    assert s == B.SEUILS
    # Mesuré sur le fil réel (voir boucles.toml) : une rafale voulue de 3, un outil appelé 11 fois dans un tour.
    assert s.rafale_max > 3 and s.par_outil_max > 11 and s.cycles_max >= 2
    assert s.fenetre > s.par_outil_max, "sinon le plafond ne serait jamais atteint dans une mission"


@pytest.mark.parametrize(
    "contenu",
    [
        "[seuils]\nrafale_max = 0\n",
        "[seuils]\ninconnu = 3\n",
        "[seuils]\nrafale_max = true\n",
        "[[exception]]\nrafale_max = 9\n",
        "ceci n'est pas du toml",
    ],
)
def test_fichier_faux(tmp_path: Path, contenu: str) -> None:
    f = tmp_path / "boucles.toml"
    f.write_text(contenu, encoding="utf-8")
    with pytest.raises(ValueError):
        B.charger_seuils(f)
    assert B.seuils_ou_defauts(f) == B.Seuils(), "la garde ne se coupe pas : les seuils du code s'appliquent"
    assert B.seuils_ou_defauts(tmp_path / "absent.toml") == B.Seuils()


def test_reglage_declare() -> None:
    from jarvis_core.socle.config import config as C

    r = C.reglage("securite.anti_boucle")
    assert r is not None and r.env == "JARVIS_ANTI_BOUCLE" and r.defaut is False
