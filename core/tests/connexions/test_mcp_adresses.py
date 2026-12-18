"""La vérification des adresses des serveurs MCP http (`connexions/mcp/adresses.py`) :

- https obligatoire, http seulement vers 127.0.0.1/localhost écrit tel quel (refusé dès la déclaration) ;
- un réseau privé (écrit ou obtenu en résolvant le nom) est refusé, sauf s'il est listé dans `[mcp] reseaux_permis` ;
- le serveur refusé est écarté de ce que reçoit le SDK, la page Paramètres en dit la raison ;
- l'OAuth ne suit aucune redirection (vers un autre hôte ou non).
"""

from __future__ import annotations

import http.server
import sys
import threading
from pathlib import Path
from typing import Any

import pytest

CORE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(CORE))

from jarvis_core import cli  # noqa: E402
from jarvis_core.connexions.mcp import adresses as A  # noqa: E402
from jarvis_core.connexions.mcp import client as C  # noqa: E402
from jarvis_core.connexions.mcp import oauth as O  # noqa: E402
from jarvis_core.socle.config import config, secrets  # noqa: E402

LAN = A.reseaux(["192.168.1.0/24"])[0]


@pytest.mark.parametrize(
    ("url", "permis", "dns", "attendu"),
    [
        ("https://mcp.exemple.fr/mcp", [], [], ""),
        ("https://mcp.exemple.fr/mcp", [], ["93.184.216.34"], ""),
        ("http://127.0.0.1:8090/mcp", [], [], ""),
        ("http://localhost:8090/mcp", [], [], ""),
        ("http://[::1]:8090/mcp", [], [], ""),
        ("http://mcp.exemple.fr/mcp", [], [], "https obligatoire"),
        ("http://192.168.1.5/mcp", LAN, [], "https obligatoire"),  # listé, mais http hors boucle locale
        ("https://192.168.1.5/mcp", [], [], "réseau privé"),
        ("https://192.168.1.5/mcp", LAN, [], ""),
        ("https://10.0.0.5/mcp", LAN, [], "réseau privé"),
        ("https://169.254.169.254/mcp", [], [], "réseau privé"),
        ("https://127.0.0.2/mcp", [], [], "réseau privé"),  # boucle locale pas écrite telle quelle
        ("https://nas.local/mcp", [], ["192.168.1.9"], "réseau privé"),
        ("https://nas.local/mcp", LAN, ["192.168.1.9"], ""),
        ("https://piege.exemple.fr/mcp", [], ["127.0.0.1"], "réseau privé"),  # un nom qui pointe vers la machine
        ("https://piege.exemple.fr/mcp", [], ["93.184.216.34", "10.1.1.1"], "réseau privé"),
    ],
)
def test_verifier(url: str, permis: list[Any], dns: list[str], attendu: str) -> None:
    r = A.verifier(url, permis, resoudre=lambda _h: dns)
    assert (attendu in r and r) if attendu else r == ""


# Brique B9 du moteur : les façons d'écrire une adresse interne pour qu'elle ne se voie pas. Aucun réseau ici, et
# aucun résolveur (conftest le remplace par une table vide) : une adresse écrite en chiffres est convertie par le code.
DEGUISEES = [
    "https://2130706433/mcp",  # 127.0.0.1 en décimal
    "https://0x7f000001/mcp",  # en hexadécimal
    "https://0177.0.0.1/mcp",  # en octal
    "https://127.1/mcp",  # en abrégé
    "https://[::ffff:127.0.0.1]/mcp",  # IPv4 mappée dans une IPv6
    "https://[::ffff:192.168.1.10]/mcp",
    "https://[64:ff9b::7f00:1]/mcp",  # NAT64
    "https://[2002:c0a8:10a::1]/mcp",  # 6to4 vers 192.168.1.10
    "https://[2001:0:4136:e378:8000:63bf:3fff:fdd2]/mcp",  # Teredo
    "https://[fd00::1]/mcp",  # IPv6 locale unique
    "https://[fe80::1]/mcp",  # IPv6 lien-local
    "https://0.0.0.0/mcp",
    "https://100.64.0.1/mcp",  # plage partagée des opérateurs (celle de Tailscale) : passait avant B9
    "https://100.127.255.254/mcp",
    "https://192.0.2.7/mcp",  # plage de documentation
    "https://198.18.0.1/mcp",  # plage d'essai
]


@pytest.mark.parametrize("url", DEGUISEES)
def test_adresse_deguisee_refusee(url: str) -> None:
    assert "réseau privé" in A.verifier(url, [])


@pytest.mark.parametrize("url", ["https://1.1.1.1/mcp", "https://[2606:4700:4700::1111]/mcp"])
def test_adresse_publique_toujours_permise(url: str) -> None:
    assert A.verifier(url, []) == ""


@pytest.mark.parametrize("hote", ["exemple.fr", "1password.com", "0x.exemple.fr", "127.0.0.1.exemple.fr", "a1b2"])
def test_un_vrai_nom_n_est_pas_une_adresse_en_chiffres(hote: str) -> None:
    assert A._ipv4_en_chiffres(hote) is None
    assert A.verifier(f"https://{hote}/mcp", []) == ""


def test_plage_partagee_permise_si_listee() -> None:
    """Un serveur MCP joint par Tailscale : refusé d'office, permis une fois sa plage listée par samir."""
    tailscale = A.reseaux(["100.64.0.0/10"])[0]
    assert A.verifier("https://100.101.102.103/mcp", tailscale) == ""
    assert A.verifier("https://noeud.exemple.ts/mcp", tailscale, resoudre=lambda _h: ["100.101.102.103"]) == ""
    assert "réseau privé" in A.verifier("https://noeud.exemple.ts/mcp", [], resoudre=lambda _h: ["100.101.102.103"])


def test_reseaux_permis_lus_dans_jarvis_toml(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    p = tmp_path / "jarvis.toml"
    monkeypatch.setenv("JARVIS_CONFIG", str(p))
    assert A.reseaux_config() == []  # aucun par défaut
    p.write_text(
        '[mcp]\nreseaux_permis = ["192.168.1.0/24", "pas-un-reseau"]\n\n'
        '[[mcp.serveur]]\nnom = "nas"\ntransport = "http"\nurl = "https://192.168.1.5/mcp"\n',
        encoding="utf-8",
    )
    assert [str(n) for n in A.reseaux_config()] == ["192.168.1.0/24"]
    assert [s["nom"] for s in config.serveurs_mcp_ecrits()] == ["nas"]
    assert cli.valider_fichier(p) == ["mcp : réseau permis invalide « pas-un-reseau »"]


def test_serveur_refuse_ecarte(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(secrets, "coffre", lambda: type("V", (), {"lire": lambda self, n: None})())
    tables = [
        {"nom": "nas", "transport": "http", "url": "https://192.168.1.5/mcp"},
        {"nom": "local", "transport": "http", "url": "http://127.0.0.1:8090/mcp"},
    ]
    monkeypatch.setattr(config, "serveurs_mcp_ecrits", lambda: tables)
    monkeypatch.setattr(config, "reseaux_mcp_permis", lambda: [])
    assert set(C.serveurs_mcp()) == {"local"}
    etat = {s["nom"]: s for s in C.etat()["serveurs"]}
    assert not etat["nas"]["utilisable"] and "réseau privé" in etat["nas"]["raison"]
    monkeypatch.setattr(config, "reseaux_mcp_permis", lambda: ["192.168.1.0/24"])
    assert set(C.serveurs_mcp()) == {"nas", "local"}


def test_http_hors_boucle_locale_refuse_des_la_declaration() -> None:
    _, erreurs = C.declares([{"nom": "web", "transport": "http", "url": "http://mcp.exemple.fr/mcp"}])
    assert "https obligatoire" in erreurs[0]


def test_oauth_ne_suit_aucune_redirection() -> None:
    class G(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(302)
            self.send_header("Location", "http://localhost:9/ailleurs")
            self.end_headers()

        def log_message(self, *a: Any) -> None:
            return

    s = http.server.HTTPServer(("127.0.0.1", 0), G)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        r = O.requete("GET", f"http://127.0.0.1:{s.server_address[1]}/.well-known/oauth-authorization-server")
        assert r.statut == 302
        with pytest.raises(O.ErreurOAuth, match="introuvables"):
            O.metadonnees(f"http://127.0.0.1:{s.server_address[1]}")
    finally:
        s.shutdown()
        s.server_close()
