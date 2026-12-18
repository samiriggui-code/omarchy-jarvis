"""Les surfaces du Core (chantier « Jarvis structuré », étape 10) : `jarvis_core/surfaces/`.

- chaque surface se charge à son nouveau chemin, et l'ancien chemin n'existe plus (aucun renvoi oublié) ;
- le paquet `surfaces` ne charge aucune surface à son import (chacune est chargée par celui qui la démarre) ;
- chaque lanceur du dépôt qui nomme un module (`-m jarvis_core.…` dans les unités systemd, les commandes
  `omarchy/bin`, le Core lui-même) pointe vers un module qui existe ; l'import de démarrage du superviseur passe ;
- plus aucun import du Core, de ses tests ni des commandes ne vise un ancien chemin.
"""

from __future__ import annotations

import importlib
import importlib.util
import re
import subprocess
import sys
from pathlib import Path

import pytest

CORE = Path(__file__).resolve().parents[2]
DEPOT = CORE.parent
sys.path.insert(0, str(CORE))

SURFACES = (
    "jarvis_core.surfaces.bridge",
    "jarvis_core.surfaces.uiproxy",
    "jarvis_core.surfaces.uifeed",
    "jarvis_core.surfaces.reglages_http",
    "jarvis_core.surfaces.mcp_acces",
    "jarvis_core.surfaces.ws.routes",
    "jarvis_core.surfaces.ws.connection",
    "jarvis_core.surfaces.ws.handlers.chat",
)
ANCIENS = (
    "jarvis_core.desktop.bridge",
    "jarvis_core.desktop.uiproxy",
    "jarvis_core.desktop.uifeed",
    "jarvis_core.desktop.reglages_http",
    "jarvis_core.mcp_acces",
    "jarvis_core.ws",
)
# Un ancien chemin écrit en import absolu ou relatif (du paquet racine ou de desktop/).
ANCIEN_IMPORT = re.compile(
    r"jarvis_core\.(?:desktop\.(?:bridge|uiproxy|uifeed|reglages_http)|mcp_acces|ws)\b"
    r"|from jarvis_core(?:\.desktop)? import (?:[\w ,]*\b)?(?:bridge|uiproxy|uifeed|reglages_http|mcp_acces)\b"
    r"|^\s*from \.(?:ws|mcp_acces)\b|^\s*from \.\. import mcp_acces\b",
    re.MULTILINE,
)
LANCE_PAR_NOM = re.compile(r"""-m["',\s]+(jarvis_core(?:\.[A-Za-z_]\w*)*)""")
# Dans le code Python, seul un vrai lancement compte (liste d'arguments : "-m", "jarvis_core…") ; les lignes d'usage des
# docstrings (`python -m jarvis_core._smoke_x`, lancées en fait par `jarvis_core.tests x`) n'en sont pas.
LANCE_EN_PYTHON = re.compile(r"""["']-m["'],\s*f?["'](jarvis_core(?:\.[A-Za-z_]\w*)*)""")


@pytest.mark.parametrize("nom", SURFACES)
def test_surface_importable(nom: str) -> None:
    assert importlib.import_module(nom).__name__ == nom


@pytest.mark.parametrize("nom", ANCIENS)
def test_ancien_chemin_absent(nom: str) -> None:
    assert importlib.util.find_spec(nom) is None


def test_paquet_sans_effet() -> None:
    """Importer `jarvis_core.surfaces` ne charge aucune surface (ni uvicorn, ni le serveur MCP)."""
    code = (
        "import sys, jarvis_core.surfaces as s; "
        "print(sorted(m for m in sys.modules if m.startswith('jarvis_core.surfaces.') and m != 'jarvis_core.surfaces.ws'"
        " and not m.startswith('jarvis_core.surfaces.ws.')))"
    )
    sortie = subprocess.run([sys.executable, "-c", code], cwd=CORE, capture_output=True, text=True, check=True).stdout
    assert sortie.strip() == "[]"


def _commandes() -> list[Path]:
    fichiers = sorted((DEPOT / "omarchy" / "systemd").glob("*.service"))
    return fichiers + sorted(p for p in (DEPOT / "omarchy" / "bin").iterdir() if p.is_file())


def _code_du_core() -> list[Path]:
    return sorted(p for p in (CORE / "jarvis_core").rglob("*.py") if "__pycache__" not in p.parts)


def test_lanceurs_par_nom() -> None:
    """Chaque `-m jarvis_core.…` du dépôt (unités, commandes, sous-processus du Core) vise un module qui existe."""
    vus: dict[str, Path] = {}
    for f in _commandes() + _code_du_core():
        motif = LANCE_EN_PYTHON if f.suffix == ".py" else LANCE_PAR_NOM
        for nom in motif.findall(f.read_text(encoding="utf-8", errors="replace")):
            vus.setdefault(nom, f)
    assert "jarvis_core" in vus and "jarvis_core.artifacts" in vus  # le Core et les artefacts sont bien vus
    manquants = {n: str(f.relative_to(DEPOT)) for n, f in vus.items() if importlib.util.find_spec(n) is None}
    assert manquants == {}


def test_demarrage_du_superviseur() -> None:
    """L'import que le superviseur essaie avant de relancer Jarvis passe (desktop_core et le catalogue d'outils)."""
    texte = (DEPOT / "omarchy" / "bin" / "jarvis-superviseur").read_text(encoding="utf-8")
    trouve = re.search(r'^DEMARRAGE = "([^"]+)"', texte, re.MULTILINE)
    assert trouve
    subprocess.run([sys.executable, "-c", trouve.group(1)], cwd=CORE, check=True, capture_output=True, timeout=60)


def test_aucun_ancien_import() -> None:
    fichiers = (
        _commandes()
        + _code_du_core()
        + sorted(p for p in (CORE / "tests").rglob("*.py") if "__pycache__" not in p.parts)
    )
    fautifs = []
    for f in fichiers:
        if f == Path(__file__).resolve():
            continue
        for m in ANCIEN_IMPORT.finditer(f.read_text(encoding="utf-8", errors="replace")):
            fautifs.append(f"{f.relative_to(DEPOT)} : {m.group(0).strip()}")
    assert fautifs == []
