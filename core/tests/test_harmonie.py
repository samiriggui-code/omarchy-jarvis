"""Le Core, l'interface et les outils se parlent encore : aucun fil coupé, rien d'abandonné (mesure/harmonie.py)."""

from __future__ import annotations

import pytest

from jarvis_core.mesure import harmonie as H


@pytest.mark.parametrize("point", H.du_code(), ids=lambda p: p.nom)
def test_harmonie(point: H.Point) -> None:
    assert point.ok, f"{point.famille} · {point.nom} : {point.detail}"


def test_un_fil_coupe_se_voit(monkeypatch: pytest.MonkeyPatch) -> None:
    """Un outil de plus, sans famille à l'écran : le contrôle le nomme."""
    monkeypatch.setattr(H, "outils_declares", lambda: frozenset({"outil_fantome"}))
    assert any(not p.ok and "outil_fantome" in p.detail for p in H.outils())
