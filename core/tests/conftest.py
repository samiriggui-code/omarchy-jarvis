"""Réglages communs à tous les tests pytest du Core.

Aucun test ne part sur le réseau extérieur : la résolution des noms des serveurs MCP (`connexions/mcp/adresses.py`)
est remplacée par une table vide (un nom ne se résout pas, il n'est donc ni permis ni refusé pour son réseau). Un test
qui vérifie le refus d'un nom privé pose sa propre table.

Les tests ne lisent jamais le jarvis.toml de samir (~/.config/jarvis) : JARVIS_CONFIG pointe sur un fichier vide,
dans un dossier jetable (les _smoke_ lancés par test_smokes.py héritent de cet environnement). Sans ça, un réglage
allumé dans les Paramètres (ex. famille.programme_scolaire) changeait le résultat des tests.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if not os.environ.get("JARVIS_CONFIG"):
    _cfg = Path(tempfile.mkdtemp(prefix="jarvis-tests-config-")) / "jarvis.toml"
    _cfg.write_text("", encoding="utf-8")
    os.environ["JARVIS_CONFIG"] = str(_cfg)
# Aucun test ne pose de minuterie dans le vrai ~/.config/systemd/user (25 y traînaient le 22/12).
# Ni brief, ni consommation, ni mémoire du vrai Jarvis.
os.environ.setdefault("JARVIS_ETAT", tempfile.mkdtemp(prefix="jarvis-tests-etat-"))
os.environ.setdefault("JARVIS_MEMOIRE_INDEX", os.environ["JARVIS_ETAT"] + "/memoire.sqlite3")
os.environ.setdefault("JARVIS_OBSIDIAN_VAULT", os.environ["JARVIS_ETAT"] + "/coffre")      # 2 131 lignes « demo » dans le vrai coffre
os.makedirs(os.environ["JARVIS_OBSIDIAN_VAULT"], exist_ok=True)
os.environ.setdefault("JARVIS_ROUTINES_UNITES", tempfile.mkdtemp(prefix="jarvis-tests-unites-"))


@pytest.fixture(autouse=True)
def _pas_de_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis_core.connexions.mcp import adresses

    monkeypatch.setattr(adresses, "_resoudre", lambda hote: [])


@pytest.fixture(autouse=True)
def _langue_jetable(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Changer de persona change la langue : jamais celle du vrai Jarvis, et un test ne dépend pas d'elle."""
    from jarvis_core.socle.langue import lang

    monkeypatch.setattr(lang, "FILE", tmp_path / "langue-tests.json")
