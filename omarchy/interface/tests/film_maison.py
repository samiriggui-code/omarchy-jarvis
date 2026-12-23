"""Le film des transitions de la Maison et des Paramètres (données d'exemple de banc_maison.py).

    /usr/bin/python3 tests/film_maison.py <sortie.mp4>
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from banc_maison import ASTRES, reponses, simuler  # noqa: E402
from studio import Studio  # noqa: E402


def main() -> None:
    s = Studio(Path(sys.argv[1]), "scene=vivante&vue=maison", (1600, 1000), lambda c: simuler(c, reponses()), "document.querySelectorAll('.or-mots').length > 0")

    def astre(nom: str) -> str:
        return f'[data-astre="{next((a["cle"] for a in s.c.js(ASTRES) if nom in a["cle"]), nom)}"] .or-prise'   # type: ignore[union-attr]

    def appareil(nom: str) -> str:
        cle = s.c.js(f"[...document.querySelectorAll('.or-mots:not([data-part])')].find(e => e.innerText.includes({nom!r}))?.dataset.astre")
        return f'[data-astre="{cle}"] .or-prise'

    try:
        s.tourner(5.2)                                  # la villa naît de l'orbe, ses familles sortent d'elle
        s.toucher((1080, 720), 0.6, False)
        s.glisser((520, 720), 0.9)                      # on fait tourner
        s.tourner(1.2)
        s.toucher(astre("climat"), 0.6)
        s.tourner(3.4)
        s.toucher(appareil("Radiateur du salon"), 0.6)
        s.tourner(2.6)
        cadran = s.c.js("(() => { const c = document.querySelector('.or-cadran circle').getBoundingClientRect(); return [c.x + c.width / 2, c.y + c.height / 2]; })()")
        s.toucher(tuple(cadran), 0.6, False)            # type: ignore[arg-type]
        s.glisser((cadran[0] + 62, cadran[1] + 46), 0.9)   # type: ignore[index]
        s.tourner(1.2)
        s.toucher('[data-astre="maison"] .or-prise', 0.7)
        s.tourner(3.2)
        s.dire({"t": "media", "kind": "maison_cmd", "op": "categorie", "cle": "multimedia"})
        s.tourner(3.4)
        s.toucher(appareil("Télé du salon"), 0.6)
        s.tourner(3)
        s.toucher('.or-colonne .or-b.petit', 0.6)
        s.tourner(0.9)
        s.toucher('[data-astre="maison"] .or-prise', 0.7)
        s.tourner(2.4)
        s.toucher('[data-groupe="piece"]', 0.6)
        s.tourner(3.6)
        s.toucher(".or-orbe", 0.6)                      # l'orbe : Jarvis
        s.tourner(2)
        s.toucher('[aria-label="Ouvrir les paramètres"]', 0.7)
        s.tourner(4.6)
        s.toucher('.or-choix [data-groupe="jarvis"]', 0.6)
        s.tourner(3.6)
        s.toucher('[data-astre="s:voix"] .or-prise', 0.6)
        s.tourner(3.2)
        s.toucher('[data-astre="parametres"] .or-prise', 0.7)
        s.tourner(2.6)
        s.toucher(".or-orbe", 0.6)
        s.tourner(1.8)
        print("FINI", round(s.finir(), 1), "s")
    finally:
        s.fermer()


if __name__ == "__main__":
    main()
