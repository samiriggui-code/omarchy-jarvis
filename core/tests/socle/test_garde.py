"""La garde unique (chantier « Jarvis structuré », étape 6B) : `socle/securite/garde.py`.

- `decider` (pure) : pour chaque niveau (lecture, action, accord, critique) et chaque origine (voix, local, appareil,
  distant, planifié, IA), le bon verdict : autoriser, demander l'accord, ou refuser avec sa raison ;
- le verrou enfant, le module coupé, l'action critique sans visage ou depuis l'extérieur, la routine ou l'IA sur une
  action à accord ;
- l'origine fixée à l'entrée du tour, et la distance signalée à `critique` qui la rend plus prudente ;
- le branchement : le crochet PreToolUse d'agent_sdk (tous les outils) et des missions ; le contrôle retiré
  (`_garde_palais` d'agent_sdk) refuse toujours la mémoire des parents à un enfant, avec le même texte.
Les outils d'exemple sont choisis dans le registre (aucun nom de constante recopié quand on peut le lire).
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from jarvis_core.brain.missions import ACTIONS_SANS_EFFET, SCENE
from jarvis_core.socle.registre import modules as M
from jarvis_core.socle.securite import critique, garde, owner_gate
from jarvis_core.socle.util import _proc

G = garde
SUR_PLACE = (G.VOIX, G.LOCAL)
DEHORS = (G.APPAREIL, G.DISTANT)
SANS_ACCORD = (G.PLANIFIE, G.IA)


def _outils(pred: Any) -> list[M.Outil]:
    return [o for m in M.modules() for o in m.outils if pred(o)]


# Un exemple de chaque niveau, lu dans le registre.
LECTURE = _outils(lambda o: o.risque == M.LECTURE and not o.garde_fous and o.nom not in SCENE)[0].nom
ACTION = _outils(lambda o: o.risque == M.ACTION and not o.garde_fous and o.nom not in ACTIONS_SANS_EFFET)[0].nom
ENFANT_TOUJOURS = _outils(lambda o: any(g.id == "enfant" and not g.portee for g in o.garde_fous))
# Un outil à accord : son garde-fou owner_gate a une portée qui est une action de l'outil (whatsapp « message »…).
ACCORD, ACCORD_ARGS = "whatsapp", {"act": "message"}
CRITIQUE = "vps"
CRITIQUE_ARGS = {"action": sorted(G.actions_critiques(CRITIQUE))[0]}


@pytest.fixture(autouse=True)
def _propre() -> Any:
    critique.reset()
    owner_gate.reset()
    G.reset()
    yield
    critique.reset()
    owner_gate.reset()
    G.reset()


def etat(**kw: Any) -> G.Etat:
    kw.setdefault("coupes", frozenset())  # les interrupteurs réels de jarvis.toml n'entrent pas dans le test
    return G.Etat(**kw)


# ── Les exemples tiennent ─────────────────────────────────────────────────────────────────────────────────────────────
def test_exemples_du_registre() -> None:
    assert G.niveau_appel(LECTURE) == M.LECTURE
    assert G.niveau_appel(ACTION) == M.ACTION
    assert G.niveau_appel(ACCORD, ACCORD_ARGS) == M.OWNER_GATE
    assert G.niveau_appel(CRITIQUE, CRITIQUE_ARGS) == M.CRITIQUE
    assert ENFANT_TOUJOURS, "aucun outil au verrou enfant « toujours »"


def test_critique_seulement_quand_c_est_sur() -> None:
    """Un outil critique appelé pour une lecture (vps status) n'est pas critique ; une portée en phrase (pi, deploy)
    n'est pas devinée : c'est le code de l'outil qui en juge (command_impact, projet protégé)."""
    assert G.niveau_appel(CRITIQUE, {"action": "status"}) == M.ACTION
    assert G.actions_critiques("pi") == frozenset()
    assert G.actions_critiques("deploy") == frozenset()
    assert G.niveau_appel("mcp__production__vps", CRITIQUE_ARGS) == M.CRITIQUE  # nom complet du SDK


def test_hors_registre_prudent() -> None:
    assert G.niveau_appel("outil_forge_inconnu") == M.ACTION
    for integre in G.INTEGRES:
        assert G.niveau_appel(integre) == M.LECTURE


# ── Chaque niveau, chaque origine ─────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("origine", G.ORIGINES)
def test_lecture_passe_partout(origine: str) -> None:
    v = G.decider(LECTURE, {}, origine, etat())
    assert v.decision == G.AUTORISER, v


@pytest.mark.parametrize("origine", G.ORIGINES)
def test_action(origine: str) -> None:
    v = G.decider(ACTION, {}, origine, etat())
    if origine in SANS_ACCORD:
        assert v.refuse and "hors des missions" in v.raison
    else:
        assert v.decision == G.AUTORISER


@pytest.mark.parametrize("origine", G.ORIGINES)
def test_accord(origine: str) -> None:
    v = G.decider(ACCORD, ACCORD_ARGS, origine, etat())
    if origine in SANS_ACCORD:
        assert v.refuse, "une routine ou une autre IA n'a personne pour donner l'accord"
    else:
        assert v.decision == G.DEMANDER
        assert G.decider(ACCORD, ACCORD_ARGS, origine, etat(accord=True)).decision == G.AUTORISER


@pytest.mark.parametrize("origine", G.ORIGINES)
def test_critique_avec_visage(origine: str) -> None:
    v = G.decider(CRITIQUE, CRITIQUE_ARGS, origine, etat(visage_recent=True, source="WhatsApp"))
    if origine in SUR_PLACE:
        assert v.decision == G.DEMANDER, "visage reconnu : l'accord à voix haute est encore demandé"
    else:
        assert v.refuse
    if origine in DEHORS:
        assert v.raison.startswith("IMPOSSIBLE À DISTANCE") and "WhatsApp" in v.raison


@pytest.mark.parametrize("origine", SUR_PLACE)
def test_critique_sans_visage(origine: str) -> None:
    v = G.decider(CRITIQUE, CRITIQUE_ARGS, origine, etat(visage_recent=False))
    assert v.refuse and "qui suis-je" in v.raison
    v = G.decider(CRITIQUE, CRITIQUE_ARGS, origine, etat(visage_recent=False, visage_enregistre=False))
    assert v.refuse and "aucun visage du propriétaire n'est enregistré" in v.raison
    # Réglage de secours JARVIS_CRITIQUE_VISAGE=0 : l'accord vocal seul (le refus à distance reste).
    assert G.decider(CRITIQUE, CRITIQUE_ARGS, origine, etat(visage_requis=False)).decision == G.DEMANDER
    assert G.decider(CRITIQUE, CRITIQUE_ARGS, G.DISTANT, etat(visage_requis=False)).refuse


def test_texte_critique_identique_a_preconditions() -> None:
    """La garde dit les mêmes mots que critique.preconditions (même gabarit, seul « what » change)."""
    quoi = "l'essai"
    critique.signaler_distant("WhatsApp")
    assert critique.preconditions(quoi) == critique.texte_distant(quoi, "WhatsApp")


def test_origine_inconnue_traitee_comme_distante() -> None:
    assert G.decider(CRITIQUE, CRITIQUE_ARGS, "autre-chose", etat(visage_recent=True)).raison.startswith(
        "IMPOSSIBLE À DISTANCE"
    )


# ── Enfant, module coupé, palais ──────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("outil", [o.nom for o in ENFANT_TOUJOURS])
def test_enfant_refuse_toujours(outil: str) -> None:
    v = G.decider(outil, {}, G.VOIX, etat(enfant=True))
    assert v.refuse and "enfant" in v.raison
    assert not G.decider(outil, {}, G.VOIX, etat(enfant=False)).raison.startswith("c'est un enfant")


def test_enfant_portee_laisse_l_outil_juger() -> None:
    """Un verrou à portée (studio : tout sauf status et stop) reste dans le code de l'outil : la garde ne refuse pas
    « studio status », ni « dialogue_ia stop » pendant un dialogue avec une autre IA (`_child()` vrai)."""
    assert G.decider("studio", {"action": "status"}, G.VOIX, etat(enfant=True)).decision == G.AUTORISER
    assert G.decider("dialogue_ia", {"action": "stop"}, G.VOIX, etat(enfant=True)).decision == G.AUTORISER


def test_module_coupe() -> None:
    m = M.module_de(ACTION)
    assert m is not None and m.module not in M.ESSENTIELS
    v = G.decider(ACTION, {}, G.VOIX, etat(coupes=frozenset({m.module})))
    assert v.refuse and v.raison == M.MESSAGE_COUPE.format(nom=m.nom, outil=ACTION)


@pytest.mark.parametrize("origine", G.ORIGINES)
def test_palais_ferme_a_un_enfant(origine: str) -> None:
    v = G.decider(G.PALAIS, {}, origine, etat(enfant=True))
    assert v.refuse and v.raison == G.TEXTE_PALAIS and "JAMAIS" in v.raison
    assert G.decider(G.PALAIS, {}, origine, etat()).decision == G.AUTORISER


# ── L'origine fixée à l'entrée du tour ────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    ("canal", "attendu"),
    [
        ("voix", G.VOIX),
        ("clavier", G.LOCAL),
        ("tablette", G.APPAREIL),
        ("telephone", G.APPAREIL),
        ("routine:42", G.PLANIFIE),
        ("sessions", G.IA),
        ("whatsapp", G.DISTANT),
        ("", G.DISTANT),
    ],
)
def test_origine_de(canal: str, attendu: str) -> None:
    assert G.origine_de(canal) == attendu


def test_distance_rend_l_origine_plus_prudente() -> None:
    G.fixer_origine(G.VOIX, "voix")
    assert G.origine_courante() == (G.VOIX, "voix")
    critique.signaler_distant("WhatsApp")
    assert G.origine_courante() == (G.DISTANT, "WhatsApp")
    owner_gate.heard("bonjour")  # une phrase dite sur place : la distance s'efface
    assert G.origine_courante() == (G.VOIX, "voix")
    critique.signaler_distant("tablette")
    assert G.origine_courante()[0] == G.APPAREIL
    G.fixer_origine(G.PLANIFIE, "routine")  # plus prudente que la distance : elle reste
    assert G.origine_courante()[0] == G.PLANIFIE


def test_origine_invalide_devient_distante() -> None:
    G.fixer_origine("n'importe quoi")
    assert G.origine_courante()[0] == G.DISTANT


# ── Le branchement au SDK ─────────────────────────────────────────────────────────────────────────────────────────────
def _appel(crochet: Any, outil: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    return asyncio.run(crochet({"tool_name": outil, "tool_input": args or {}}, None, None))


def test_crochet_agent_sdk_voit_tous_les_outils(monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis_core.socle.moteur import agent_sdk as A

    h = A._gardes_hooks()["PreToolUse"][0]
    assert h.matcher is None, "la garde vise TOUS les outils (intégrés, MCP, palais)"
    monkeypatch.setattr(_proc, "_child", lambda: True)
    r = _appel(h.hooks[0], G.PALAIS)
    assert r["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert r["hookSpecificOutput"]["permissionDecisionReason"] == G.TEXTE_PALAIS
    monkeypatch.setattr(_proc, "_child", lambda: False)
    assert _appel(h.hooks[0], G.PALAIS) == {}
    assert _appel(h.hooks[0], "WebSearch") == {}


def test_controle_retire_garde_palais(monkeypatch: pytest.MonkeyPatch) -> None:
    """Le crochet `_garde_palais` d'agent_sdk est maintenant la garde : même condition (`_child()`), même texte."""
    from jarvis_core.socle.moteur import agent_sdk as A

    monkeypatch.setattr(_proc, "_child", lambda: True)
    r = asyncio.run(A._garde_palais({"tool_name": G.PALAIS}, None, None))
    assert r["hookSpecificOutput"]["permissionDecisionReason"] == G.TEXTE_PALAIS
    monkeypatch.setattr(_proc, "_child", lambda: False)
    assert asyncio.run(A._garde_palais({}, None, None)) == {}


def test_crochet_distant_refuse_le_critique(monkeypatch: pytest.MonkeyPatch) -> None:
    """De bout en bout : la distance signalée par une messagerie + l'état réel → le crochet refuse vps restart."""
    monkeypatch.setattr(_proc, "_child", lambda: False)
    monkeypatch.setattr(M, "coupes", lambda: frozenset())
    critique.signaler_distant("WhatsApp")
    r = _appel(G.crochet(), f"mcp__production__{CRITIQUE}", CRITIQUE_ARGS)
    assert r["hookSpecificOutput"]["permissionDecisionReason"].startswith("IMPOSSIBLE À DISTANCE")


def test_crochet_mission_planifiee(monkeypatch: pytest.MonkeyPatch) -> None:
    """Une mission ou une routine : origine planifiée, l'accord est refusé (personne pour le donner)."""
    from jarvis_core.brain import missions

    monkeypatch.setattr(_proc, "_child", lambda: False)
    monkeypatch.setattr(M, "coupes", lambda: frozenset())
    r = _appel(G.crochet(G.PLANIFIE), f"mcp__missions__{ACCORD}", ACCORD_ARGS)
    assert r["hookSpecificOutput"]["permissionDecision"] == "deny"
    opts = missions.options_mission(missions.Mission(id="t", titre="essai", consigne="rien"))
    assert opts.hooks is not None and opts.hooks["PreToolUse"][0].matcher is None


def test_verdict_appel_ia(monkeypatch: pytest.MonkeyPatch) -> None:
    """L'accès MCP « sessions » (une autre IA) : rien qui agisse."""
    monkeypatch.setattr(_proc, "_child", lambda: False)
    monkeypatch.setattr(M, "coupes", lambda: frozenset())
    assert G.verdict_appel(ACTION, {}, G.IA).refuse
    assert not G.verdict_appel(LECTURE, {}, G.IA).refuse
