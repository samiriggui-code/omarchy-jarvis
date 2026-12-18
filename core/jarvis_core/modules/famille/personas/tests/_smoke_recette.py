"""Gaston présente une recette (12/10) : ordre des phases, consignes, enchaînement, pause et reprise, navigation.
Photos et vidéo simulées : rien n'est cherché sur Internet, rien n'est affiché.

    cd core && .venv/bin/python -m jarvis_core.tests recette
"""
from __future__ import annotations

import asyncio

from jarvis_core.modules.famille.personas import recette_tools as R

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def texte(r) -> str:
    return " ".join(p.get("text", "") for p in r.get("content") or [])


RECETTE = {"action": "presenter", "titre": "Curry de pois chiches", "portions": 4, "temps": "35 min", "difficulte": "facile",
           "photo_plat": "chickpea curry", "video": "curry pois chiches recette",
           "ingredients": [{"nom": "pois chiches", "quantite": "400 g", "photo": "Chickpeas"},
                           {"nom": "oignon", "quantite": "1", "photo": "Onion"}],
           "materiel": ["sauteuse"],
           "etapes": [{"texte": "Faites revenir l'oignon.", "duree": "5 min", "ingredients": ["oignon"]},
                      {"texte": "Ajoutez les pois chiches.", "ingredients": ["pois chiches"]}]}


def main() -> int:
    scenes: list[dict] = []
    R.photo = lambda nom, mots="": f"https://exemple/{mots or nom}.png"
    R.photo_plat = lambda titre, mots="": "https://exemple/plat.jpg"

    async def video(q):
        R._R["video"] = {"id": "abc", "title": "vidéo", "src": None}
    R._video = video
    from jarvis_core.socle.util import ui_hook

    ui_hook.show = lambda kind, **d: scenes.append({"kind": kind, **d}) or True

    print("— présentation")
    check("recette incomplète refusée", asyncio.run(R.recette.handler({"action": "presenter", "titre": "x"})).get("is_error") is True)
    r = asyncio.run(R.recette.handler(RECETTE))
    check("l'accroche part au cerveau", "Présente le plat" in texte(r) and "Curry de pois chiches" in texte(r), texte(r)[:120])
    check("photos préparées (plat et ingrédients)", R._R["recette"]["image_plat"].endswith("plat.jpg")
          and all(i["image"] for i in R._R["recette"]["ingredients"]))
    check("ordre : plat, mise en place, étapes, vidéo",
          [g for g, _ in R._R["phases"]] == ["accroche", "mise_en_place", "etape", "etape", "video_fin"])
    check("scène de l'accroche affichée", scenes and scenes[-1]["kind"] == "recette" and scenes[-1]["phase"] == "accroche")

    print("— enchaînement")
    p = R.prochaine()
    check("puis la mise en place", scenes[-1]["phase"] == "mise_en_place" and "mise en place" in p)
    p = R.prochaine()
    check("puis l'étape 1, seule, avec ses ingrédients", scenes[-1]["phase"] == "etape" and scenes[-1]["etape"] == 0
          and "Étape 1 sur 2" in p and "oignon" in p)
    R.pause()
    check("en pause : rien ne s'enchaîne", R.prochaine() is None and scenes[-1]["etape"] == 0)
    r = asyncio.run(R.recette.handler({"action": "reprendre"}))
    check("reprise", R.en_cours() and "Étape 1" in texte(r))
    R.prochaine()
    p = R.prochaine()
    check("la vidéo arrive en dernier", scenes[-1]["phase"] == "video_fin" and scenes[-1]["video"]["id"] == "abc"
          and "Bon appétit".lower() in p.lower() or "bon appétit" in p)
    check("fin : plus de phase", R.prochaine() is None and not R._R["actif"])

    print("— navigation à la voix")
    r = asyncio.run(R.recette.handler({"action": "aller", "etape": 2}))
    check("« va à l'étape 2 »", scenes[-1]["phase"] == "etape" and scenes[-1]["etape"] == 1 and "Étape 2" in texte(r))
    r = asyncio.run(R.recette.handler({"action": "precedent"}))
    check("« étape précédente »", scenes[-1]["etape"] == 0)
    check("étape inexistante refusée", asyncio.run(R.recette.handler({"action": "aller", "etape": 9})).get("is_error") is True)
    asyncio.run(R.recette.handler({"action": "arreter"}))
    check("arrêt : les deux fenêtres se ferment", {s.get("id") for s in scenes[-2:]} == {"rc-principal", "rc-ingredients"}
          and not R.en_cours())

    print("\n" + ("TOUT VERT" if not FAILS else f"{len(FAILS)} ÉCHEC(S) : " + " · ".join(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
