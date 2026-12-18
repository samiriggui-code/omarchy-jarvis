"""Le client MCP générique (étape 7 du chantier « Jarvis structuré ») : `connexions/mcp/client.py`.

- la section `[[mcp.serveur]]` de jarvis.toml : lue telle qu'écrite, aucune par défaut ;
- une déclaration fausse est écartée (nom réservé à un serveur de Jarvis, transport, secret écrit en clair…) ;
- `serveurs_mcp(noms)` rend la configuration du Claude Agent SDK des serveurs demandés (tous si None), sans ceux qui ne
  peuvent pas marcher (programme absent, secret absent) ; `outils_permis` ne rend que la liste `outils` ;
- le secret part par son NOM dans le trousseau, jamais écrit dans la configuration ;
- `sonder` contre un FAUX serveur stdio local : la liste de ses outils ; un serveur en panne ou muet est une réponse,
  jamais une exception ;
- les options du cerveau (agent_sdk) reçoivent les serveurs et leurs seuls outils permis ; sans déclaration, rien ne
  change ;
- la garde unique : un outil `mcp__<serveur>__<outil>` extérieur n'est jamais pris pour un outil de Jarvis du même nom
  court, il est au moins une action, et à accord (refusé tant qu'il n'est pas donné) quand son nom envoie, écrit ou
  supprime.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest

CORE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(CORE))

from jarvis_core.connexions.mcp import client as C  # noqa: E402
from jarvis_core.socle.config import config, secrets  # noqa: E402
from jarvis_core.socle.registre import modules as M  # noqa: E402
from jarvis_core.socle.securite import garde as G  # noqa: E402

FAUX_SERVEUR = '''
from mcp.server.mcpserver import MCPServer

serveur = MCPServer("faux")


@serveur.tool()
def lire(cle: str) -> str:
    """Lit une valeur."""
    return cle


@serveur.tool()
def envoyer_message(texte: str) -> str:
    """Envoie un message."""
    return "envoyé"


serveur.run()
'''


class _Coffre:
    nom = "coffre de test"

    def __init__(self, valeurs: dict[str, str]) -> None:
        self.valeurs = valeurs

    def lire(self, nom: str) -> str | None:
        return self.valeurs.get(nom)


@pytest.fixture
def coffre(monkeypatch: pytest.MonkeyPatch) -> _Coffre:
    c = _Coffre({})
    monkeypatch.setattr(secrets, "coffre", lambda: c)
    for nom in [*secrets.NOMS, "JARVIS_MCP_FAUX"]:
        monkeypatch.delenv(nom, raising=False)
    return c


@pytest.fixture
def faux(tmp_path: Path) -> Path:
    p = tmp_path / "faux_serveur.py"
    p.write_text(FAUX_SERVEUR, encoding="utf-8")
    return p


def _decl(script: Path, **kw: Any) -> dict[str, Any]:
    return {
        "nom": "faux",
        "transport": "stdio",
        "commande": sys.executable,
        "arguments": [str(script)],
        "outils": ["lire"],
        **kw,
    }


@pytest.fixture
def toml(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Un jarvis.toml de test (JARVIS_CONFIG), relu par config à chaque changement."""
    p = tmp_path / "jarvis.toml"
    monkeypatch.setenv("JARVIS_CONFIG", str(p))
    return p


# ── La configuration ─────────────────────────────────────────────────────────────────────────────────────────────────
def test_aucun_serveur_par_defaut(toml: Path, coffre: _Coffre) -> None:
    assert config.serveurs_mcp_ecrits() == []
    toml.write_text('[voix]\nlangue = "fr"\n', encoding="utf-8")
    assert config.serveurs_mcp_ecrits() == []
    assert C.serveurs_mcp() == {} and C.outils_permis() == []


def test_section_mcp_lue_telle_qu_ecrite(toml: Path, faux: Path, coffre: _Coffre) -> None:
    toml.write_text(
        "[[mcp.serveur]]\n"
        'nom = "faux"\ntransport = "stdio"\n'
        f'commande = "{sys.executable}"\narguments = ["{faux}"]\n'
        'outils = ["lire"]\n\n'
        "[[mcp.serveur]]\n"
        'nom = "web"\ntransport = "http"\nurl = "http://127.0.0.1:9/mcp"\noutils = []\n',
        encoding="utf-8",
    )
    assert [s["nom"] for s in config.serveurs_mcp_ecrits()] == ["faux", "web"]
    assert "mcp.serveur" not in config._ETAT["inconnus"]
    sdk = C.serveurs_mcp()
    assert sdk["faux"] == {"type": "stdio", "command": sys.executable, "args": [str(faux)]}
    assert sdk["web"] == {"type": "http", "url": "http://127.0.0.1:9/mcp"}
    assert C.outils_permis() == ["mcp__faux__lire"]


@pytest.mark.parametrize(
    ("table", "attendu"),
    [
        ({"nom": "maison", "transport": "stdio", "commande": "x"}, "nom réservé"),
        ({"nom": "mempalace", "transport": "stdio", "commande": "x"}, "nom réservé"),
        ({"nom": "Faux", "transport": "stdio", "commande": "x"}, "nom invalide"),
        ({"nom": "faux", "transport": "sse", "url": "http://x"}, "transport « sse » inconnu"),
        ({"nom": "faux", "transport": "stdio"}, "stdio demande une commande"),
        ({"nom": "faux", "transport": "http", "url": "ftp://x"}, "http demande une url"),
        ({"nom": "faux", "transport": "stdio", "commande": "x", "secret": "sk-abc123"}, "jamais sa valeur"),
        ({"nom": "faux", "transport": "stdio", "commande": "x", "outils": "lire"}, "listes de textes"),
        ({"nom": "faux", "transport": "stdio", "commande": "x", "jeton": "abc"}, "clés inconnues jeton"),
    ],
)
def test_declaration_fausse_ecartee(table: dict[str, Any], attendu: str, coffre: _Coffre) -> None:
    serveurs, erreurs = C.declares([table])
    assert serveurs == [] and len(erreurs) == 1 and attendu in erreurs[0]


def test_doublon_garde_le_premier(faux: Path, coffre: _Coffre) -> None:
    serveurs, erreurs = C.declares([_decl(faux), _decl(faux, outils=["envoyer_message"])])
    assert [s.outils for s in serveurs] == [("lire",)] and "deux fois" in erreurs[0]


# ── Ce que le SDK reçoit ─────────────────────────────────────────────────────────────────────────────────────────────
def test_serveur_qui_ne_peut_pas_marcher_est_ecarte(
    faux: Path, coffre: _Coffre, monkeypatch: pytest.MonkeyPatch
) -> None:
    tables = [
        _decl(faux),
        {"nom": "absent", "transport": "stdio", "commande": "/nulle/part/serveur-mcp", "outils": ["x"]},
        _decl(faux, nom="secret", secret="JARVIS_MCP_FAUX"),
    ]
    monkeypatch.setattr(config, "serveurs_mcp_ecrits", lambda: tables)
    assert set(C.serveurs_mcp()) == {"faux"}
    assert C.outils_permis() == ["mcp__faux__lire"]
    etat = {s["nom"]: s for s in C.etat()["serveurs"]}
    assert etat["absent"]["raison"].startswith("programme introuvable") and not etat["absent"]["utilisable"]
    assert etat["secret"]["raison"] == "secret JARVIS_MCP_FAUX absent"


def test_secret_par_son_nom(faux: Path, coffre: _Coffre, monkeypatch: pytest.MonkeyPatch) -> None:
    coffre.valeurs["JARVIS_MCP_FAUX"] = "valeur-de-test"
    tables = [
        _decl(faux, secret="JARVIS_MCP_FAUX", variable="FAUX_TOKEN"),
        {"nom": "web", "transport": "http", "url": "https://exemple.invalid/mcp", "secret": "JARVIS_MCP_FAUX"},
    ]
    monkeypatch.setattr(config, "serveurs_mcp_ecrits", lambda: tables)
    sdk = C.serveurs_mcp()
    assert sdk["faux"]["env"] == {"FAUX_TOKEN": "valeur-de-test"}
    assert sdk["web"]["headers"] == {"Authorization": "Bearer valeur-de-test"}
    assert "valeur-de-test" not in repr(C.etat())  # la page Paramètres ne voit que le nom


def test_choix_par_noms(faux: Path, coffre: _Coffre, monkeypatch: pytest.MonkeyPatch) -> None:
    tables = [_decl(faux), _decl(faux, nom="autre", outils=["envoyer_message"])]
    monkeypatch.setattr(config, "serveurs_mcp_ecrits", lambda: tables)
    assert set(C.serveurs_mcp(None)) == {"faux", "autre"}
    assert set(C.serveurs_mcp(["autre", "inconnu"])) == {"autre"}
    assert C.outils_permis(["autre"]) == ["mcp__autre__envoyer_message"]
    assert C.serveurs_mcp([]) == {}


def test_configuration_illisible_ne_leve_pas(monkeypatch: pytest.MonkeyPatch) -> None:
    def casse() -> list[dict[str, Any]]:
        raise RuntimeError("fichier cassé")

    monkeypatch.setattr(config, "serveurs_mcp_ecrits", casse)
    assert C.serveurs_mcp() == {} and C.outils_permis() == []


# ── La sonde, contre un faux serveur stdio ───────────────────────────────────────────────────────────────────────────
def test_sonde_liste_les_outils_du_faux_serveur(faux: Path, coffre: _Coffre) -> None:
    r = asyncio.run(C.sonder("faux", tables=[_decl(faux, outils=["lire", "effacer_tout"])]))
    assert r["ok"] is True and sorted(r["outils"]) == ["envoyer_message", "lire"]
    assert r["absents"] == ["effacer_tout"]


def test_serveur_en_panne_rendu_comme_erreur(tmp_path: Path, coffre: _Coffre) -> None:
    casse = tmp_path / "casse.py"
    casse.write_text("import sys\nsys.exit(3)\n", encoding="utf-8")
    muet = tmp_path / "muet.py"
    muet.write_text("import time\ntime.sleep(30)\n", encoding="utf-8")
    r = asyncio.run(C.sonder("faux", tables=[_decl(casse)], delai=10))
    assert r["ok"] is False and r["detail"].startswith("en panne")
    r = asyncio.run(C.sonder("faux", tables=[_decl(muet)], delai=1))
    assert r == {**r, "ok": False, "detail": "délai dépassé"}
    r = asyncio.run(C.sonder("inconnu", tables=[]))
    assert r["ok"] is False and "pas déclaré" in r["detail"]


# ── Les options du cerveau ───────────────────────────────────────────────────────────────────────────────────────────
def test_options_du_cerveau(faux: Path, coffre: _Coffre, monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis_core.socle.moteur import agent_sdk

    monkeypatch.setattr(config, "serveurs_mcp_ecrits", lambda: [])
    sans = agent_sdk.AgentBrain()._options("consigne")
    assert "faux" not in sans.mcp_servers and not any(t.startswith("mcp__faux__") for t in sans.allowed_tools)
    monkeypatch.setattr(config, "serveurs_mcp_ecrits", lambda: [_decl(faux)])
    avec = agent_sdk.AgentBrain()._options("consigne")
    assert avec.mcp_servers["faux"]["command"] == sys.executable
    assert "mcp__faux__lire" in avec.allowed_tools and "mcp__faux__envoyer_message" not in avec.allowed_tools
    assert set(avec.mcp_servers) - {"faux"} == set(sans.mcp_servers)  # les serveurs de Jarvis restent les mêmes

    def casse(_noms: list[str] | None = None) -> dict[str, Any]:
        raise RuntimeError("panne")

    monkeypatch.setattr(C, "serveurs_mcp", casse)
    assert agent_sdk._serveurs_exterieurs() == {}  # une panne ne fait pas tomber le cerveau


# ── La garde unique ──────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.fixture
def etat() -> G.Etat:
    return G.Etat()


def test_les_serveurs_de_jarvis_ne_sont_pas_exterieurs() -> None:
    assert G.serveur_externe("mcp__faux__lire") == "faux"
    for d in M.DESTINATIONS:
        assert G.serveur_externe(f"mcp__{d}__x") == ""
    assert G.serveur_externe(G.PALAIS) == "" and G.serveur_externe("WebSearch") == ""


def test_homonyme_d_un_outil_de_jarvis_n_herite_pas_de_son_niveau(etat: G.Etat) -> None:
    """« notify » de Jarvis est une lecture ; « notify » d'un serveur extérieur est au moins une action."""
    lecture = next(o.nom for m in M.modules() for o in m.outils if o.risque == M.LECTURE and not G.ecrit(o.nom))
    assert G.niveau_appel(lecture) == M.LECTURE
    assert G.niveau_appel(f"mcp__faux__{lecture}") == M.ACTION
    v = G.decider(f"mcp__faux__{lecture}", {}, G.VOIX, etat)
    assert (v.decision, v.niveau) == (G.AUTORISER, M.ACTION)


@pytest.mark.parametrize(
    "nom",
    ["send_message", "sendMessage", "createIssue", "delete_page", "supprimer_note", "envoyer", "write_file", "update"],
)
def test_outil_exterieur_qui_ecrit_demande_l_accord(nom: str, etat: G.Etat) -> None:
    outil = f"mcp__faux__{nom}"
    assert G.niveau_appel(outil) == M.OWNER_GATE
    v = G.decider(outil, {}, G.VOIX, etat)
    assert v.refuse and v.niveau == M.OWNER_GATE
    assert v.raison == G.TEXTE_EXTERNE_ACCORD.format(outil=nom, serveur="faux")
    assert G.decider(outil, {}, G.VOIX, G.Etat(accord=True)).decision == G.AUTORISER


@pytest.mark.parametrize("nom", ["search", "get_page", "list_files", "lire", "fetch"])
def test_outil_exterieur_de_lecture_reste_une_action(nom: str, etat: G.Etat) -> None:
    assert not G.ecrit(nom) and G.niveau_appel(f"mcp__faux__{nom}") == M.ACTION
    for origine in (G.VOIX, G.LOCAL, G.APPAREIL, G.DISTANT):
        assert G.decider(f"mcp__faux__{nom}", {}, origine, etat).decision == G.AUTORISER


@pytest.mark.parametrize("origine", [G.PLANIFIE, G.IA])
def test_routine_et_autre_ia_n_utilisent_pas_les_outils_exterieurs(origine: str, etat: G.Etat) -> None:
    for nom in ("search", "send_message"):
        assert G.decider(f"mcp__faux__{nom}", {}, origine, G.Etat(accord=True)).refuse


def test_crochet_preToolUse_refuse_l_outil_exterieur_qui_ecrit() -> None:
    G.reset()
    sortie = asyncio.run(G.crochet()({"tool_name": "mcp__faux__send_message", "tool_input": {}}, None, None))
    assert sortie["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert asyncio.run(G.crochet()({"tool_name": "mcp__faux__search", "tool_input": {}}, None, None)) == {}
