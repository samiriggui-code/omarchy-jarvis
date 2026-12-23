"""Le film des vues de famille : la roue, chaque forme qui devient sa vue, l'aspiration par l'orbe.

    [JARVIS_BANC_VUES=<fichier.json> JARVIS_FILM_VRAIES=cinema,personas…] /usr/bin/python3 tests/film_familles.py <sortie.mp4>
Sans ces variables, tout est exemple ; avec, seules les familles nommées montrent de vraies données.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from banc_familles import SYS, VUES  # noqa: E402
from banc_mondes import GENS  # noqa: E402
from studio import Studio  # noqa: E402


def main() -> None:
    msgs = {k: {"objets": [], "vue": v} for k, v in VUES.items()} | {"agents": {"objets": GENS}, "personas": {"objets": GENS}}
    if os.environ.get("JARVIS_BANC_VUES"):
        vraies = json.loads(Path(os.environ["JARVIS_BANC_VUES"]).read_text(encoding="utf-8"))
        msgs |= {k: vraies[k] for k in os.environ.get("JARVIS_FILM_VRAIES", "").split(",") if k in vraies}
    s = Studio(Path(sys.argv[1]), "scene=vivante", (1600, 1000), lambda c: None, "!!document.querySelector('[data-orbe-boite] canvas')")

    def mot(m: str) -> str:
        return f'.fv [data-mot="{m}"]'

    def entrer(f: str, duree: float) -> None:
        s.c.js(f"document.querySelector('[data-corps=\"{f}\"] .dp-prise').click()")
        s.tourner(0.3)
        s.dire({"t": "media", "kind": "monde_etat", "source": f, **msgs[f]})
        s.tourner(duree)
        assert s.c.js("document.querySelector('.fv')?.dataset.famille") == f, f"{f} ne s'est pas ouverte"

    def sortir() -> None:
        s.toucher('[aria-label="Revenir à Jarvis"]', 0.5)
        s.tourner(2.3)

    try:
        s.dire(SYS)
        s.tourner(1)
        s.toucher("[data-explorer]", 0.7)
        s.tourner(3)
        entrer("maison", 5)
        s.toucher(mot("p0"), 0.7)
        s.tourner(2.4)
        sortir()
        entrer("cinema", 3)
        s.toucher(mot("f2"), 0.7, False)
        s.glisser((700, 290), 1.1)   # l'affiche jetée sur la télé du salon
        s.tourner(3.6)
        assert not s.c.js("!!document.querySelector('.fv')"), "lancer un film doit refermer la vue"
        s.toucher("[data-explorer]", 0.6)
        s.tourner(2.2)
        for f, attente, gestes in (("personas", 3.2, ("p2",)), ("agents", 3.4, ("a1",)), ("ecole", 3, ("m1",)), ("agenda", 3.2, ()), ("mails", 2.8, ("l1",)), ("projets", 3, ("n3",)), ("atelier", 3.2, ("l1",)), ("automatisations", 4, ()), ("securite", 4, ("t0",)), ("sante", 3, ("demonte", "res"))):
            entrer(f, attente)
            for g in gestes:
                s.toucher(mot(g), 0.6)
                s.tourner(2.3)
            sortir()
        s.toucher('[aria-label="Revenir à Jarvis"]', 0.5)
        s.tourner(2)
        print("FINI", round(s.finir(), 1), "s")
    finally:
        s.fermer()


if __name__ == "__main__":
    main()
