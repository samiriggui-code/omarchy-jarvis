"""Les tests historiques du Core (`_smoke_*.py`), passés par pytest sans être réécrits.

Chaque `_smoke_` tourne dans son propre processus, comme avec `python -m jarvis_core.tests` : beaucoup sont des
scripts qui travaillent dès leur chargement (ils ne se laissent pas importer par pytest). Le lanceur historique reste
la référence ; ce fichier permet `pytest` et `make verifier`.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE))

from jarvis_core.tests import tous  # noqa: E402

SMOKES = tous()
# L'environnement tel qu'au chargement : les tests pytest d'un même fil ne fuient pas vers les _smoke_ lancés après.
# camera_tools, importé par d'autres tests, pose ce réglage : il fausserait les essais de visage.
ENV_DEPART = {k: v for k, v in os.environ.items() if k != "JARVIS_FACE_BACKEND"}

# Tests qui écrivent dans l'état partagé du dossier personnel (~/.local/state/jarvis, profils, usage) : en parallèle,
# ils se gênaient (échecs intermittents). Ils passent ensemble, l'un après l'autre, sur un même fil (--dist loadgroup).
ETAT_PARTAGE = {
    "auth_multi",
    "face_multi",
    "face_webcam",
    "limite_usage",
    "missions",
    "streaming",
    "studio_guard",
    "critique",
    "speaker_id",
    "voix_coherence",
    "auth.login",  # profils de visage et de voix
    "phase0",  # relance auth_multi et face_multi
}


def _cas(nom: str) -> object:
    return pytest.param(nom, marks=pytest.mark.xdist_group("etat-partage")) if nom in ETAT_PARTAGE else nom


@pytest.mark.parametrize("nom", [_cas(n) for n in sorted(SMOKES)])
def test_smoke(nom: str) -> None:
    module = SMOKES[nom]
    r = subprocess.run(
        [sys.executable, "-m", module],
        cwd=CORE,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
        env=ENV_DEPART,
    )
    assert r.returncode == 0, f"{module} : code {r.returncode}\n{(r.stdout + r.stderr)[-3000:]}"
