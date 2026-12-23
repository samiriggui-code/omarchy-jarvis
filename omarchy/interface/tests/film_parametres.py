"""Le film des Paramètres en orbite, avec les réglages d'exemple de banc_maison.py.

    /usr/bin/python3 tests/film_parametres.py <sortie.mp4>
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from banc_maison import reponses, simuler  # noqa: E402
from studio import Studio  # noqa: E402


def main() -> None:
    s = Studio(Path(sys.argv[1]), "scene=vivante", (1600, 1000), lambda c: simuler(c, reponses()), "!!document.querySelector('[data-orbe-boite] canvas')")

    def ou(sel: str) -> list[float]:
        return s.c.js(f"(() => {{ const r = document.querySelector({sel!r}).getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; }})()")   # type: ignore[return-value]

    try:
        s.tourner(1.2)
        s.toucher('[aria-label="Ouvrir les paramètres"]', 0.7)
        s.tourner(4.4)
        s.toucher('.or-choix [data-groupe="jarvis"]', 0.6)
        s.tourner(3.2)
        s.toucher('[data-astre="s:voix"] .or-prise', 0.6)
        s.tourner(2.8)
        s.toucher(".rg-inter", 0.6)
        s.tourner(0.8)
        s.toucher(".rg-choix button:nth-child(2)", 0.6)
        s.tourner(1.1)
        x, y, w, h = ou('.rg-course input')
        s.toucher((x + w * 0.335, y + h / 2), 0.7, False)
        s.glisser((x + w * 0.7, y + h / 2), 1.0)
        s.tourner(1.2)
        s.toucher('[data-astre="parametres"] .or-prise', 0.7)
        s.tourner(3)
        s.toucher('[data-astre="parametres"] .or-prise', 0.6)
        s.tourner(3)
        s.toucher(".or-orbe", 0.7)
        s.tourner(1.8)
        print("FINI", round(s.finir(), 1), "s")
    finally:
        s.fermer()


if __name__ == "__main__":
    main()
