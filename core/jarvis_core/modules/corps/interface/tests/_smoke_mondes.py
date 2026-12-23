"""Les mondes de la constellation : la maison lue, une page résumée, rien d'inventé quand la lecture échoue. Sans réseau.

    cd core && .venv/bin/python -m jarvis_core.tests mondes
"""
from __future__ import annotations

import asyncio

from jarvis_core.modules.corps.interface import mondes as M
from jarvis_core.modules.corps.interface import mondes_familles as F
from jarvis_core.modules.maison.appareils import inventaire
from jarvis_core.socle.util import _proc

FAILS: list[str] = []


def check(label: str, ok: bool, detail: object = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


async def tout(arg: str) -> list:
    return [m async for m in M.flux(arg)]


def main() -> int:
    vrais = inventaire.inventaire, F.LECTEURS["mails"], _proc._child, M.apercu

    async def inv() -> dict:
        return {"appareils": [{"id": "r", "nom": "Radiateur", "piece": "Salon", "type": "radiateur", "en_marche": True, "etat": "heat", "composants": [{"domaine": "climate", "actuelle": 19.4, "consigne": 20}]},
                              {"id": "t", "nom": "Tablette", "piece": "", "type": "tablette", "en_marche": False, "etat": "éteint", "composants": [], "reseau": {"en_ligne": False}}]}

    async def lettres() -> dict:
        return {"lettres": [{"cle": "1", "de": "Marie", "quand": "22/12 16:01"}]}

    inventaire.inventaire = inv  # type: ignore[assignment]
    F.LECTEURS["mails"] = lettres
    try:
        p = asyncio.run(tout("maison"))[0][1]["vue"]["pieces"]
        noms = {x["nom"]: x["appareils"] for x in p}
        check("la maison, rangée par pièce ; ce qui n'en a pas est dit ailleurs", set(noms) == {"Salon", "Ailleurs"}, noms)
        check("un chauffage dit sa température et sa consigne ; un appareil absent n'est pas dit présent", noms["Salon"][0]["degres"] == 19.4 and noms["Salon"][0]["consigne"] == 20 and not noms["Ailleurs"][0]["la"], noms)
        inventaire.inventaire = lambda: 1 / 0  # type: ignore[assignment]
        m = asyncio.run(tout("maison"))[0][1]
        check("maison injoignable : c'est dit, aucune fausse vue", m["erreur"] and "vue" not in m, m)
        _proc._child = lambda: False  # type: ignore[assignment]
        m = asyncio.run(tout("mails"))[0][1]
        check("un mail : qui a écrit, jamais l'objet ni le texte", set(m["vue"]["lettres"][0]) == {"cle", "de", "quand"}, m)
        _proc._child = lambda: True  # type: ignore[assignment]
        check("un enfant n'ouvre ni les mails, ni la mémoire, ni la sécurité", all("vue" not in (r := asyncio.run(tout(f))[0][1]) and "adultes" in r["erreur"] for f in F.PRIVEES))
        check("seules les familles connues répondent", not asyncio.run(tout("inconnue")))
        g, q = asyncio.run(tout("agents"))[0][1]["objets"], asyncio.run(tout("personas"))[0][1]["objets"]
        check("les agents et les personnages, chacun avec son visage", len(g) > 3 and len(q) > 3 and all(x["image"].startswith("/") for x in g + q), (len(g), len(q)))
        a = M.lire_apercu("https://www.exemple.fr/a", '<title>Vieux</title><meta property="og:title" content="L&#39;article"><meta content="/i.jpg" property="og:image"><meta name="description" content="Résumé">')
        check("une page se résume avec ses propres mots", a["titre"] == "L'article" and a["image"] == "https://www.exemple.fr/i.jpg" and a["site"] == "exemple.fr" and a["texte"] == "Résumé" and a["genre"] == "page", a)
        check("une vidéo est reconnue", M.lire_apercu("https://www.youtube.com/watch?v=x", "")["genre"] == "video")
        check("une image est montrée telle quelle, sans être lue", asyncio.run(M.apercu("https://a.fr/b.png"))["genre"] == "image")
        check("http, fichier local : refusés", not asyncio.run(tout("apercu http://a.fr")) and not asyncio.run(tout("apercu file:///etc/passwd")) and not asyncio.run(tout("ouvrir javascript:alert(1)")))
        check("adresse privée : rien n'est rapporté", not asyncio.run(tout("apercu https://127.0.0.1/")))
    finally:
        inventaire.inventaire, F.LECTEURS["mails"], _proc._child, M.apercu = vrais  # type: ignore[assignment,misc]
    print("tout est vert" if not FAILS else f"{len(FAILS)} échec(s)")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
