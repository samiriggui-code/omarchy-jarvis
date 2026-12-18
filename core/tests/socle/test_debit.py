"""La limite de débit par outil (brique B2 du moteur) : `socle/securite/debit.py`, appelée par `garde.limiter`.

- coupée par défaut : rien n'est compté, rien n'est refusé ;
- allumée : une rafale passe, l'appel suivant est refusé avec le temps à attendre, puis le seau se remplit ;
- la limite dépend du niveau de l'appel (lecture, action, accord, critique) ;
- un seau par provenance : ce qui est dit sur place ne paie pas pour une routine ou une autre IA ;
- un appel déjà refusé par la garde ne prend pas de jeton ;
- les limites livrées se lisent, et un fichier faux rend celles du code sans couper la garde.
L'horloge est simulée (aucune attente) ; les limites sont lues dans `debit`, jamais recopiées. L'accès MCP est vérifié
par un vrai serveur local dans `_smoke_mcp_acces`.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from jarvis_core.socle.registre import modules as M
from jarvis_core.socle.securite import critique, garde, owner_gate
from jarvis_core.socle.securite import debit as D
from jarvis_core.socle.util import _proc

G = garde
LIT = "WebSearch"  # un outil intégré : niveau lecture, la garde le laisse toujours passer
assert LIT in G.INTEGRES


class Horloge:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture(autouse=True)
def horloge(monkeypatch: pytest.MonkeyPatch) -> Any:
    h = Horloge()
    monkeypatch.setattr(_proc, "_child", lambda: False)
    monkeypatch.delenv("JARVIS_DEBIT_OUTILS", raising=False)
    monkeypatch.setattr(D, "SEAUX", D.Seaux(horloge=h))
    critique.reset()
    owner_gate.reset()
    G.reset()
    yield h
    G.reset()


@pytest.fixture
def allume(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JARVIS_DEBIT_OUTILS", "1")


def appel(crochet: Any, outil: str, args: dict[str, Any] | None = None) -> str:
    r = asyncio.run(crochet({"tool_name": outil, "tool_input": args or {}}, None, None))
    return str(r["hookSpecificOutput"]["permissionDecisionReason"]) if r else ""


def passe(niveau: str, origine: str, outil: str = "outil_d_essai") -> bool:
    """Le vrai point d'entrée de la limite : `garde.limiter`, pour un appel que la garde autorise."""
    return not G.limiter(G.Verdict(G.AUTORISER, niveau), outil, origine).refuse


def test_coupee_par_defaut(horloge: Horloge) -> None:
    assert not D.actif()
    c = G.crochet()
    for i in range(D.LIMITES.pour(LIT, M.LECTURE).rafale + 50):
        assert appel(c, LIT, {"query": f"q{i}"}) == ""
    assert not D.SEAUX._seaux, "coupée : rien n'est compté"


def test_rafale_puis_refus_puis_remplissage(allume: None, horloge: Horloge) -> None:
    c = G.crochet()
    lim = D.LIMITES.pour(LIT, M.LECTURE)
    for i in range(lim.rafale):
        assert appel(c, LIT, {"query": f"q{i}"}) == ""
    seconde_par_jeton = 60.0 / lim.par_minute
    assert appel(c, LIT, {"query": "de trop"}) == D.TEXTE_DEBIT.format(outil=LIT, s=max(1, round(seconde_par_jeton)))
    horloge.t += seconde_par_jeton * 0.5
    assert appel(c, LIT, {"query": "trop tôt"}), "un demi-jeton ne suffit pas"
    horloge.t += seconde_par_jeton * 0.6
    assert appel(c, LIT, {"query": "à temps"}) == ""
    assert appel(c, LIT, {"query": "encore"}), "un seul jeton était revenu"
    horloge.t += 3600
    for i in range(lim.rafale):
        assert appel(c, LIT, {"query": f"r{i}"}) == "", "après une longue pause, la rafale entière est revenue"
    assert appel(c, LIT, {"query": "pas plus"}), "le seau ne dépasse jamais la rafale"


@pytest.mark.parametrize("niveau", M.NIVEAUX)
def test_limite_selon_le_niveau(allume: None, niveau: str) -> None:
    lim = D.LIMITES.pour("outil_d_essai", niveau)
    assert all(passe(niveau, G.PLANIFIE) for _ in range(lim.rafale))
    assert not passe(niveau, G.PLANIFIE)


def test_plus_c_est_grave_moins_on_en_fait() -> None:
    assert D.NIVEAUX == M.NIVEAUX, "les niveaux du débit sont ceux du registre"
    rafales = [D.LIMITES.niveaux[n].rafale for n in M.NIVEAUX]
    assert rafales == sorted(rafales, reverse=True) and len(set(rafales)) == len(rafales)
    assert D.LIMITES.pour("x", "niveau inconnu") == D.LIMITES.niveaux[M.ACTION], "inconnu : traité comme une action"
    # Mesuré sur le fil réel (voir debit.toml) : 11 appels du même outil d'action dans un tour.
    assert D.LIMITES.niveaux[M.ACTION].rafale > 11


def test_un_seau_par_provenance(allume: None) -> None:
    """Une routine qui s'emballe sur un outil ne prive pas le propriétaire de ce même outil."""
    lim = D.LIMITES.pour("outil_d_essai", M.ACTION)
    for _ in range(lim.rafale):
        assert passe(M.ACTION, G.PLANIFIE)
    assert not passe(M.ACTION, G.PLANIFIE)
    assert passe(M.ACTION, G.VOIX) and passe(M.ACTION, G.LOCAL), "sur place : un autre seau"
    assert passe(M.ACTION, G.IA), "une autre IA : encore un autre"
    assert passe(M.ACTION, G.PLANIFIE, "autre_outil"), "un autre outil : un autre seau"


def test_voix_et_clavier_partagent_le_meme_seau(allume: None) -> None:
    lim = D.LIMITES.pour("outil_d_essai", M.CRITIQUE)
    origines = [G.VOIX, G.LOCAL] * lim.rafale
    assert all(passe(M.CRITIQUE, o) for o in origines[: lim.rafale])
    assert not passe(M.CRITIQUE, G.VOIX) and not passe(M.CRITIQUE, G.LOCAL)


def test_mission_et_tour_ont_chacun_leur_seau(allume: None) -> None:
    mission, tour = G.crochet(G.PLANIFIE), G.crochet()
    for i in range(D.LIMITES.pour(LIT, M.LECTURE).rafale):
        assert appel(mission, LIT, {"query": f"q{i}"}) == ""
    assert appel(mission, LIT, {"query": "de trop"})
    assert appel(tour, LIT, {"query": "moi"}) == ""


def test_appel_refuse_par_la_garde_ne_prend_pas_de_jeton(allume: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_proc, "_child", lambda: True)
    c = G.crochet()
    for _ in range(5):
        assert appel(c, G.PALAIS) == G.TEXTE_PALAIS
    assert not D.SEAUX._seaux
    refuse = G.Verdict(G.REFUSER, M.ACTION, "déjà refusé")
    assert G.limiter(refuse, "outil_d_essai", G.VOIX) is refuse


def test_exception_par_outil(allume: None, monkeypatch: pytest.MonkeyPatch) -> None:
    propre = D.Limite(rafale=2, par_minute=1)
    monkeypatch.setattr(D, "LIMITES", D.Limites(exceptions={"outil_d_essai": propre}))
    assert D.LIMITES.pour("mcp__ailleurs__outil_d_essai", M.LECTURE) == propre
    assert passe(M.LECTURE, G.IA) and passe(M.LECTURE, G.IA) and not passe(M.LECTURE, G.IA)


def test_fichier_livre_lisible() -> None:
    assert D.charger_limites() == D.LIMITES
    assert set(D.LIMITES.niveaux) == set(M.NIVEAUX)


@pytest.mark.parametrize(
    "contenu",
    [
        "ceci n'est pas du toml",
        "[niveaux.inconnu]\nrafale = 3\npar_minute = 3\n",
        "[niveaux.action]\nrafale = 0\npar_minute = 3\n",
        "[niveaux.action]\nrafale = 3\n",
        "[niveaux.action]\nrafale = 3\npar_minute = 3\nautre = 1\n",
        "[[exception]]\nrafale = 3\npar_minute = 3\n",
    ],
)
def test_fichier_faux(tmp_path: Path, contenu: str) -> None:
    f = tmp_path / "debit.toml"
    f.write_text(contenu, encoding="utf-8")
    with pytest.raises(ValueError):
        D.charger_limites(f)
    assert D.limites_ou_defauts(f) == D.Limites(), "la garde ne se coupe pas : les limites du code s'appliquent"
    assert D.limites_ou_defauts(tmp_path / "absent.toml") == D.Limites()


def test_reglage_declare() -> None:
    from jarvis_core.socle.config import config as C

    r = C.reglage("securite.debit_outils")
    assert r is not None and r.env == "JARVIS_DEBIT_OUTILS" and r.defaut is False
