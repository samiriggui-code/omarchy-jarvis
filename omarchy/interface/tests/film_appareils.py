"""Le film des appareils de la maison, famille par famille, avec leurs vraies photos.

    JARVIS_BANC_PHOTOS=<dossier> [JARVIS_BANC_DONNEES=<dossier>] /usr/bin/python3 tests/film_appareils.py <sortie.mp4>
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from banc_maison import reponses, simuler  # noqa: E402
from studio import Studio  # noqa: E402

#            famille, l'appareil qu'on y ouvre (sa forme : un bout de son nom), ce qu'on tient
TOUR = [("climat", "ozyBox", 2.2), ("multimedia", "Bravia", 2.4), ("electromenager", "Lave-linge", 2.4), ("mobiles", "iPhone", 2.4), ("securite", "EZVIZ", 2.4), ("informatique", "salon", 2.2), ("reseau", "", 0)]


def main() -> None:
    s = Studio(Path(sys.argv[1]), "scene=vivante&vue=maison", (1600, 1000), lambda c: simuler(c, reponses()), "document.querySelectorAll('.or-mots').length > 0")
    try:
        s.tourner(4.6)
        for famille, nom, tenir in TOUR:
            s.dire({"t": "media", "kind": "maison_cmd", "op": "categorie", "cle": famille})
            s.tourner(4.1)
            cle = nom and s.c.js(f"[...document.querySelectorAll('.or-mots[data-role=ronde]:not([data-part])')].find(e => e.innerText.includes({nom!r}))?.dataset.astre")
            if cle:
                s.toucher(f'[data-astre="{cle}"] .or-prise', 0.6)
                s.tourner(tenir)
        s.tourner(1)
        print("FINI", round(s.finir(), 1), "s")
    finally:
        s.fermer()


if __name__ == "__main__":
    main()
