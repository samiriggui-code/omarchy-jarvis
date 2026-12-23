"""Greffons, tâche 5 : installer un serveur MCP du catalogue (bloc recopié tel quel, coupé), adopter un bloc écrit à la
main, sonder le serveur, désinstaller.

Un catalogue MCP de test avec une fiche stdio qui lance un vrai petit serveur MCP local (outil `lire`) : sans réseau.

    cd core && .venv/bin/python -m jarvis_core.tests greffons_mcp
"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="jarvis-greffons-"))
os.environ["HOME"] = str(TMP)
os.environ["JARVIS_CONFIG"] = str(TMP / "jarvis.toml")
os.environ["JARVIS_SECRETS_FICHIER"] = "1"

from jarvis_core.connexions.mcp import client  # noqa: E402
from jarvis_core.greffons import mcp  # noqa: E402
from jarvis_core.greffons.catalogue import MCP, Greffon  # noqa: E402
from jarvis_core.socle.config import config  # noqa: E402

SERVEUR = TMP / "serveur.py"
SERVEUR.write_text(
    "from mcp.server.mcpserver import MCPServer\n\nserveur = MCPServer('essai')\n\n\n@serveur.tool()\n"
    "def lire(cle: str) -> str:\n    \"\"\"Lit une valeur.\"\"\"\n    return cle\n\n\nserveur.run()\n",
    encoding="utf-8",
)
CATALOGUE = TMP / "catalogue-mcp.toml"
CATALOGUE.write_text(
    f'[[mcp.serveur]]\nnom = "essai"\ndescription = "Essai"\ntransport = "stdio"\ncommande = "{sys.executable}"\n'
    f'arguments = ["{SERVEUR}"]\noutils = ["lire"]\n',
    encoding="utf-8",
)
client.CATALOGUE = CATALOGUE
FICHE = Greffon(nom="essai", sorte=MCP, titre="Essai", description="d", mcp="essai")


def test_a_installer_ecrit_le_bloc_coupe() -> None:
    ok, phrase = mcp.installer(FICHE)
    assert ok, phrase
    assert [s["nom"] for s in config.serveurs_mcp_ecrits()] == ["essai"]
    assert config.serveurs_mcp_ecrits()[0]["arguments"] == [str(SERVEUR)]
    assert config.greffons_ecrits() == {"essai": False} and "essai" not in client.serveurs_mcp()
    assert not mcp.a_connecter(FICHE)                           # stdio : pas de compte


def test_b_tester_rend_les_outils() -> None:
    r = asyncio.run(mcp.tester(FICHE))
    assert r["ok"] is True and "lire" in r["outils"], r


def test_c_allumer_puis_couper() -> None:
    assert mcp.allumer("essai")[0] and "essai" in client.serveurs_mcp()
    assert mcp.couper("essai")[0] and "essai" not in client.serveurs_mcp()


def test_d_desinstaller_retire_le_bloc() -> None:
    assert mcp.desinstaller(FICHE)[0]
    assert config.serveurs_mcp_ecrits() == [] and "essai" not in config.greffons_ecrits()


def test_e_adopter_un_bloc_ecrit_a_la_main() -> None:
    a_la_main = {"nom": "essai", "transport": "stdio", "commande": "/bin/true", "outils": ["autre"]}
    config.ecrire_serveur_mcp(a_la_main)
    assert "essai" in client.serveurs_mcp()                     # sans greffon : utilisé comme avant
    ok, phrase = mcp.installer(FICHE)
    assert ok and "adopt" in phrase
    assert config.serveurs_mcp_ecrits() == [a_la_main]
    assert config.greffons_ecrits() == {"essai": False}


def test_f_http_sans_compte_a_connecter() -> None:
    mcp.desinstaller(FICHE)
    config.ecrire_serveur_mcp({"nom": "essai", "transport": "http", "url": "https://exemple.fr/mcp",
                               "secret": "ESSAI_MCP_JETON", "outils": ["lire"]})
    mcp.installer(FICHE)
    assert mcp.a_connecter(FICHE)


def main() -> None:
    print("greffons — serveur MCP")
    for nom, f in sorted(globals().items()):
        if nom.startswith("test_") and callable(f):
            f()
            print(f"  ✓ {nom[7:].replace('_', ' ')}")
    print("OK")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as exc:
        print(f"ÉCHEC : {exc}")
        sys.exit(1)
