"""Les rubriques de la page Paramètres « dans le sens d'Octop » : `surfaces/reglages_lecture.py`, servies par le VRAI
serveur des Paramètres (`reglages_http.demarrer(0)`, un port libre de 127.0.0.1) sur un jarvis.toml factice.

- /experts, /experts/<id>, /equipes, /foyer, /mcp, /automatisations répondent à l'interface, et à elle seule (même
  contrôle d'origine et d'hôte que les routes existantes) ;
- l'avatar n'est servi que pour un expert connu : aucun chemin libre ;
- POST /experts/<id> exige le jeton de session, écrit `[experts]` de jarvis.toml, et la délégation l'honore ;
- aucune valeur de secret ne sort, même pour un serveur MCP déclaré avec son jeton (factice) ;
- le catalogue rend ses 25 fiches avec leur offre gratuite et « comment le brancher » ;
- le foyer ne dit que des rôles : aucune personne, aucune donnée de voix ni de visage.
Aucun service démarré à part ce serveur local, aucun réseau, aucun vrai systemctl.
"""

from __future__ import annotations

import http.client
import json
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from jarvis_core.agents import chargeur as C
from jarvis_core.agents import delegation as D
from jarvis_core.agents import roles as R
from jarvis_core.automatisation import modele as A
from jarvis_core.automatisation import sources as S
from jarvis_core.connexions.mcp import client as MC
from jarvis_core.socle.securite import garde as G
from jarvis_core.surfaces import reglages_http as H
from jarvis_core.surfaces import reglages_lecture as L
from jarvis_core.surfaces.uiproxy import UI_ORIGINS

SECRET_FACTICE = "valeur-secrete-de-test-0123456789"


@pytest.fixture
def serveur(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[int]:
    toml = tmp_path / "jarvis.toml"
    toml.write_text("", encoding="utf-8")
    monkeypatch.setenv("JARVIS_CONFIG", str(toml))
    monkeypatch.setenv("JARVIS_AUTOMATISATIONS_DIR", str(tmp_path / "auto"))
    monkeypatch.setattr(S, "depuis_routines", lambda: [])
    monkeypatch.setattr(S, "depuis_minuteurs", lambda: [])

    async def faux_systemctl(*argv: str) -> tuple[int, str]:
        return 0, "[]"

    monkeypatch.setattr(S, "lancer_cmd", faux_systemctl)
    monkeypatch.setattr(MC, "_secret", lambda nom: SECRET_FACTICE)
    L.oublier()
    G.inscrire_experts({})
    srv = H.demarrer(0)
    yield srv.server_address[1]
    srv.shutdown()
    srv.server_close()
    G.inscrire_experts({})
    L.oublier()


def appel(
    port: int, methode: str, chemin: str, corps: Any = None, entetes: dict[str, str] | None = None
) -> tuple[int, bytes, str]:
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    h = {"Host": f"127.0.0.1:{port}", "Origin": UI_ORIGINS[0], **(entetes or {})}
    brut = None
    if corps is not None:
        brut = json.dumps(corps).encode()
        h["Content-Type"] = "application/json"
    c.request(methode, chemin, body=brut, headers=h)
    r = c.getresponse()
    return r.status, r.read(), r.getheader("Content-Type") or ""


def lire(port: int, chemin: str) -> Any:
    code, brut, _ = appel(port, "GET", chemin)
    assert code == 200, (chemin, code, brut[:200])
    return json.loads(brut)


# ── Lecture, à l'interface seulement ─────────────────────────────────────────────────────────────────────────────────
ROUTES = ("/experts", "/experts/dev", "/equipes", "/foyer", "/mcp", "/automatisations")


@pytest.mark.parametrize("chemin", ROUTES)
def test_origine_etrangere_refusee(serveur: int, chemin: str) -> None:
    assert appel(serveur, "GET", chemin, entetes={"Origin": "https://exemple.com"})[0] == 403
    assert appel(serveur, "GET", chemin, entetes={"Host": "jarvis.exemple.com"})[0] == 403
    assert appel(serveur, "GET", chemin, entetes={"Sec-Fetch-Site": "cross-site"})[0] == 403


def test_experts(serveur: int) -> None:
    b = C.charger()
    v = lire(serveur, "/experts")
    assert v["general"] is False and v["coordinateur"] == C.COORDINATEUR
    assert [e["id"] for e in v["experts"]] == list(b.experts)
    dev = next(e for e in v["experts"] if e["id"] == "dev")
    assert dev["actif"] is True and dev["genre"] == b.experts["dev"].genre
    assert dev["personnalite"]["code"] == b.experts["dev"].personnalite
    assert dev["outils"] == list(b.experts["dev"].outils) and "atelier" in dev["equipes"]
    assert {m["nom"] for m in dev["mcp"]} == set(b.experts["dev"].mcp)
    assert all(m["etat"] == "non branché" for m in dev["mcp"])  # rien de déclaré dans ce jarvis.toml
    assert "soul" not in dev
    fiche = lire(serveur, "/experts/dev")
    assert fiche["soul"] == b.experts["dev"].soul and fiche["personnalite"]["reponse"]
    assert appel(serveur, "GET", "/experts/inconnu")[0] == 404


def test_avatar_sans_chemin_libre(serveur: int) -> None:
    b = C.charger()
    code, brut, typ = appel(serveur, "GET", "/experts/dev/avatar.png")
    chemin = b.experts["dev"].avatar_chemin()
    assert chemin is not None and code == 200 and typ == "image/png" and brut == chemin.read_bytes()
    for faux in (
        "/experts/inconnu/avatar.png",
        "/experts/../dev/avatar.png",
        "/experts/dev/../../SOUL.md",
        "/experts/dev/SOUL.md",
        "/experts/%2e%2e/avatar.png",
    ):
        assert appel(serveur, "GET", faux)[0] == 404, faux


def test_equipes(serveur: int) -> None:
    b = C.charger()
    v = lire(serveur, "/equipes")
    assert {q["id"] for q in v["equipes"]} == set(b.equipes)
    for q in v["equipes"]:
        assert q["coordinateur"] == C.COORDINATEUR
        assert [m["id"] for m in q["membres"]] == [*b.equipes[q["id"]].membres, *b.equipes[q["id"]].personnages]
    education = next(q for q in v["equipes"] if q["id"] == "education")
    assert [m["id"] for m in education["membres"] if m["pilote"]] == ["eve"] and all(m["persona"] for m in education["membres"])


def test_basculer_un_expert(serveur: int, tmp_path: Path) -> None:
    # Sans jeton : refusé, rien d'écrit.
    assert appel(serveur, "POST", "/experts/dev", {"actif": False})[0] == 403
    jeton = {"X-Jarvis-Jeton": H.jeton()}
    assert appel(serveur, "POST", "/experts/inconnu", {"actif": False}, jeton)[0] == 404
    assert appel(serveur, "POST", "/experts/dev", {"actif": "non"}, jeton)[0] == 400
    code, brut, _ = appel(serveur, "POST", "/experts/dev", {"actif": False}, jeton)
    assert code == 200 and json.loads(brut)["actif"] is False
    assert tomllib.loads((tmp_path / "jarvis.toml").read_text(encoding="utf-8"))["experts"] == {"dev": False}
    assert next(e for e in lire(serveur, "/experts")["experts"] if e["id"] == "dev")["actif"] is False
    # La délégation l'honore : l'expert coupé n'est plus offert, les autres oui.
    from jarvis_core.brain.omarchy_tools import allowed_tool_names

    defs = D.definitions(["WebSearch", "WebFetch", *allowed_tool_names()])
    assert "dev" not in defs and defs
    assert appel(serveur, "POST", "/experts/dev", {"actif": True}, jeton)[0] == 200
    assert "dev" in D.definitions(["WebSearch", "WebFetch", *allowed_tool_names()])


def test_valider_experts_dans_jarvis_toml(tmp_path: Path) -> None:
    from jarvis_core.cli import valider_fichier

    p = tmp_path / "j.toml"
    p.write_text('[experts]\ndev = false\ninconnu = true\nseo = "oui"\n', encoding="utf-8")
    erreurs = valider_fichier(p)
    assert any("experts.inconnu" in e for e in erreurs) and any("experts.seo" in e for e in erreurs)
    assert not any("experts.dev" in e for e in erreurs)


# ── MCP : déclarés et catalogue, jamais un secret ────────────────────────────────────────────────────────────────────
def test_mcp_et_aucun_secret(serveur: int, tmp_path: Path) -> None:
    (tmp_path / "jarvis.toml").write_text(
        '[[mcp.serveur]]\nnom = "github"\ntransport = "http"\nurl = "https://api.githubcopilot.com/mcp/"\n'
        'secret = "GITHUB_MCP_JETON"\noutils = ["get_me"]\n',
        encoding="utf-8",
    )
    L.oublier()
    v = lire(serveur, "/mcp")
    serveurs, _, a_creer = MC.catalogue()
    assert len(v["catalogue"]) == len(serveurs) == 25 and v["a_creer"] == a_creer
    for f in v["catalogue"]:
        assert (
            f["offre"] and f["palier"].startswith("Palier") and f["etapes"] and f["bloc"].startswith("[[mcp.serveur]]")
        )
        assert tomllib.loads(f["bloc"])["mcp"]["serveur"][0]["nom"] == f["nom"]  # le bloc se recopie tel quel
    github = next(f for f in v["catalogue"] if f["nom"] == "github")
    assert github["etat"] == "branché" and "dev" in github["experts"]
    assert [d["nom"] for d in v["declares"]] == ["github"] and v["declares"][0]["utilisable"] is True
    dev = next(e for e in lire(serveur, "/experts")["experts"] if e["id"] == "dev")
    assert next(m for m in dev["mcp"] if m["nom"] == "github")["etat"] == "branché"
    for chemin in (*ROUTES, "/connexions"):
        assert SECRET_FACTICE.encode() not in appel(serveur, "GET", chemin)[1], chemin


def test_fiches_catalogue() -> None:
    fiches = L.fiches_catalogue(MC.CATALOGUE.read_text(encoding="utf-8"))
    assert {s.nom for s in MC.catalogue()[0]} == set(fiches)
    assert fiches["vercel"]["pour"] == ["dev"] and "Hobby" in fiches["vercel"]["offre"]
    assert all("Pour :" not in f["offre"] for f in fiches.values())


# ── Automatisations : une liste, en lecture ──────────────────────────────────────────────────────────────────────────
def test_automatisations(serveur: int) -> None:
    a = A.Automatisation(
        id=A.nouvel_id(),
        declencheur="cron:0 7 * * 1-5",
        action=A.Action(A.PHRASE, texte="la météo"),
        destination=A.NOTIFICATION,
        nom="météo du matin",
    )
    A.valider(a)
    A.sauver({a.id: a})
    v = lire(serveur, "/automatisations")
    assert v["general"] is False and v["pause"]
    [x] = [
        y for y in v["liste"] if y["source"] != A.PERSONA
    ]  # les rituels proposés des personas : test_reglages_personas
    assert x["id"] == a.id and x["source"] == A.AUTOMATISATIONS and x["nom"] == "météo du matin"
    assert x["destination"] == A.NOTIFICATION and x["prochaine"] and x["quand"] and x["pause"] is True


# ── Foyer : des rôles, personne ──────────────────────────────────────────────────────────────────────────────────────
def test_foyer(serveur: int) -> None:
    v = lire(serveur, "/foyer")
    assert [r["id"] for r in v["roles"]] == list(R.ROLES)
    assert [r["libelle"] for r in v["roles"]] == [R.LIBELLES[r] for r in R.ROLES]
    assert all(set(r) == {"id", "libelle", "reconnu", "droits", "compte", "permissions"} for r in v["roles"])
    brut = json.dumps(v).lower()
    assert not any(x in brut for x in ("biometr", "embedding", "display_name", "birth", "prenom"))


# ── Connexions : la sonde, derrière le jeton ─────────────────────────────────────────────────────────────────────────
def test_connexions(serveur: int) -> None:
    v = lire(serveur, "/connexions")["connexions"]
    assert v and all(isinstance(c["sondes"], int) for c in v)
    assert appel(serveur, "POST", "/connexions/mcp/tester", {})[0] == 403
    jeton = {"X-Jarvis-Jeton": H.jeton()}
    assert appel(serveur, "POST", "/connexions/inconnue/tester", {}, jeton)[0] == 404
    code, brut, _ = appel(serveur, "POST", "/connexions/mcp/tester", {}, jeton)
    assert code == 200 and json.loads(brut)["sante"]["connexion"] == "mcp"
