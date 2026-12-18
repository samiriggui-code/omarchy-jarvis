"""L'OAuth 2.1 des serveurs MCP distants (`connexions/mcp/oauth.py`) contre un FAUX serveur d'autorisation local.

- découverte : le 401 du serveur MCP nomme le document de la ressource protégée (RFC 9728), qui nomme l'émetteur ;
  métadonnées RFC 8414 ; enregistrement dynamique du client ; PKCE S256 vérifié par le faux serveur ;
- `jarvis mcp connecter <nom>` (vrai point d'entrée de la CLI) : le « navigateur » suit la page d'autorisation, le code
  revient sur le port local éphémère, le jeton va au trousseau sous MCP_<NOM>_OAUTH ;
- le client MCP envoie ce jeton (« Bearer ») à la place du secret ; il le rafraîchit tout seul quand il expire ;
- un `state` faux, un point d'un autre hôte ou en http hors de 127.0.0.1 sont refusés ; aucune redirection suivie ;
- l'authentification Basic (WordPress, mot de passe d'application).
"""

from __future__ import annotations

import base64
import hashlib
import http.server
import json
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

CORE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(CORE))

from jarvis_core import cli  # noqa: E402
from jarvis_core.connexions.mcp import client as C  # noqa: E402
from jarvis_core.connexions.mcp import oauth as O  # noqa: E402
from jarvis_core.socle.config import config, secrets  # noqa: E402


class _Coffre:
    nom = "coffre de test"

    def __init__(self) -> None:
        self.valeurs: dict[str, str] = {}

    def lire(self, nom: str) -> str | None:
        return self.valeurs.get(nom)

    def ecrire(self, nom: str, valeur: str) -> None:
        self.valeurs[nom] = valeur


@pytest.fixture
def coffre(monkeypatch: pytest.MonkeyPatch) -> _Coffre:
    c = _Coffre()
    monkeypatch.setattr(secrets, "coffre", lambda: c)
    for nom in secrets.NOMS:
        monkeypatch.delenv(nom, raising=False)
    return c


class FauxAS:
    """Serveur MCP + serveur d'autorisation sur 127.0.0.1 (http permis : boucle locale écrite telle quelle)."""

    def __init__(self) -> None:
        self.clients: dict[str, str] = {}  # client_id → redirect_uri
        self.codes: dict[str, str] = {}  # code → défi PKCE
        self.jetons_emis = 0
        self.duree = 3600
        self.refus_state = False
        fa = self

        class G(http.server.BaseHTTPRequestHandler):
            def _json(self, statut: int, data: Any, entetes: dict[str, str] | None = None) -> None:
                corps = json.dumps(data).encode()
                self.send_response(statut)
                self.send_header("Content-Type", "application/json")
                for k, v in (entetes or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(corps)

            def _corps(self) -> bytes:
                return self.rfile.read(int(self.headers.get("Content-Length") or 0))

            def do_GET(self) -> None:
                u = urllib.parse.urlparse(self.path)
                q = dict(urllib.parse.parse_qsl(u.query))
                if u.path == "/.well-known/oauth-protected-resource/mcp":
                    self._json(200, {"resource": fa.base + "/mcp", "authorization_servers": [fa.base + "/as"]})
                elif u.path == "/.well-known/oauth-authorization-server/as":
                    self._json(
                        200,
                        {
                            "issuer": fa.base + "/as",
                            "authorization_endpoint": fa.base + "/as/autoriser",
                            "token_endpoint": fa.base + "/as/jeton",
                            "registration_endpoint": fa.base + "/as/enregistrer",
                            "token_endpoint_auth_methods_supported": ["none"],
                        },
                    )
                elif u.path == "/as/autoriser":
                    assert q["code_challenge_method"] == "S256" and q["resource"] == fa.base + "/mcp"
                    assert fa.clients[q["client_id"]] == q["redirect_uri"]
                    code = f"code-{len(fa.codes)}"
                    fa.codes[code] = q["code_challenge"]
                    state = "faux" if fa.refus_state else q["state"]
                    self.send_response(302)
                    self.send_header("Location", f"{q['redirect_uri']}?code={code}&state={state}")
                    self.end_headers()
                else:
                    self._json(404, {})

            def do_POST(self) -> None:
                if self.path == "/mcp":
                    meta = f'Bearer resource_metadata="{fa.base}/.well-known/oauth-protected-resource/mcp"'
                    self._json(401, {}, {"WWW-Authenticate": meta})
                elif self.path == "/as/enregistrer":
                    d = json.loads(self._corps())
                    cid = f"client-{len(fa.clients)}"
                    fa.clients[cid] = d["redirect_uris"][0]
                    self._json(201, {"client_id": cid})
                elif self.path == "/as/jeton":
                    f = dict(urllib.parse.parse_qsl(self._corps().decode()))
                    if f["grant_type"] == "authorization_code":
                        defi = fa.codes.pop(f["code"])
                        calcul = hashlib.sha256(f["code_verifier"].encode()).digest()
                        if base64.urlsafe_b64encode(calcul).rstrip(b"=").decode() != defi:
                            self._json(400, {"error": "invalid_grant"})
                            return
                    elif f.get("refresh_token") != "rafraichir-1":
                        self._json(400, {"error": "invalid_grant"})
                        return
                    fa.jetons_emis += 1
                    reponse = {"access_token": f"acces-{fa.jetons_emis}", "expires_in": fa.duree}
                    if f["grant_type"] == "authorization_code":
                        reponse["refresh_token"] = "rafraichir-1"
                    self._json(200, reponse)
                else:
                    self._json(404, {})

            def log_message(self, *a: Any) -> None:
                return

        self.serveur = http.server.ThreadingHTTPServer(("127.0.0.1", 0), G)
        self.base = f"http://127.0.0.1:{self.serveur.server_address[1]}"
        threading.Thread(target=self.serveur.serve_forever, daemon=True).start()


@pytest.fixture
def fa() -> Iterator[FauxAS]:
    f = FauxAS()
    yield f
    f.serveur.shutdown()
    f.serveur.server_close()


def navigateur(url: str) -> None:
    """Le « navigateur » : la page d'autorisation répond 302 vers le port local ; on suit à la main."""
    try:
        urllib.request.build_opener(O._SansRedirection()).open(url, timeout=5)
    except urllib.error.HTTPError as e:
        urllib.request.urlopen(e.headers["Location"], timeout=5).read()


def _declarer(monkeypatch: pytest.MonkeyPatch, *tables: dict[str, Any]) -> None:
    monkeypatch.setattr(config, "serveurs_mcp_ecrits", lambda: list(tables))
    monkeypatch.setattr(cli, "preparer_config", lambda *a: None)


def test_pkce_s256() -> None:
    v, d = O.paire_pkce()
    assert O.defi_s256(v) == d and len(v) >= 43
    assert O.nom_secret("google-agenda") == "MCP_GOOGLE_AGENDA_OAUTH"


def test_decouverte(fa: FauxAS) -> None:
    d = O.decouvrir(fa.base + "/mcp")
    assert d["emetteur"] == fa.base + "/as" and d["ressource"] == fa.base + "/mcp"
    assert d["metadonnees"]["token_endpoint"] == fa.base + "/as/jeton"


def test_jarvis_mcp_connecter_puis_le_client_envoie_le_jeton(
    fa: FauxAS, coffre: _Coffre, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _declarer(
        monkeypatch, {"nom": "notion", "transport": "http", "url": fa.base + "/mcp", "secret": "NOTION_MCP_JETON"}
    )
    assert C.serveurs_mcp() == {}  # ni secret ni jeton : écarté
    monkeypatch.setattr(O.webbrowser, "open", navigateur)
    assert cli.main(["mcp", "connecter", "notion"]) == 0
    sortie = capsys.readouterr().out
    assert "MCP_NOTION_OAUTH" in sortie and "acces-1" not in sortie
    rangé = json.loads(coffre.valeurs["MCP_NOTION_OAUTH"])
    assert rangé["access_token"] == "acces-1" and rangé["refresh_token"] == "rafraichir-1"
    assert C.serveurs_mcp()["notion"]["headers"] == {"Authorization": "Bearer acces-1"}
    etat = C.etat()["serveurs"][0]
    assert etat["utilisable"] and etat["auth"] == "oauth" and "acces-1" not in repr(etat)


def test_rafraichi_tout_seul(fa: FauxAS, coffre: _Coffre, monkeypatch: pytest.MonkeyPatch) -> None:
    O.connecter("linear", fa.base + "/mcp", ouvrir=navigateur, afficher=lambda _: None)
    data = json.loads(coffre.valeurs["MCP_LINEAR_OAUTH"])
    data["expires_at"] = int(time.time()) + 10  # expire dans moins d'une minute
    coffre.ecrire("MCP_LINEAR_OAUTH", json.dumps(data))
    assert O.jeton("linear", rafraichir_si_besoin=False) is None  # la page Paramètres ne part pas sur le réseau
    assert O.present("linear")
    assert O.jeton("linear") == "acces-2"
    assert json.loads(coffre.valeurs["MCP_LINEAR_OAUTH"])["refresh_token"] == "rafraichir-1"  # gardé


def test_rafraichissement_refuse(fa: FauxAS, coffre: _Coffre) -> None:
    coffre.ecrire(
        "MCP_X_OAUTH",
        json.dumps(
            {
                "access_token": "vieux",
                "refresh_token": "mauvais",
                "expires_at": 1,
                "emetteur": fa.base + "/as",
                "token_endpoint": fa.base + "/as/jeton",
                "client_id": "c",
            }
        ),
    )
    assert O.jeton("x") is None


def test_state_faux_refuse(fa: FauxAS, coffre: _Coffre) -> None:
    fa.refus_state = True
    with pytest.raises(O.ErreurOAuth, match="state"):
        O.connecter("notion", fa.base + "/mcp", ouvrir=navigateur, afficher=lambda _: None)
    assert coffre.valeurs == {}


def test_delai_du_navigateur(fa: FauxAS, coffre: _Coffre) -> None:
    with pytest.raises(O.ErreurOAuth, match="délai"):
        O.connecter("notion", fa.base + "/mcp", ouvrir=lambda _: None, delai=0.2, afficher=lambda _: None)


@pytest.mark.parametrize(
    ("url", "emetteur", "attendu"),
    [
        ("http://exemple.fr/jeton", "http://exemple.fr", "https obligatoire"),
        ("https://10.0.0.2/jeton", "https://10.0.0.2", "réseau privé"),
        ("https://ailleurs.com/jeton", "https://auth.exemple.fr", "étranger"),
    ],
)
def test_points_refuses(url: str, emetteur: str, attendu: str) -> None:
    with pytest.raises(O.ErreurOAuth, match=attendu):
        O._point(url, emetteur, "token_endpoint")
    assert O.hote_permis("https://oauth.exemple.fr/t", "https://mcp.exemple.fr")


def test_cli_refuse_un_serveur_non_declare_ou_stdio(
    coffre: _Coffre, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _declarer(monkeypatch, {"nom": "outil", "transport": "stdio", "commande": sys.executable})
    assert cli.main(["mcp", "connecter", "absent"]) == 1
    assert cli.main(["mcp", "connecter", "outil"]) == 1
    assert "pas déclaré" in capsys.readouterr().err


def test_basic_pour_wordpress(coffre: _Coffre, monkeypatch: pytest.MonkeyPatch) -> None:
    coffre.valeurs["WORDPRESS_MCP_MOT_DE_PASSE"] = "abcd efgh"
    table = {
        "nom": "wordpress",
        "transport": "http",
        "url": "https://exemple.invalid/wp-json/mcp/x",
        "secret": "WORDPRESS_MCP_MOT_DE_PASSE",
        "auth": "basic",
        "utilisateur": "redaction",
    }
    _declarer(monkeypatch, table)
    attendu = "Basic " + base64.b64encode(b"redaction:abcd efgh").decode()
    assert C.serveurs_mcp()["wordpress"]["headers"] == {"Authorization": attendu}
    for faux, msg in [
        ({"auth": "basic", "utilisateur": ""}, "auth basic demande"),
        ({"auth": "jeton"}, "auth « jeton » inconnue"),
        ({"auth": "bearer", "utilisateur": "x"}, "utilisateur seulement"),
    ]:
        assert msg in C.declares([{**table, **faux}])[1][0]
