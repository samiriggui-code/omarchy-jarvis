#!/usr/bin/env python3
"""Chien de garde de l'affichage (overlay.Overlay._pouls), sans fenêtre ni moteur : horloge simulée.
  python3 omarchy/interface/tests/test_chien.py
Vérifie : un compteur d'images immobile relance la page ; une page cachée (-1) n'est jamais jugée ; au-delà de
CHIEN_PLAFOND relances en 10 min, plus aucune (dit une seule fois) ; le plafond se libère après 10 min.
"""
import contextlib
import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import overlay  # noqa: E402


class Faux:
    def __init__(self) -> None:
        self.visible, self.affichee_t = True, 0.0
        self.images_vu, self.images_t = None, 0.0
        self.relances: list[str] = []

    def _relancer(self, pourquoi: str) -> None:
        self.relances.append(pourquoi)


T = [0.0]
overlay.time.monotonic = lambda: T[0]


def pouls(f: Faux, images: int, dt: float) -> None:
    T[0] += dt
    overlay.Overlay._pouls(f, images)


def fige(f: Faux, n: int) -> None:
    """n tours de « page vivante, compteur immobile » assez longs pour juger chacun."""
    for _ in range(n):
        pouls(f, 42, 0.1)                           # première lecture : référence
        pouls(f, 42, overlay.CHIEN_IMAGES_S + 1)    # immobile depuis trop longtemps


def main() -> None:
    f = Faux()
    pouls(f, 1, 1); pouls(f, 2, 20)
    assert f.relances == [], "compteur qui avance : pas de relance"

    f = Faux()
    for _ in range(50):
        pouls(f, -1, 20)
    assert f.relances == [], "page cachée : jamais jugée"

    f = Faux()
    fige(f, 1)
    assert len(f.relances) == 1 and "compteur 42" in f.relances[0], f.relances

    f = Faux()
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        fige(f, 40)
    assert len(f.relances) == overlay.CHIEN_PLAFOND, f"plafond : {len(f.relances)} relances"
    assert err.getvalue().count("plafond") == 1, "le plafond est dit une seule fois"

    T[0] += 601
    with contextlib.redirect_stderr(io.StringIO()):
        fige(f, 1)
    assert len(f.relances) == overlay.CHIEN_PLAFOND + 1, "après 10 min, une relance est de nouveau possible"
    print("test_chien : OK")


if __name__ == "__main__":
    main()
