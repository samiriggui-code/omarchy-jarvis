"""Les experts de Jarvis (plan des 14 agents, 17 nov. 2026) : bibliothèque livrée, équipes, routines d'exemple,
catalogue des serveurs MCP et GsKnora (simulé : aucun serveur démarré, aucun réseau, aucun vrai jeton).

- les 14 experts du plan (la maison reste à Jarvis) se chargent, sans outil critique, avec genre, avatar et personnalité ;
- l'avatar peut manquer : l'expert se charge quand même ; posé, il est trouvé ;
- les équipes atelier, commerce, contenu, gestion : Jarvis coordonne, membres connus ;
- chaque routine proposée est une automatisation valide, DÉSACTIVÉE, confiée à son expert ;
- le catalogue MCP est valide, sans Calendly ni Stripe, jamais actif, sans outil qui écrit ; chaque serveur cité par un
  expert y a sa fiche (ou GsKnora, ou un serveur encore à créer) ;
- GsKnora déclaré dans jarvis.toml : écarté sans jeton ; avec un jeton (factice), Bearer, ses outils pour les experts
  qui le citent, et « add_document » à accord (un expert rend la main).
"""

from __future__ import annotations

import json
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from jarvis_core.agents import chargeur as C
from jarvis_core.agents import delegation as D
from jarvis_core.automatisation import modele as A
from jarvis_core.connexions.mcp import client as MC
from jarvis_core.socle.registre import modules as M
from jarvis_core.socle.securite import garde as G

PLAN = {
    "assistant": "m",
    "informatique": "f",
    "dev": "m",
    "veille": "f",
    "accueil": "f",
    "seo": "m",
    "contenu": "f",
    "design": "m",
    "compta": "f",
    "donnees": "m",
    "vente": "m",
    "prospection": "f",
    "marketing": "f",
    "juridique": "m",
}
EQUIPES = {
    "atelier": {"dev", "informatique", "design"},
    "commerce": {"accueil", "vente", "prospection", "marketing"},
    "contenu": {"seo", "contenu", "design", "veille"},
    "gestion": {"compta", "donnees", "juridique", "assistant"},
}
AVEC_GSKNORA = {"informatique"}  # GsKnora = la base de Global-IT-SS (entreprise), pas la famille (17/11)
INTERDITS = ("calendly", "stripe")


@pytest.fixture(autouse=True)
def _propre() -> Any:
    G.inscrire_experts({})
    yield
    G.inscrire_experts({})


# ── Les experts livrés ───────────────────────────────────────────────────────────────────────────────────────────────
def test_les_quinze_experts() -> None:
    b = C.charger()
    assert b.erreurs == []
    assert set(b.experts) == set(PLAN)
    for eid, genre in PLAN.items():
        e = b.experts[eid]
        assert e.genre == genre and e.genre in C.GENRES, eid
        assert e.avatar == "avatar.png", eid
        assert e.personnalite in b.personnalites, eid
        assert e.skills, eid  # au moins un savoir-faire
        assert "%OWNER%" in e.soul and "vous" in e.soul.lower() and "Jarvis" in e.soul, eid
        assert "%OWNER%" not in e.description, eid  # la description va telle quelle au SDK
        for nom in e.outils:
            f = M.fiche(nom)
            assert nom in C.integres() or (f is not None and not C.critique(f)), (eid, nom)


def test_avatar_absent_tolere(tmp_path: Path) -> None:
    (tmp_path / "personnalites").mkdir()
    d = tmp_path / "experts" / "essai"
    d.mkdir(parents=True)
    lecture = next(o.nom for m in M.modules() for o in m.outils if o.risque == M.LECTURE and not o.garde_fous)
    (d / "agent.toml").write_text(
        f'[agent]\nid = "essai"\nnom = "E"\ndescription = "D"\ngenre = "f"\navatar = "avatar.png"\n\n'
        f'[outils]\nnoms = ["{lecture}"]\n',
        encoding="utf-8",
    )
    (d / "SOUL.md").write_text("Vous vouvoyez %OWNER%.", encoding="utf-8")
    e = C.charger(tmp_path).experts["essai"]
    assert e.avatar == "avatar.png" and e.avatar_chemin() is None
    (d / "avatar.png").write_bytes(b"\x89PNG")
    assert C.charger(tmp_path).experts["essai"].avatar_chemin() == d / "avatar.png"


def test_equipes() -> None:
    b = C.charger()
    assert {k: set(v.membres) for k, v in b.equipes.items() if v.membres} == EQUIPES
    assert all(eq.coordinateur == C.COORDINATEUR for eq in b.equipes.values())


def test_equipe_education() -> None:
    """Des personnages, pas des experts : Ève mène, Jarvis coordonne."""
    b = C.charger()
    q = b.equipes["education"]
    assert b.erreurs == [] and q.membres == () and q.pilote == "eve" and q.coordinateur == C.COORDINATEUR
    assert len(q.personnages) == 11 and all((C.PERSONNAGES / p / "fiche.json").is_file() for p in q.personnages)


def test_routines_d_exemple_desactivees() -> None:
    b = C.charger()
    vues = 0
    for e in b.experts.values():
        f = e.dossier / "routine.exemple.json"
        if not f.is_file():
            continue
        for d in json.loads(f.read_text(encoding="utf-8")):
            a = A.Automatisation.depuis(d)
            A.valider(a)  # déclencheur, destination, expert connu
            assert a.actif is False and a.action.type == A.PHRASE and a.action.expert == e.id
            vues += 1
    assert vues == 13  # toutes sauf design (pas de routine proposée)


# ── Le catalogue MCP ─────────────────────────────────────────────────────────────────────────────────────────────────
def test_catalogue_valide_et_gratuit() -> None:
    serveurs, erreurs, a_creer = MC.catalogue()
    assert erreurs == [] and serveurs
    brut = MC.CATALOGUE.read_text(encoding="utf-8")
    tables = tomllib.loads(brut)["mcp"]["serveur"]
    assert len(tables) == len(serveurs)
    for s in serveurs:
        assert not any(x in f"{s.nom} {s.url} {s.commande} {s.description}".lower() for x in INTERDITS), s.nom
        assert not [o for o in s.outils if G.ecrit(o)], s.nom  # des outils prudents : aucun qui écrit
    connus = {s.nom for s in serveurs} | set(a_creer) | {"gsknora"}
    for e in C.charger().experts.values():
        assert set(e.mcp) <= connus, (e.id, set(e.mcp) - connus)
    assert {e.id for e in C.charger().experts.values() if "gsknora" in e.mcp} == AVEC_GSKNORA


@pytest.fixture
def jarvis_toml(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    p = tmp_path / "jarvis.toml"
    p.write_text("", encoding="utf-8")
    monkeypatch.setenv("JARVIS_CONFIG", str(p))
    return p


def test_catalogue_jamais_actif(jarvis_toml: Path) -> None:
    assert MC.declares() == ([], []) and MC.serveurs_mcp() == {}


# ── GsKnora (simulé) ─────────────────────────────────────────────────────────────────────────────────────────────────
GSKNORA = """
[[mcp.serveur]]
nom = "gsknora"
transport = "http"
url = "http://127.0.0.1:8090/mcp/point-essai"
secret = "GSKNORA_MCP_JETON"
outils = ["list_knowledge_bases", "search_knowledge", "grep_chunks", "list_documents", "read_document", "add_document"]
"""


def test_gsknora_sans_jeton_ecarte(jarvis_toml: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    jarvis_toml.write_text(GSKNORA, encoding="utf-8")
    monkeypatch.setattr(MC, "_secret", lambda nom: None)
    assert [s.nom for s in MC.declares()[0]] == ["gsknora"]
    assert MC.serveurs_mcp(["gsknora"]) == {} and MC.outils_permis(["gsknora"]) == []
    assert MC.etat()["serveurs"][0]["raison"] == "secret GSKNORA_MCP_JETON absent"


def test_gsknora_avec_jeton(jarvis_toml: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    jarvis_toml.write_text(GSKNORA, encoding="utf-8")
    monkeypatch.setattr(MC, "_secret", lambda nom: "mcp_factice" if nom == "GSKNORA_MCP_JETON" else None)
    cfg = MC.serveurs_mcp(["gsknora"])["gsknora"]
    assert cfg == {
        "type": "http",
        "url": "http://127.0.0.1:8090/mcp/point-essai",
        "headers": {"Authorization": "Bearer mcp_factice"},
    }
    lire, ajouter = "mcp__gsknora__search_knowledge", "mcp__gsknora__add_document"
    assert {lire, ajouter} <= set(MC.outils_permis(["gsknora"]))
    # Pour Jarvis : la lecture passe ; la création demande l'accord.
    assert G.decider(lire, {}, G.VOIX, G.Etat()).decision == G.AUTORISER
    assert G.niveau_appel(ajouter) == M.OWNER_GATE and G.decider(ajouter, {}, G.VOIX, G.Etat()).refuse
    assert G.decider(ajouter, {}, G.VOIX, G.Etat(accord=True)).decision == G.AUTORISER
    # Les experts qui le citent le reçoivent ; un expert ne recueille jamais l'accord.
    from jarvis_core.brain.omarchy_tools import allowed_tool_names

    permis = ["WebSearch", "WebFetch", "ToolSearch", *allowed_tool_names(), *MC.outils_permis()]
    defs = D.definitions(permis)
    for eid in AVEC_GSKNORA:
        assert lire in defs[eid].tools and defs[eid].mcpServers == [{"gsknora": cfg}], eid
    assert not any(lire in d.tools for eid, d in defs.items() if eid not in AVEC_GSKNORA)
    v = G.decider_expert(ajouter, {}, G.VOIX, G.Etat(accord=True), "veille", frozenset(defs["veille"].tools))
    assert v.refuse
