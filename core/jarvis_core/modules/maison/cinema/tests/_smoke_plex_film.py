"""Un FILM demandé lance le film, pas une série du même nom (essai réel du 13/10 au salon).

« Stargate » (le film de 1994, dans la bibliothèque) lançait Stargate SG-1 saison 2 épisode 9, même avec le titre
complet « Stargate : La porte des étoiles (film, 1994) » : le marque-page de la série (On Deck) passait avant tout et
acceptait n'importe quel mot commun. Ici, sans télé ni réseau : bibliothèque Plex simulée (film de 1994, Continuum,
L'Arche de vérité, la série SG-1 entamée à S02E09) et appli Plex de la box simulée (hiérarchies de vues, au format
relevé sur le vrai Freebox Player). Chaque lecture n'a lieu que si le geste a touché la bonne carte.

    cd core && .venv/bin/python -m jarvis_core.tests plex_film
"""
from __future__ import annotations

import asyncio
import re
from typing import Any

from jarvis_core.modules.maison.cinema import plex_android as PA
from jarvis_core.modules.maison.cinema.plex import PLAYERS, PlexAdapter, PlexAmbiguous, PlexUnavailable, _cle

FAILS: list[str] = []
SERVEUR = "DESKTOP-9ENF5ER"


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


# ── La bibliothèque (ce que le serveur Plex sait : le TYPE de chaque élément) ─────────────────────────────────────
FILMS = [
    {"ratingKey": "101", "type": "movie", "title": "Stargate : La porte des étoiles", "originalTitle": "Stargate", "year": 1994},
    {"ratingKey": "102", "type": "movie", "title": "Stargate : Continuum", "originalTitle": "Stargate: Continuum", "year": 2008},
    {"ratingKey": "103", "type": "movie", "title": "Stargate : L'Arche de vérité", "originalTitle": "Stargate: The Ark of Truth", "year": 2008},
    {"ratingKey": "301", "type": "movie", "title": "Farscape : The Peacekeeper Wars", "year": 2004},
]
SERIES = [{"ratingKey": "200", "type": "show", "title": "Stargate SG-1", "year": 1997},
          {"ratingKey": "300", "type": "show", "title": "Farscape", "year": 1999}]


def _ep(rk: str, s: int, e: int, titre: str, **extra: Any) -> dict[str, Any]:
    return {"ratingKey": rk, "type": "episode", "title": titre, "grandparentTitle": "Stargate SG-1",
            "parentIndex": s, "index": e, "duration": 2_640_000, **extra}


EPISODES = [_ep("2101", 1, 1, "Enfants des dieux", viewCount=1), _ep("2208", 2, 8, "Le Cristal", viewCount=1),
            _ep("2209", 2, 9, "Mise à l'épreuve", viewOffset=1_312_000), _ep("2210", 2, 10, "Le Prix de la liberté")]
ON_DECK = [EPISODES[2]]                                   # la série est entamée : c'est elle qui gagnait


def bibliotheque(original_dans_recherche: bool = True, original_connu: bool = True):
    """`_fetch` simulé. `/search` rend ce dont le titre contient tous les mots cherchés (comme l'index de Plex)."""
    films = [dict(f) for f in FILMS]
    if not original_connu:
        for f in films:
            f.pop("originalTitle", None)

    async def fetch(path: str, **params: str) -> dict[str, Any]:
        if path == "/":
            return {"friendlyName": SERVEUR}
        if path == "/search":
            mots = _cle(params.get("query", "")).split()
            trouve = [r for r in films + SERIES
                      if mots and all(w in f"{_cle(r['title'])} {_cle(r.get('originalTitle', ''))}".split() for w in mots)]
            if not original_dans_recherche:
                trouve = [{k: v for k, v in r.items() if k != "originalTitle"} for r in trouve]
            return {"Metadata": trouve}
        if path == "/library/onDeck":
            return {"Metadata": ON_DECK}
        if m := re.fullmatch(r"/library/metadata/(\d+)(/onDeck|/allLeaves)?", path):
            cle, suite = m.groups()
            if suite == "/onDeck":
                return {"Metadata": ON_DECK if cle == "200" else []}
            if suite == "/allLeaves":
                return {"Metadata": EPISODES if cle == "200" else []}
            return {"Metadata": [r for r in films + SERIES + EPISODES if r["ratingKey"] == cle]}
        raise PlexUnavailable(f"chemin non simulé {path}")

    return fetch


# ── L'appli Plex de la box (hiérarchie de vues simulée) ──────────────────────────────────────────────────────────
def noeud(texte: str, ident: str, boite: tuple[int, int, int, int]) -> str:
    texte = texte.replace("'", "&apos;")
    return (f'<node text="{texte}" resource-id="com.plexapp.android:id/{ident}" '
            f'class="android.view.View" bounds="[{boite[0]},{boite[1]}][{boite[2]},{boite[3]}]" />')


class Box:
    """Chaque écran : des éléments (texte, identifiant, boîte) et ce que fait leur toucher (écran suivant ou LECTURE)."""

    def __init__(self, serveur_affiche: str = SERVEUR) -> None:
        self.serveur = serveur_affiche
        self.ecran: list[tuple[str, str, tuple[int, int, int, int], str]] = []
        self.lectures: list[str] = []
        self.tape: list[str] = []
        self.aller("accueil")

    def aller(self, nom: str) -> None:
        if nom == "accueil":
            self.ecran = [("Search", "primary-navigation-search", (66, 210, 386, 274), "rien")]
        elif nom.startswith("recherche:"):
            mots = _cle(nom.split(":", 1)[1]).split()
            el = [(f"{mots and ' '.join(mots)}", "screen-search-input", (686, 40, 1800, 100), "rien")]
            # le catalogue en ligne de Plex se mêle aux résultats : même titre, sans le nom du serveur
            el.append(("Stargate : La porte des étoiles, 1994 • Film", "screen-search-card-stargate_online", (100, 144, 600, 426), "rien"))
            y = 144
            for r in FILMS + SERIES:
                if mots and all(w in f"{_cle(r['title'])} {_cle(r.get('originalTitle', ''))}".split() for w in mots):
                    genre = "Série" if r["type"] == "show" else "Film"
                    el.append((f"{r['title']}, {r['year']} • {genre}, {self.serveur}", f"screen-search-card-{r['ratingKey']}",
                               (686, y, 1239, y + 282), f"fiche:{r['ratingKey']}"))
                    y += 314
            self.ecran = el
        elif nom == "fiche:200":
            self.ecran = [(f"Stargate SG-1 • Saison {s}", "", (128 + 300 * (s - 1), 788, 400 + 300 * (s - 1), 1080), f"saison:{s}")
                          for s in (1, 2)]
        elif nom.startswith("fiche:"):
            rk = nom.split(":")[1]
            self.ecran = [("Lire", "action-button-watch", (200, 600, 400, 660), f"LECTURE film:{rk}"),
                          ("Depuis le début", "action-button-watchFromStart", (420, 600, 700, 660), f"LECTURE film:{rk} début")]
        elif nom.startswith("saison:"):
            s = int(nom.split(":")[1])
            el = [(f"Stargate SG-1 • Saison {s}", "", (128, 570, 640, 858), "rien")]
            x = 672
            for e in EPISODES:
                if e["parentIndex"] == s:
                    el.append((f"Stargate SG-1 - Saison {s} • Épisode {e['index']} - {e['title']}", "", (x, 570, x + 512, 858),
                               f"ep:{e['ratingKey']}"))
                    x += 544
            self.ecran = el
        elif nom.startswith("menu:"):
            rk = nom.split(":")[1]
            self.ecran = [("Regarder depuis le début", "menu-action-watchFromStart", (900, 400, 1200, 460), f"LECTURE ep:{rk} début"),
                          ("Regarder", "menu-action-watch", (900, 470, 1200, 530), f"LECTURE ep:{rk}")]

    async def adb(self, cmd: str) -> str:
        if cmd.startswith("uiautomator"):
            return "<hierarchy>" + "".join(noeud(t, i, b) for t, i, b, _ in self.ecran) + "</hierarchy>"
        if cmd.startswith("am start"):
            self.aller("accueil")
        elif cmd.startswith("input text"):
            texte = cmd.split("'")[1].replace("%s", " ")
            self.tape.append(texte)
            self.aller(f"recherche:{texte}")
        elif cmd.startswith(("input tap", "input swipe")):
            p = cmd.split()
            x, y = int(p[2]), int(p[3])
            long = p[1] == "swipe" and p[2:4] == p[4:6]
            if p[1] == "swipe" and not long:
                return ""                                 # défilement d'une rangée
            cible = next((a for _, _, b, a in self.ecran if b[0] <= x <= b[2] and b[1] <= y <= b[3]), "rien")
            if cible.startswith("LECTURE"):
                self.lectures.append(cible)
            elif cible.startswith("ep:"):
                self.lectures.append(f"LECTURE {cible}") if not long else self.aller(f"menu:{cible[3:]}")
            elif cible != "rien":
                self.aller(cible)
        return ""


async def _sans_attente(_s: float) -> None:
    return None


def essai(phrase: str, *, box: Box | None = None, **biblio: bool) -> tuple[Any, Box]:
    """Le chemin du salon tel que `plex_play` le prend (execute → appli de la box), sans la vérification réelle."""
    box = box or Box()
    px = PlexAdapter(url="http://serveur-simule:32400", token="JETON")
    px._fetch = bibliotheque(**biblio)                     # type: ignore[method-assign]
    PA.adb_par_home_assistant = lambda _entite: box.adb
    try:
        return asyncio.run(px.execute(phrase, room="salon")), box
    except (PlexAmbiguous, PlexUnavailable) as exc:
        return exc, box


def main() -> int:
    PA.asyncio.sleep = _sans_attente
    check("salon = appli Plex de la box (android_ui)", PLAYERS["salon"].kind == "android_ui")

    r, b = essai("Stargate")
    check("« Stargate » → le film de 1994 (pas SG-1 S02E09, pourtant entamée)",
          isinstance(r, dict) and r.get("rating_key") == "101" and b.lectures == ["LECTURE film:101 début"], f"{r} {b.lectures}")
    check("« Stargate » : l'appli cherche le titre complet du film", b.tape == ["Stargate La porte des etoiles"], str(b.tape))

    r, b = essai("Stargate : La porte des étoiles")
    check("« Stargate : La porte des étoiles » → le film", isinstance(r, dict) and r.get("rating_key") == "101"
          and b.lectures == ["LECTURE film:101 début"], f"{r} {b.lectures}")

    r, b = essai("Stargate : La porte des étoiles (film, 1994)")
    check("« Stargate : La porte des étoiles (film, 1994) » → le film", isinstance(r, dict) and r.get("rating_key") == "101"
          and b.lectures == ["LECTURE film:101 début"], f"{r} {b.lectures}")

    r, b = essai("La porte des étoiles")
    check("« La porte des étoiles » (le contournement du 13/10) → toujours le film",
          isinstance(r, dict) and r.get("rating_key") == "101" and b.lectures == ["LECTURE film:101 début"], f"{r} {b.lectures}")

    r, b = essai("Stargate Continuum")
    check("« Stargate Continuum » → ce film-là (2008)", isinstance(r, dict) and r.get("rating_key") == "102"
          and b.lectures == ["LECTURE film:102 début"], f"{r} {b.lectures}")

    r, b = essai("Stargate SG-1 saison 2 épisode 9")
    check("« Stargate SG-1 saison 2 épisode 9 » → l'épisode, depuis le début, par la carte de la série",
          isinstance(r, dict) and r.get("rating_key") == "2209" and b.lectures == ["LECTURE ep:2209 début"], f"{r} {b.lectures}")

    r, b = essai("reprends Stargate SG-1")
    check("« reprends Stargate SG-1 » → la série reprend à S02E09 (marque-page)",
          isinstance(r, dict) and r.get("rating_key") == "2209" and b.lectures == ["LECTURE ep:2209"], f"{r} {b.lectures}")

    r, b = essai("la série Stargate")
    check("« la série Stargate » → la série (le mot série est dit)",
          isinstance(r, dict) and r.get("rating_key") == "2209" and b.lectures == ["LECTURE ep:2209"], f"{r} {b.lectures}")

    # /search ne rend pas toujours le titre original : il est lu sur la fiche du film pour départager.
    r, b = essai("Stargate", original_dans_recherche=False)
    check("« Stargate », titre original absent de /search → lu sur la fiche, le film de 1994",
          isinstance(r, dict) and r.get("rating_key") == "101" and b.lectures == ["LECTURE film:101 début"], f"{r} {b.lectures}")

    # Sans titre original nulle part : trois films « Stargate : … » à égalité → on demande, on ne lance rien (et pas SG-1).
    r, b = essai("Stargate", original_connu=False)
    check("« Stargate » sans titre original → plusieurs films proposés, rien de lancé, pas la série",
          isinstance(r, PlexAmbiguous) and "Continuum" in str(r) and "SG-1" not in str(r) and not b.lectures, f"{r} {b.lectures}")

    r, b = essai("Stargate (film, 2049)")
    check("un film d'une année absente → « aucun titre », jamais un épisode",
          isinstance(r, dict) and r.get("ok") is False and not b.lectures, f"{r} {b.lectures}")

    # Garde-fou de l'appli : la carte du film de SON serveur n'est pas à l'écran → arrêt avec la raison, aucun geste au hasard.
    r, b = essai("Stargate", box=Box(serveur_affiche="AUTRE-SERVEUR"))
    check("carte du film absente de l'écran → arrêt avec la raison, aucune lecture",
          isinstance(r, PlexUnavailable) and "film" in str(r) and "introuvable" in str(r) and not b.lectures, f"{r} {b.lectures}")

    # « Farscape » reste la série : un film « Farscape : The Peacekeeper Wars » ne la détourne pas (nom exact de série).
    px = PlexAdapter(url="http://serveur-simule:32400", token="JETON")
    px._fetch = bibliotheque()                            # type: ignore[method-assign]
    check("« Farscape » : le film « Farscape : The Peacekeeper Wars » ne prend pas la place de la série",
          asyncio.run(px._films("Farscape", film_demande=False)) == [])
    check("« le film Farscape » : là, c'est le film", [i.rating_key for i in asyncio.run(px._films("le film Farscape", film_demande=True))] == ["301"])

    print("tout est vert" if not FAILS else f"{len(FAILS)} échec(s)")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
