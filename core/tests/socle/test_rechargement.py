"""Recharger un module sans redémarrer (`socle/registre/chargeur.py`, `jarvis module recharger`) :

- `recharger(id)` purge le paquet du module dans `sys.modules`, le réimporte et rappelle `setup(ctx)` : de nouveaux
  objets d'outils, la révision monte, et la signature du cerveau change (serveurs reconstruits au tour suivant) ;
- refusé pour un module du socle (essentiel, ou porteur d'un outil du socle) et pour un module inconnu ;
- la CLI dépose une demande ; le Core l'applique au tour suivant (`signature_modules`) et la consomme.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

CORE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(CORE))

from jarvis_core import cli  # noqa: E402
from jarvis_core.brain import omarchy_tools  # noqa: E402
from jarvis_core.socle.registre import chargeur as CH  # noqa: E402
from jarvis_core.socle.registre import modules as R  # noqa: E402

MODULE = "finance"  # ni essentiel, ni outil du socle ; son outil est défini dans son paquet


def test_recharger_relit_le_paquet() -> None:
    m = R.module(MODULE)
    assert m is not None and not CH.refus_rechargement(MODULE)
    avant = CH.charger(MODULE)
    paquet = f"{CH.PAQUET}.{m.destination}.{m.module}"
    ancien = sys.modules[paquet]
    rev, sig = CH.revision(), omarchy_tools.signature_modules()
    assert CH.recharger(MODULE) == ""
    apres = CH.charger(MODULE)
    assert sys.modules[paquet] is not ancien
    assert [t.name for t in apres] == [t.name for t in avant] and all(
        a is not b for a, b in zip(apres, avant, strict=True)
    )
    assert CH.revision() == rev + 1 and omarchy_tools.signature_modules() != sig


@pytest.mark.parametrize("module_id", ["interface", "meteo", "memoire"])
def test_socle_refuse(module_id: str) -> None:
    rev = CH.revision()
    assert "socle" in CH.recharger(module_id) and CH.revision() == rev


def test_inconnu_refuse() -> None:
    assert "inconnu" in CH.recharger("pas-un-module")


def test_demande_de_la_cli_appliquee_au_tour_suivant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(CH, "dossier_demandes", lambda: tmp_path)
    monkeypatch.setattr(cli, "preparer_config", lambda *a: None)
    assert cli.main(["module", "recharger", "interface"]) == 1 and "socle" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []
    assert cli.main(["module", "recharger", MODULE]) == 0
    assert (tmp_path / MODULE).exists()
    rev = CH.revision()
    omarchy_tools.signature_modules()  # le début du tour suivant
    assert CH.revision() == rev + 1 and list(tmp_path.iterdir()) == []
