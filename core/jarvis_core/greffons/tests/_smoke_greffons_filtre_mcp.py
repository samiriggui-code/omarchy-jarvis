"""Greffons, tâche 2 : le client MCP n'utilise un serveur greffé que si son greffon est allumé ; un bloc écrit à la
main, sans greffon du même nom, reste utilisé comme avant.

    cd core && .venv/bin/python -m jarvis_core.tests greffons_filtre_mcp
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="jarvis-greffons-"))
os.environ["HOME"] = str(TMP)
os.environ["JARVIS_CONFIG"] = str(TMP / "jarvis.toml")

from jarvis_core.connexions.mcp import client  # noqa: E402
from jarvis_core.socle.config import config  # noqa: E402


def bloc(nom: str, outil: str) -> dict:
    return {"nom": nom, "transport": "stdio", "commande": "/bin/true", "outils": [outil]}


def test_a_bloc_sans_greffon_reste_utilise() -> None:
    config.ecrire_serveur_mcp(bloc("main", "a"))
    assert "main" in client.serveurs_mcp()
    assert "mcp__main__a" in client.outils_permis()
    assert {s["nom"]: s["greffon"] for s in client.etat()["serveurs"]}["main"] == ""


def test_b_greffon_coupe_ecarte_allume_garde() -> None:
    config.ecrire_serveur_mcp(bloc("greffe", "b"))
    config.ecrire_greffon("greffe", False)
    assert "greffe" not in client.serveurs_mcp() and "mcp__greffe__b" not in client.outils_permis()
    assert "main" in client.serveurs_mcp()
    assert {s["nom"]: s["greffon"] for s in client.etat()["serveurs"]}["greffe"] == "coupé"
    config.ecrire_greffon("greffe", True)
    assert "greffe" in client.serveurs_mcp() and "mcp__greffe__b" in client.outils_permis()
    assert {s["nom"]: s["greffon"] for s in client.etat()["serveurs"]}["greffe"] == "allumé"


def main() -> None:
    print("greffons — filtre du client MCP")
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
