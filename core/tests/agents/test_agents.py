"""Les experts (chantier « Jarvis structuré », étape 8A) : `agents/` (chargeur, délégation, rôles) et la garde.

- la bibliothèque livrée se charge sans erreur : 16 personnalités, les experts de départ, l'équipe d'exemple ;
- un expert faux est écarté avec sa raison : outil inconnu ou critique, module inconnu, lecture seule trahie, modèle qui
  n'est pas Claude, personnalité inconnue, serveur MCP réservé, id qui n'est pas le dossier, SOUL.md absent ;
- les outils critiques d'un module cité sont laissés de côté ; une équipe a Jarvis pour coordinateur et 2 membres connus ;
- la consigne : préambule, SOUL.md, personnalité, savoir-faire, %OWNER% rempli ;
- la délégation : coupée par défaut (options du cerveau inchangées, aucun expert inscrit à la garde) ; allumée, des
  `AgentDefinition` dont les outils sont un sous-ensemble de ceux de Jarvis, sans Bash ni délégation, MCP par leur nom ;
- la garde : délégation vers un expert inscrit seulement, jamais imbriquée ; un appel d'expert hors de ses outils, à
  accord ou critique est refusé ; le reste suit la même décision que Jarvis (verrou enfant compris) ;
- les rôles du foyer regroupés depuis la voix et les comptes du HUD.
Aucun modèle appelé, aucun service démarré.
"""

from __future__ import annotations

import asyncio
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from jarvis_core.agents import chargeur as C
from jarvis_core.agents import delegation as D
from jarvis_core.agents import roles as R
from jarvis_core.socle.registre import modules as M
from jarvis_core.socle.securite import critique, garde, owner_gate

G = garde


def _outils(pred: Any) -> list[M.Outil]:
    return [o for m in M.modules() for o in m.outils if pred(o)]


LECTURE = _outils(lambda o: o.risque == M.LECTURE and not o.garde_fous)[0].nom
ACTION = _outils(lambda o: o.risque == M.ACTION and not o.garde_fous)[0].nom
CRITIQUE = M.critiques()[0].nom
MODULE_CRITIQUE = next(m for m in M.modules() if any(C.critique(o) for o in m.outils) and len(m.outils) > 1)
ACCORD, ACCORD_ARGS = "whatsapp", {"act": "message"}  # comme tests/socle/test_garde.py


@pytest.fixture(autouse=True)
def _propre(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.delenv(D.REGLAGE, raising=False)
    critique.reset()
    owner_gate.reset()
    G.reset()
    G.inscrire_experts({})
    yield
    G.inscrire_experts({})
    G.reset()


def _bib(tmp_path: Path, agent: str, outils: str, soul: str = "Rôle : tester. Vous vouvoyez %OWNER%.") -> Path:
    """Une bibliothèque de test : une personnalité réelle copiée, un expert « essai »."""
    (tmp_path / "personnalites").mkdir()
    shutil.copy(C.PERSONNALITES / "ISTP.toml", tmp_path / "personnalites")
    d = tmp_path / "experts" / "essai"
    (d / "skills").mkdir(parents=True)
    (d / "agent.toml").write_text(f"[agent]\n{agent}\n\n[outils]\n{outils}\n", encoding="utf-8")
    if soul:
        (d / "SOUL.md").write_text(soul, encoding="utf-8")
    return tmp_path


AGENT = 'id = "essai"\nnom = "Essai"\ndescription = "Un expert de test."'


# ── La bibliothèque livrée ───────────────────────────────────────────────────────────────────────────────────────────
def test_bibliotheque_livree() -> None:
    b = C.charger()
    assert b.erreurs == []
    assert len(b.personnalites) == 16
    assert {"informatique", "dev"} <= set(b.experts)
    assert "atelier" in b.equipes and b.equipes["atelier"].coordinateur == C.COORDINATEUR


def test_experts_livres_sans_outil_critique() -> None:
    for e in C.charger().experts.values():
        for nom in e.outils:
            f = M.fiche(nom)
            assert nom in C.integres() or (f is not None and not C.critique(f)), (e.id, nom)
        assert "%OWNER%" in e.soul and "vous" in e.soul.lower()  # vouvoiement, prénom par le foyer


def test_support_en_lecture_seule() -> None:
    e = C.charger().experts["informatique"]
    assert e.lecture_seule
    assert all(o in C.integres() or M.risque(o) == M.LECTURE for o in e.outils)


# ── La validation ────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    ("agent", "outils", "attendu"),
    [
        (AGENT, 'noms = ["outil_qui_n_existe_pas"]', "outil inconnu"),
        (AGENT, f'noms = ["{CRITIQUE}"]', "outil critique refusé"),
        (AGENT, 'modules = ["module_inconnu"]', "module inconnu"),
        (AGENT + "\nlecture_seule = true", f'noms = ["{ACTION}"]', "lecture seule"),
        (AGENT + '\nmodele = "qwen-max"', f'noms = ["{LECTURE}"]', "modèle"),
        (AGENT + '\npersonnalite = "XXXX"', f'noms = ["{LECTURE}"]', "personnalité inconnue"),
        (AGENT, f'noms = ["{LECTURE}"]\nmcp = ["socle"]', "réservés à Jarvis"),
        (AGENT.replace('"essai"', '"autre"'), f'noms = ["{LECTURE}"]', "le nom du dossier"),
        (AGENT + "\ninconnue = 1", f'noms = ["{LECTURE}"]', "clé inconnue"),
        (AGENT + '\ngenre = "x"', f'noms = ["{LECTURE}"]', "genre"),
        (AGENT + '\navatar = "../secret.png"', f'noms = ["{LECTURE}"]', "avatar"),
        (AGENT, "noms = []", "aucun outil"),
    ],
)
def test_expert_faux_ecarte(tmp_path: Path, agent: str, outils: str, attendu: str) -> None:
    b = C.charger(_bib(tmp_path, agent, outils))
    assert "essai" not in b.experts
    assert any(attendu in e for e in b.erreurs), b.erreurs


def test_sans_soul_ecarte(tmp_path: Path) -> None:
    b = C.charger(_bib(tmp_path, AGENT, f'noms = ["{LECTURE}"]', soul=""))
    assert "essai" not in b.experts and any("SOUL.md" in e for e in b.erreurs)


def test_module_cite_sans_ses_outils_critiques(tmp_path: Path) -> None:
    b = C.charger(_bib(tmp_path, AGENT, f'modules = ["{MODULE_CRITIQUE.module}"]'))
    e = b.experts["essai"]
    crit = {o.nom for o in MODULE_CRITIQUE.outils if C.critique(o)}
    assert crit and crit.isdisjoint(e.outils) and crit <= set(e.exclus)


def test_equipes(tmp_path: Path) -> None:
    racine = _bib(tmp_path, AGENT, f'noms = ["{LECTURE}"]')
    (racine / "equipes").mkdir()
    ent = '[equipe]\nid = "{id}"\nnom = "N"\ndescription = "D"\n'
    (racine / "equipes" / "seul.toml").write_text(ent.format(id="seul") + 'membres = ["essai"]\n', encoding="utf-8")
    (racine / "equipes" / "chef.toml").write_text(
        ent.format(id="chef") + 'coordinateur = "essai"\nmembres = ["essai", "fantome"]\n', encoding="utf-8"
    )
    (racine / "equipes" / "perso.toml").write_text(
        ent.format(id="perso") + 'pilote = "prof"\npersonnages = ["eve", "personne-du-tout"]\n', encoding="utf-8"
    )
    b = C.charger(racine)
    assert not b.equipes
    assert any("personne-du-tout" in e for e in b.erreurs) and any("pilote" in e for e in b.erreurs)
    assert any("au moins deux" in e for e in b.erreurs)
    assert any("coordinateur" in e for e in b.erreurs) and any("fantome" in e for e in b.erreurs)


def test_personnalite_fausse(tmp_path: Path) -> None:
    (tmp_path / "personnalites").mkdir()
    (tmp_path / "personnalites" / "ABCD.toml").write_text('[personnalite]\ncode = "ABCD"\n', encoding="utf-8")
    b = C.charger(tmp_path)
    assert not b.personnalites and b.erreurs


# ── La consigne ──────────────────────────────────────────────────────────────────────────────────────────────────────
def test_consigne(tmp_path: Path) -> None:
    racine = _bib(tmp_path, AGENT + '\npersonnalite = "ISTP"', f'noms = ["{LECTURE}"]')
    (racine / "experts/essai/skills/methode.md").write_text("Étape un, étape deux.", encoding="utf-8")
    b = C.charger(racine)
    texte = D.consigne(b.experts["essai"], b.personnalites)
    assert "%OWNER%" not in texte
    assert "Rôle : tester" in texte and b.personnalites["ISTP"].traits in texte
    assert "Savoir-faire : methode" in texte and "Étape un" in texte
    assert texte.startswith(D.PREAMBULE.split("{")[0])


# ── La délégation ────────────────────────────────────────────────────────────────────────────────────────────────────
def _permis_jarvis() -> list[str]:
    from jarvis_core.brain.omarchy_tools import allowed_tool_names

    return ["WebSearch", "WebFetch", "Skill", "ToolSearch", *allowed_tool_names()]


def test_coupee_par_defaut() -> None:
    G.inscrire_experts({"x": frozenset({"y"})})
    assert D.actif() is False
    assert D.options_sdk(_permis_jarvis()) == (None, [])
    assert G.experts_inscrits() == {}


def test_options_du_cerveau_inchangees_sans_experts(monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis_core.socle.moteur import agent_sdk

    sans = agent_sdk.AgentBrain()._options("consigne")
    assert sans.agents is None and "Agent" not in (sans.tools or []) and "Agent" not in sans.allowed_tools
    monkeypatch.setenv(D.REGLAGE, "1")
    avec = agent_sdk.AgentBrain()._options("consigne")
    assert avec.agents and "Agent" in (avec.tools or []) and "Agent" in avec.allowed_tools
    assert set(avec.allowed_tools) - {"Agent"} == set(sans.allowed_tools)
    for d in avec.agents.values():
        assert set(d.tools) <= set(avec.allowed_tools)  # jamais plus que Jarvis


def test_definitions(monkeypatch: pytest.MonkeyPatch) -> None:
    permis = _permis_jarvis()
    defs = D.definitions(permis)
    b = C.charger()
    assert set(defs) == set(b.experts)
    for eid, d in defs.items():
        assert set(d.tools) <= set(permis)
        assert {"Bash", "Write", "Edit", "Agent", "Task"} <= set(d.disallowedTools)
        assert d.description == b.experts[eid].description and d.model == b.experts[eid].modele
        assert G.experts_inscrits()[eid] == frozenset(d.tools)
    # Un outil que Jarvis n'a pas en ce moment (module coupé) n'est pas donné à l'expert.
    retire = next(t for t in defs["dev"].tools if t.startswith("mcp__"))
    assert retire not in D.definitions([p for p in permis if p != retire])["dev"].tools
    # Une équipe ne choisit que ses membres.
    assert set(D.definitions(permis, equipe="atelier")) == set(b.equipes["atelier"].membres)


def test_definitions_mcp_par_nom(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis_core.connexions.mcp import client as MC

    racine = _bib(tmp_path, AGENT, f'noms = ["{LECTURE}"]\nmcp = ["faux"]')
    demandes: list[Any] = []

    def serveurs(noms: list[str] | None = None) -> dict[str, dict[str, Any]]:
        demandes.append(noms)
        return {"faux": {"type": "stdio", "command": "faux"}}

    monkeypatch.setattr(MC, "serveurs_mcp", serveurs)
    monkeypatch.setattr(MC, "outils_permis", lambda noms=None: ["mcp__faux__lire", "mcp__faux__ecrire"])
    permis = [*_permis_jarvis(), "mcp__faux__lire"]  # Jarvis n'a que « lire »
    d = D.definitions(permis, bib=C.charger(racine))["essai"]
    assert demandes == [["faux"]]
    assert d.mcpServers == [{"faux": {"type": "stdio", "command": "faux"}}]
    assert "mcp__faux__lire" in d.tools and "mcp__faux__ecrire" not in d.tools


def test_panne_des_experts_ne_fait_pas_tomber(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(D.REGLAGE, "1")

    def casse(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("panne")

    monkeypatch.setattr(D, "definitions", casse)
    assert D.options_sdk(_permis_jarvis()) == (None, [])


# ── La garde ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def etat(**kw: Any) -> G.Etat:
    kw.setdefault("coupes", frozenset())
    return G.Etat(**kw)


def test_delegation() -> None:
    experts = {"dev": frozenset({"x"})}
    assert not G.decider_delegation({"subagent_type": "dev"}, "", experts).refuse
    assert G.decider_delegation({"subagent_type": "general-purpose"}, "", experts).refuse
    assert G.decider_delegation({"subagent_type": "dev"}, "", {}).refuse  # aucun expert inscrit : jamais
    assert G.decider_delegation({"subagent_type": "dev"}, "dev", experts).refuse  # pas d'imbrication


def test_appel_d_expert() -> None:
    from jarvis_core.brain.omarchy_tools import serveur_de

    def plein(n: str) -> str:
        return f"mcp__{serveur_de(n)}__{n}"

    permis = frozenset({plein(LECTURE), plein(ACCORD), plein(CRITIQUE)})
    ok = G.decider_expert(plein(LECTURE), {}, G.VOIX, etat(), "e", permis)
    assert ok.decision == G.AUTORISER
    hors = G.decider_expert(plein(ACTION), {}, G.VOIX, etat(), "e", permis)
    assert hors.refuse and "n'est pas dans les outils" in hors.raison
    acc = G.decider_expert(plein(ACCORD), ACCORD_ARGS, G.VOIX, etat(accord=True), "e", permis)
    assert acc.refuse and "un expert ne le recueille pas" in acc.raison
    args = {"action": sorted(G.actions_critiques("vps"))[0]}
    crit = G.decider_expert(
        plein("vps"), args, G.VOIX, etat(visage_recent=True, accord=True), "e", permis | {plein("vps")}
    )
    assert crit.refuse
    # La même décision que pour Jarvis : un refus de la garde reste un refus (distant, verrou enfant…).
    assert G.decider_expert(G.PALAIS, {}, G.VOIX, etat(enfant=True), "e", frozenset({G.PALAIS})).refuse


def test_crochet() -> None:
    G.inscrire_experts({"dev": frozenset({"WebSearch"})})
    crochet = G.crochet()

    def refuse(entree: dict[str, Any]) -> bool:
        return bool(asyncio.run(crochet(entree, None, None)))

    assert not refuse({"tool_name": "WebSearch", "tool_input": {}, "agent_type": "dev"})
    assert refuse({"tool_name": "WebFetch", "tool_input": {}, "agent_type": "dev"})
    assert refuse({"tool_name": "WebSearch", "tool_input": {}, "agent_type": "general-purpose"})
    assert not refuse({"tool_name": "Agent", "tool_input": {"subagent_type": "dev"}})
    assert refuse({"tool_name": "Agent", "tool_input": {"subagent_type": "autre"}})
    G.inscrire_experts({})
    assert not refuse({"tool_name": "WebFetch", "tool_input": {}})  # sans expert : la garde d'avant


# ── La carte de l'expert dans l'interface ───────────────────────────────────────────────────────────────────────────
@pytest.fixture
def emis(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    from jarvis_core.socle.securite import privacy
    from jarvis_core.socle.util import ui_hook

    sortie: list[dict[str, Any]] = []
    monkeypatch.setattr(ui_hook, "emit", sortie.append)
    monkeypatch.setattr(privacy, "confidential", lambda: False)
    return sortie


def _joue(crochet: Any, entree: dict[str, Any], tuid: str | None = "t1") -> Any:
    return asyncio.run(crochet(entree, tuid, None))


def test_carte_expert_debut_et_fin(emis: list[dict[str, Any]]) -> None:
    G.inscrire_experts({"dev": frozenset({"WebSearch"})}, {"dev": {"nom": "Développeur", "metier": "Développeur"}})
    pre, fin = G.crochet(), G.crochet_fin()
    long = "Fais le point sur le dépôt " + "puis résume. " * 40
    appel = {"tool_name": "Agent", "tool_input": {"subagent_type": "dev", "prompt": long, "description": "point"}}
    assert _joue(pre, appel) == {}  # la décision de la garde est inchangée
    assert emis == [
        {
            "t": "expert",
            "etat": "debut",
            "cid": "t1",
            "id": "dev",
            "nom": "Développeur",
            "metier": "Développeur",
            "mission": emis[0]["mission"],
        }
    ]
    assert len(emis[0]["mission"]) <= G.MISSION_MAX and emis[0]["mission"].endswith("…")
    assert _joue(fin, appel) == {}
    assert emis[1] == {"t": "expert", "etat": "fin", "cid": "t1", "id": "dev", "ok": True}
    assert not G._missions


def test_carte_expert_rend_la_main(emis: list[dict[str, Any]]) -> None:
    G.inscrire_experts({"dev": frozenset({"WebSearch"})}, {"dev": {"nom": "Développeur", "metier": "Développeur"}})
    pre, fin = G.crochet(), G.crochet_fin()
    appel = {"tool_name": "Agent", "tool_input": {"subagent_type": "dev", "prompt": "Regarde"}}
    _joue(pre, appel)
    assert _joue(pre, {"tool_name": "WebFetch", "tool_input": {}, "agent_type": "dev"})  # refusé par la garde
    _joue(fin, appel)
    assert emis[-1]["ok"] is False
    # un échec de l'appel lui-même rend la main aussi
    _joue(pre, appel, "t2")
    _joue(G.crochet_fin(False), appel, "t2")
    assert emis[-1]["ok"] is False and emis[-1]["cid"] == "t2"


def test_carte_expert_plusieurs_en_meme_temps(emis: list[dict[str, Any]]) -> None:
    G.inscrire_experts({"dev": frozenset(), "veille": frozenset()})
    pre = G.crochet()
    _joue(pre, {"tool_name": "Agent", "tool_input": {"subagent_type": "dev", "prompt": "a"}}, "a")
    _joue(pre, {"tool_name": "Agent", "tool_input": {"subagent_type": "veille", "prompt": "b"}}, "b")
    assert [m["cid"] for m in emis] == ["a", "b"] and set(G._missions) == {"a", "b"}


def test_carte_expert_rien_si_coupe_ou_refuse(emis: list[dict[str, Any]]) -> None:
    pre, fin = G.crochet(), G.crochet_fin()
    appel = {"tool_name": "Agent", "tool_input": {"subagent_type": "dev", "prompt": "Regarde"}}
    assert _joue(pre, appel)  # experts coupés (aucun inscrit) : délégation refusée comme avant
    _joue(fin, appel)
    G.inscrire_experts({"dev": frozenset()})
    assert _joue(pre, {"tool_name": "Agent", "tool_input": {"subagent_type": "autre", "prompt": "x"}})
    assert emis == []


def test_carte_expert_confidentiel_sans_mission(emis: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis_core.socle.securite import privacy

    monkeypatch.setattr(privacy, "confidential", lambda: True)
    G.inscrire_experts({"dev": frozenset()})
    _joue(G.crochet(), {"tool_name": "Agent", "tool_input": {"subagent_type": "dev", "prompt": "Écris à Marie"}})
    assert emis[0]["mission"] == "" and emis[0]["id"] == "dev"


def test_delegation_fournit_les_fiches() -> None:
    D.definitions(_permis_jarvis())
    assert G._fiches and all(f["nom"] and f["metier"] for f in G._fiches.values())
    G.inscrire_experts({})
    assert not G._fiches


def test_hooks_du_cerveau_ajoutent_la_fin() -> None:
    from jarvis_core.socle.moteur import agent_sdk

    h = agent_sdk._gardes_hooks()
    assert set(h) == {"PreToolUse", "PostToolUse", "PostToolUseFailure"}
    assert h["PostToolUse"][0].matcher == "Agent|Task"


# ── Les rôles du foyer ───────────────────────────────────────────────────────────────────────────────────────────────
def test_roles() -> None:
    from jarvis_core.auth.models import Role

    assert R.depuis_voix("connu", owner=True, adulte=True) == R.PROPRIETAIRE
    assert R.depuis_voix("connu", adulte=True) == R.ADULTE
    assert R.depuis_voix("connu") == R.ENFANT
    assert R.depuis_voix("ia") == R.IA
    assert R.depuis_voix("inactif") == R.PROPRIETAIRE  # fonction coupée : comme avant
    for statut in ("inconnu", "ambigu", "trop_court", "erreur"):
        assert R.depuis_voix(statut) == R.INVITE
    assert [R.depuis_compte(r) for r in Role] == [R.PROPRIETAIRE, R.ADULTE, R.ENFANT, R.INVITE]
    assert R.depuis_compte("inconnu") == R.INVITE
    assert set(R.LIBELLES) == set(R.ROLES)
