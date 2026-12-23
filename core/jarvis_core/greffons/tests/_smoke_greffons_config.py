"""Greffons, tâche 1 : la section `[greffons]` de jarvis.toml et l'écriture des blocs `[[mcp.serveur]]`.

HOME et JARVIS_CONFIG dans un dossier temporaire, posés avant tout import du Core.

    cd core && .venv/bin/python -m jarvis_core.tests greffons_config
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


def verifier_mcp(table: dict) -> str:
    return client.valider(table)[1]


def test_absent_veut_dire_non_installe() -> None:
    assert config.greffons_ecrits() == {}
    assert config.ecrire_greffon("notion", False) is True
    assert config.greffons_ecrits() == {"notion": False}
    assert config.ecrire_greffon("notion", False) is False
    assert config.ecrire_greffon("notion", True) is True
    assert config.ecrire_greffon("notion", None) is True
    assert "notion" not in config.greffons_ecrits()
    assert config.ecrire_greffon("notion", None) is False


def test_nom_invalide_refuse() -> None:
    for nom in ("Notion", "1x", "a b", "x" * 41):
        try:
            config.ecrire_greffon(nom, True)
        except config.Invalide:
            continue
        raise AssertionError(nom)


def test_bloc_mcp_ecrit_puis_retire_commentaires_gardes() -> None:
    config.chemin().write_text("# garde-moi\n[modules]\nmonde = true\n", encoding="utf-8")
    t = {"nom": "essai", "transport": "http", "url": "https://exemple.fr/mcp", "outils": ["lire"]}
    assert config.ecrire_serveur_mcp(t, verifier=verifier_mcp) is True
    assert config.ecrire_serveur_mcp(t, verifier=verifier_mcp) is False
    assert [s["nom"] for s in config.serveurs_mcp_ecrits()] == ["essai"]
    assert "# garde-moi" in config.chemin().read_text(encoding="utf-8")
    assert config.retirer_serveur_mcp("essai") is True
    assert config.retirer_serveur_mcp("essai") is False
    assert config.serveurs_mcp_ecrits() == []
    assert config.module_actif("monde") is True


def test_bloc_mcp_invalide_refuse() -> None:
    try:
        config.ecrire_serveur_mcp({"nom": "x", "transport": "pigeon"}, verifier=verifier_mcp)
    except config.Invalide:
        assert config.serveurs_mcp_ecrits() == []
        return
    raise AssertionError("bloc invalide écrit")


def test_verifier_accepte_la_section() -> None:
    from jarvis_core import cli

    config.ecrire_greffon("notion", True)
    assert not [e for e in cli.valider_fichier(config.chemin()) if "greffons" in e]
    config.chemin().write_text("[greffons]\nnotion = \"oui\"\n", encoding="utf-8")
    assert [e for e in cli.valider_fichier(config.chemin()) if "greffons.notion" in e]


def main() -> None:
    print("greffons — section [greffons] et blocs MCP")
    for nom, f in sorted(globals().items()):
        if nom.startswith("test_") and callable(f):
            f()
            print(f"  ✓ {nom[5:].replace('_', ' ')}")
    print("OK")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as exc:
        print(f"ÉCHEC : {exc}")
        sys.exit(1)
