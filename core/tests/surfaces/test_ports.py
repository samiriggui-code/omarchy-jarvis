"""La carte des ports (chantier « Jarvis structuré », étape 11) : `jarvis_core/surfaces/ports.py`.

- le défaut de chaque port est celui du code qui l'ouvre (la carte n'en est pas une seconde source) ;
- chaque port nomme un fichier et une unité systemd qui existent ;
- la lecture de la table du noyau ne garde que les ports en écoute ; une variable posée l'emporte sur le défaut.
Rien n'est ouvert ni sondé.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from jarvis_core.surfaces import ports as P

CORE = Path(__file__).resolve().parents[2]
DEPOT = CORE.parent


@pytest.mark.parametrize("port", P.PORTS, ids=lambda p: str(p.numero))
def test_defaut_egal_au_code(port: P.Port) -> None:
    texte = (DEPOT / port.code).read_text(encoding="utf-8")
    # os.environ.get("VAR", "8767") · _entier("VAR", 8774) · ${VAR:-9444}
    motif = rf"""{port.variable}["']?(?:,\s*["']?|:-){port.numero}\b"""
    assert re.search(motif, texte), f"{port.code} n'ouvre pas {port.variable} sur {port.numero} par défaut"


@pytest.mark.parametrize("port", P.PORTS, ids=lambda p: str(p.numero))
def test_unite_existe(port: P.Port) -> None:
    assert (DEPOT / "omarchy" / "systemd" / f"{port.service}.service").is_file()
    assert port.ecoute in (P.LOCAL, P.RESEAU)
    assert port.clients


def test_prises_nommees_dans_leur_code() -> None:
    for nom, _, code in P.PRISES:
        assert nom in (DEPOT / code).read_text(encoding="utf-8"), (nom, code)


def test_numeros_uniques() -> None:
    assert len(P.par_numero()) == len(P.PORTS)


def test_table_du_noyau(tmp_path: Path) -> None:
    tcp = tmp_path / "tcp"
    tcp.write_text(
        "  sl  local_address rem_address   st tx_queue rx_queue\n"
        "   0: 0100007F:223F 00000000:0000 0A 00000000:00000000\n"  # 8767 en écoute
        "   1: 0100007F:2240 0100007F:A1B2 01 00000000:00000000\n"  # 8768 établie : ne compte pas
        "   2: 00000000:2274 00000000:0000 0A 00000000:00000000\n",  # 8820 en écoute
        encoding="ascii",
    )
    assert P.en_ecoute((tcp, tmp_path / "absent")) == {8767, 8820}
    assert P.en_ecoute((tmp_path / "absent",)) is None


def test_variable_l_emporte() -> None:
    p = P.par_numero()[8771]
    assert p.effectif({}) == 8771
    assert p.effectif({p.variable: "18771"}) == 18771
    assert p.effectif({p.variable: "n'importe quoi"}) == 8771
